// question-watchdog — OpenCode server plugin.
// Keeps a runtime question deliverable when the native `question` widget fails.
// The question itself is asked through the `question-card` skill; this plugin
// republishes a question as formatted numbered text only after the call is
// recorded as failed or aborted, never merely because it is slow.

type Pending = {
  sessionID: string
  text: string
  timer: ReturnType<typeof setTimeout>
}

type Lang = 'pt' | 'en' | 'es' | 'fr'

const FALLBACK_TEXT: Record<Lang, { prefix: string; answer: string }> = {
  pt: {
    prefix: 'Pergunta (widget não exibido)',
    answer: 'Responda com o número da opção ou escreva sua resposta.',
  },
  en: {
    prefix: 'Question (widget not shown)',
    answer: 'Reply with the option number or type your answer.',
  },
  es: {
    prefix: 'Pregunta (widget no visible)',
    answer: 'Responde con el número de la opción o escribe tu respuesta.',
  },
  fr: {
    prefix: 'Question (widget non affiché)',
    answer: 'Répondez avec le numéro de l’option ou écrivez votre réponse.',
  },
}

const LANGUAGE_MARKERS: Record<Lang, string[]> = {
  pt: ['você', 'voce', 'pergunta', 'resposta', 'opção', 'opcao', 'escreva', 'número', 'numero', 'qual', 'quer', 'pode', 'por favor', 'não', 'sim'],
  en: ['please', 'question', 'answer', 'option', 'write', 'number', 'what', 'which', 'want', 'can', 'choose', 'select', 'yes', 'no'],
  es: ['usted', 'pregunta', 'respuesta', 'opción', 'opcion', 'escriba', 'número', 'numero', 'cuál', 'cual', 'quiere', 'puede', 'por favor', 'sí', 'no'],
  fr: ['vous', 'question', 'réponse', 'reponse', 'option', 'écrivez', 'ecrivez', 'numéro', 'numero', 'quel', 'quelle', 'voulez', 'peut', 's il vous plaît', 'oui', 'non'],
}

export const detectLanguage = (text: string): Lang => {
  const lower = text.toLowerCase()
  const score: Record<Lang, number> = { pt: 0, en: 0, es: 0, fr: 0 }
  for (const lang of Object.keys(LANGUAGE_MARKERS) as Lang[]) {
    for (const marker of LANGUAGE_MARKERS[lang]) {
      if (lower.includes(marker)) score[lang] += 1
    }
  }
  const ranked = (Object.entries(score) as [Lang, number][]).sort((a, b) => b[1] - a[1])
  return ranked[0][1] > 0 ? ranked[0][0] : 'pt'
}

// The model sometimes emits its native tool-call markup as plain text, e.g.
// parameter name="questions">[{...}]. The runtime does not understand that
// syntax, so the payload reaches the user as raw JSON. Extract the JSON array
// (balanced brackets, string-aware) so it can be reformatted.
// Short stable hash used for the cross-instance lock file names.
export const shortHash = (text: string): string => {
  let hash = 5381
  for (let index = 0; index < text.length; index += 1) {
    hash = ((hash * 33) ^ text.charCodeAt(index)) >>> 0
  }
  return hash.toString(16)
}

// Stable key for a question payload: whitespace and casing differences in the
// same leaked question must not produce a second fallback message.
export const payloadKey = (sessionID: string, payload: unknown): string =>
  `${sessionID}:${JSON.stringify(payload)
    .replace(/\s+/g, ' ')
    .replace(/\s*([{}\[\]:,"])\s*/g, '$1')
    .trim()
    .toLowerCase()}`

export const extractQuestionsJson = (text: string): any[] | null => {
  const marker = text.search(/parameter\s+name=["']questions["']\s*>/i)
  if (marker < 0) return null
  const start = text.indexOf('[', marker)
  if (start < 0) return null
  let depth = 0
  let inString = false
  let escaped = false
  for (let index = start; index < text.length; index += 1) {
    const char = text[index]
    if (inString) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === '"') inString = false
      continue
    }
    if (char === '"') inString = true
    else if (char === '[') depth += 1
    else if (char === ']') {
      depth -= 1
      if (depth === 0) {
        try {
          const parsed = JSON.parse(text.slice(start, index + 1))
          return Array.isArray(parsed) && parsed.length ? parsed : null
        } catch {
          return null
        }
      }
    }
  }
  return null
}

export const formatQuestion = (input: any, prefix: string | null = null): string => {
  const questions = Array.isArray(input?.questions) ? input.questions : []
  const sourceText = questions.map((question: any) => {
    const options = Array.isArray(question.options) ? question.options : []
    return [question.question, question.header,
      ...options.flatMap((option: any) => [option.label, option.description])]
      .filter((part: any) => part != null).join(' ')
  }).join(' ')
  const lang = detectLanguage(sourceText)
  const strings = FALLBACK_TEXT[lang]
  const blocks = questions.map((question: any, index: number) => {
    const lines = [`${index + 1}. ${question.question ?? question.header ?? strings.prefix}`]
    const options = Array.isArray(question.options) ? question.options : []
    options.forEach((option: any, optionIndex: number) => {
      const label = String(option.label ?? '').trim()
      const description = String(option.description ?? '').trim()
      lines.push(`   ${optionIndex + 1}) ${label}${description ? ` — ${description}` : ''}`)
    })
    lines.push(`   ${strings.answer}`)
    return lines.join('\n')
  })
  return [prefix ?? strings.prefix, '', ...blocks].join('\n').trim()
}

export default {
  id: 'question-watchdog',

  async setup(ctx: any) {
    // Generous by default: a slow widget must render before text duplicates it.
    const waitMs = Number(ctx.options?.waitMs ?? 10_000)
    const prefixOption = ctx.options?.prefix != null ? String(ctx.options.prefix) : null
    const pending = new Map<string, Pending>()
    const lastPublished = new Map<string, { text: string; at: number }>()
    const seenErrors = new Set<string>()
    // A leaked payload can be repeated 2-3 times in one answer with small
    // wording differences; dedupe on the normalized content for ten minutes.
    const publishedPayloads = new Map<string, number>()
    const DEDUPE_MS = 10 * 60 * 1000
    const alreadyPublished = (sessionID: string, payload: string): boolean => {
      const key = payloadKey(sessionID, payload)
      const at = publishedPayloads.get(key)
      if (at && Date.now() - at < DEDUPE_MS) return true
      publishedPayloads.set(key, Date.now())
      if (publishedPayloads.size > 200) {
        const oldest = publishedPayloads.keys().next().value
        if (oldest !== undefined) publishedPayloads.delete(oldest)
      }
      return false
    }

    const clear = (key: string) => {
      const entry = pending.get(key)
      if (entry) clearTimeout(entry.timer)
      pending.delete(key)
    }

    const clearSession = (sessionID: string) => {
      for (const [key, entry] of pending) {
        if (entry.sessionID === sessionID) clear(key)
      }
    }

    // Several watchdog instances can run at once (global + project + reloads),
    // each with its own memory. A filesystem lock serializes them: only the
    // instance that creates the lock file publishes; the others drop the copy.
    const LOCK_DIR = '/tmp/opencode/question-watchdog-locks'
    const LOCK_MS = 5 * 60 * 1000
    const acquireLock = async (key: string): Promise<boolean> => {
      try {
        const fs: any = await import('node:fs')
        fs.mkdirSync(LOCK_DIR, { recursive: true })
        const file = `${LOCK_DIR}/${key}.lock`
        try {
          const fd = fs.openSync(file, 'wx')
          fs.writeSync(fd, String(Date.now()))
          fs.closeSync(fd)
          return true
        } catch {
          try {
            if (Date.now() - fs.statSync(file).mtimeMs > LOCK_MS) {
              fs.rmSync(file, { force: true })
              return acquireLock(key)
            }
          } catch {}
          return false
        }
      } catch {
        return true // no filesystem access: publishing beats losing the fallback
      }
    }

    // Before publishing, wait a little and check the shared transcript too.
    const publishText = async (sessionID: string, text: string) => {
      const normalized = text.replace(/\s+/g, ' ').trim().toLowerCase()
      const previous = lastPublished.get(sessionID)
      if (previous && previous.text === normalized && Date.now() - previous.at < 10 * 60_000) return
      lastPublished.set(sessionID, { text: normalized, at: Date.now() })
      if (lastPublished.size > 100) {
        const oldest = lastPublished.keys().next().value
        if (oldest !== undefined) lastPublished.delete(oldest)
      }
      await new Promise((resolve) => setTimeout(resolve, 150 + Math.random() * 250))
      if (!(await acquireLock(shortHash(normalized)))) return
      try {
        const messages = await ctx.session.context({ sessionID })
        const list = Array.isArray(messages) ? messages : []
        const exists = list.slice(-8).some(
          (message: any) =>
            message?.type === 'synthetic' &&
            String(message.text ?? '').replace(/\s+/g, ' ').trim().toLowerCase() === normalized,
        )
        if (exists) return
      } catch {
        // fall through: publishing is better than losing the fallback
      }
      try {
        await ctx.session.synthetic({ sessionID, text })
      } catch (error) {
        console.warn('[question-watchdog] could not publish fallback', error)
      }
    }

    const publish = async (key: string) => {
      const entry = pending.get(key)
      if (!entry) return
      clear(key)
      await publishText(entry.sessionID, entry.text)
    }

    // A `question` call aborted before execution never reaches
    // execute.before/after, so also recover it from the persisted transcript
    // at every step boundary, together with tool-call markup leaked as text.
    const scanSession = async (sessionID: string) => {
      try {
        const messages = await ctx.session.context({ sessionID })
        const list = Array.isArray(messages) ? messages : []
        for (const message of list.slice(-6)) {
          const parts = (message as any)?.content ?? (message as any)?.parts ?? []
          for (const part of parts) {
            if (part?.type === 'text') {
              const raw = String(part.text ?? '')
              const leaked = extractQuestionsJson(raw)
              if (leaked && !alreadyPublished(sessionID, JSON.stringify(leaked))) {
                void publishText(sessionID, formatQuestion({ questions: leaked }, prefixOption))
              }
              continue
            }
            if (part?.type !== 'tool' || part?.name !== 'question') continue
            const state = part.state ?? {}
            if (state.status !== 'error') continue
            const error = state.error ?? {}
            const aborted = error.type === 'aborted' || /interrupt/i.test(String(error.message ?? ''))
            if (!aborted) continue
            const callID = part.id ?? part.callID ?? state.callID ?? 'question'
            const key = `${sessionID}:${callID}`
            if (seenErrors.has(key)) continue
            seenErrors.add(key)
            // Bound the cache: a long-lived server must not grow forever.
            if (seenErrors.size > 500) {
              const oldest = seenErrors.values().next().value
              if (oldest !== undefined) seenErrors.delete(oldest)
            }
            pending.set(key, {
              sessionID,
              text: formatQuestion(state.input, prefixOption),
              timer: setTimeout(() => void publish(key), 0),
            })
            void publish(key)
          }
        }
      } catch (error) {
        console.warn('[question-watchdog] could not scan session transcript', error)
      }
    }

    const sessionIDOf = (event: any): string | undefined =>
      event?.sessionID ?? event?.context?.sessionID ?? event?.metadata?.sessionID ??
      event?.properties?.sessionID ?? event?.data?.sessionID

    const controller = new AbortController()
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({
          // step.ended is emitted for every model step; idle does not arrive
          // reliably on mobile, which left leaked markup unrecovered.
          types: ['session.step.ended'],
          signal: controller.signal,
        })) {
          const typed = event as any
          const sessionID = sessionIDOf(typed)
          if (sessionID) void scanSession(sessionID)
        }
      } catch (error) {
        if (!controller.signal.aborted) console.warn('[question-watchdog] event stream ended', error)
      }
    })()

    // Enforce the protocol in every model call, independent of loaded docs.
    await ctx.session.hook('context', (event: any) => {
      event.system.push({
        type: 'text',
        text: 'Question delivery: call the question tool this project provides directly (`ask` when the question-widget plugin is loaded, otherwise the native `question` tool; see the `question-card` skill), with no reasoning before the call, one question per call with 2-4 options and no multiple selection. If the widget errors, is interrupted, or does not render, immediately restate the same question as short numbered text in your visible reply, keep a free-text answer option, and wait for the answer before writing or committing anything. SQML is not supported by OpenCode: never emit SQML tool-call syntax or any tool-call markup (XML or JSON) as text; always call tools through the native tool API. Never print tool-call JSON or a raw tool payload as the question. Language matching: detect the user\'s language from their message and use it for all prose, questions, option labels and descriptions, reports and approval asks; keep code, commands, paths, ids and verdict keywords unchanged, default to Portuguese when there is no signal, and switch when the user switches.',
      })
    })

    await ctx.tool.hook('execute.before', (event: any) => {
      if (event?.tool !== 'question') return
      const sessionID = sessionIDOf(event)
      if (!sessionID) {
        console.warn('[question-watchdog] question call without a sessionID; no fallback armed')
        return
      }
      const callID = event.id ?? event.messageID ?? Date.now()
      const key = `${sessionID}:${callID}`
      const text = formatQuestion(event.input, prefixOption)
      clear(key)
      pending.set(key, {
        sessionID,
        text,
        // Verify after the grace period instead of assuming failure: the
        // transcript scan publishes only a question part recorded as errored.
        timer: setTimeout(() => void scanSession(sessionID), waitMs),
      })
    })

    await ctx.tool.hook('execute.after', (event: any) => {
      const sessionID = sessionIDOf(event)
      if (!sessionID) return
      if (event.status === 'completed') clearSession(sessionID)
      if (event.status === 'error') {
        for (const [key, entry] of pending) {
          if (entry.sessionID === sessionID) void publish(key)
        }
      }
    })

    return () => {
      controller.abort()
      for (const key of [...pending.keys()]) clear(key)
    }
  },
}
