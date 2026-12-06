// question-watchdog — OpenCode server plugin.
// Keeps a runtime question deliverable when the `oc-ui_show` card fails.
// The question itself is created through the `question-card` skill, which calls
// `oc-ui_show`; this plugin only guarantees that a failed delivery becomes
// visible text, and that the native `question` widget is not used.

type Pending = {
  sessionID: string
  text: string
  timer: ReturnType<typeof setTimeout>
}

type Lang = 'pt' | 'en' | 'es' | 'fr'

type FallbackStrings = { prefix: string; answer: string; form: string }

const FALLBACK_TEXT: Record<Lang, FallbackStrings> = {
  pt: {
    prefix: 'Pergunta (card não exibido)',
    answer: 'Responda com o número da opção ou escreva sua resposta.',
    form: 'Responda no formato: campo: valor.',
  },
  en: {
    prefix: 'Question (card not shown)',
    answer: 'Reply with the option number or type your answer.',
    form: 'Reply with: field: value.',
  },
  es: {
    prefix: 'Pregunta (tarjeta no visible)',
    answer: 'Responde con el número de la opción o escribe tu respuesta.',
    form: 'Responde con: campo: valor.',
  },
  fr: {
    prefix: 'Question (carte non affichée)',
    answer: 'Répondez avec le numéro de l’option ou écrivez votre réponse.',
    form: 'Répondez avec : champ : valeur.',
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

// Render one body element of an `oc-ui_show` card as plain text lines.
const bodyLines = (element: any): string[] => {
  if (!element || typeof element !== 'object') return []
  const text = String(element.text ?? '').trim()
  switch (element.type) {
    case 'text':
    case 'callout':
    case 'code':
      return text ? [text] : []
    case 'list':
      return (Array.isArray(element.items) ? element.items : [])
        .map((item: any) => `- ${String(item?.text ?? item).trim()}`)
    case 'keyValue':
      return (Array.isArray(element.rows) ? element.rows : [])
        .map((row: any) => `${row?.key}: ${row?.value}`)
    case 'link':
      return element.url ? [`${element.label ?? element.url}: ${element.url}`] : []
    case 'table': {
      const rows = Array.isArray(element.rows) ? element.rows : []
      return rows.map((row: any) => (Array.isArray(row) ? row.join(' | ') : String(row)))
    }
    default:
      return text ? [text] : []
  }
}

// Render an `oc-ui_show` card payload (title, body, ask) as answerable text.
const cardLines = (input: any, strings: FallbackStrings): string[] => {
  const lines: string[] = []
  const title = String(input?.title ?? '').trim()
  if (title) lines.push(title)
  const body = Array.isArray(input?.body) ? input.body : []
  for (const element of body) lines.push(...bodyLines(element))

  const ask = input?.ask
  if (ask?.kind === 'choice') {
    const options = Array.isArray(ask.options) ? ask.options : []
    lines.push('')
    options.forEach((option: any, index: number) => {
      const label = String(option?.label ?? '').trim()
      const detail = String(option?.detail ?? option?.description ?? '').trim()
      lines.push(`${index + 1}) ${label}${detail ? ` — ${detail}` : ''}`)
    })
    lines.push(strings.answer)
  } else if (ask?.kind === 'form') {
    const fields = Array.isArray(ask.fields) ? ask.fields : []
    lines.push('')
    for (const field of fields) {
      const label = String(field?.label ?? field?.id ?? '').trim()
      const choices = Array.isArray(field?.options)
        ? ' (' + field.options.map((option: any) => option?.label ?? option?.id).join(' / ') + ')'
        : ''
      lines.push(`- ${label}${choices}`)
    }
    lines.push(strings.form)
  }
  return lines
}

export const formatQuestion = (input: any, prefix: string | null = null): string => {
  const questions = Array.isArray(input?.questions) ? input.questions : []
  const sourceText = questions.length
    ? questions.map((question: any) => {
        const options = Array.isArray(question.options) ? question.options : []
        return [question.question, question.header,
          ...options.flatMap((option: any) => [option.label, option.description])]
          .filter((part: any) => part != null).join(' ')
      }).join(' ')
    // Draft the card with neutral strings just to feed language detection.
    : cardLines(input, { prefix: '', answer: '', form: '' }).join(' ')
  const lang = detectLanguage(sourceText)
  const strings = FALLBACK_TEXT[lang]
  const blocks = questions.length
    ? questions.map((question: any, index: number) => {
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
    : [cardLines(input, strings).join('\n')]
  return [prefix ?? strings.prefix, '', ...blocks].join('\n').trim()
}

export default {
  id: 'question-watchdog',

  async setup(ctx: any) {
    const waitMs = Number(ctx.options?.waitMs ?? 4000)
    const prefixOption = ctx.options?.prefix != null ? String(ctx.options.prefix) : null
    const pending = new Map<string, Pending>()
    const lastPublished = new Map<string, { text: string; at: number }>()
    const seenErrors = new Set<string>()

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

    const publish = async (key: string) => {
      const entry = pending.get(key)
      if (!entry) return
      clear(key)
      const previous = lastPublished.get(entry.sessionID)
      if (previous && previous.text === entry.text && Date.now() - previous.at < 60_000) return
      lastPublished.set(entry.sessionID, { text: entry.text, at: Date.now() })
      if (lastPublished.size > 100) {
        const oldest = lastPublished.keys().next().value
        if (oldest !== undefined) lastPublished.delete(oldest)
      }
      try {
        await ctx.session.synthetic({ sessionID: entry.sessionID, text: entry.text })
      } catch (error) {
        console.warn('[question-watchdog] could not publish fallback', error)
      }
    }

    // A `oc-ui_show` call aborted before execution never reaches
    // execute.before/after, so also recover it from the persisted transcript
    // at a step boundary.
    const scanSession = async (sessionID: string) => {
      try {
        const messages = await ctx.session.context({ sessionID })
        const list = Array.isArray(messages) ? messages : []
        for (const message of list.slice(-3)) {
          const parts = (message as any)?.content ?? (message as any)?.parts ?? []
          for (const part of parts) {
            if (part?.type !== 'tool' || part?.name !== 'oc-ui_show') continue
            const state = part.state ?? {}
            if (state.status !== 'error') continue
            const error = state.error ?? {}
            const aborted = error.type === 'aborted' || /interrupt/i.test(String(error.message ?? ''))
            if (!aborted) continue
            const callID = part.id ?? part.callID ?? state.callID ?? 'oc-ui_show'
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
      event?.properties?.sessionID

    // `oc-ui_show` does not emit `form.created`; rely on `session.idle` to
    // recover aborted calls from the transcript.
    const controller = new AbortController()
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({
          types: ['session.idle'],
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
        text: 'Question delivery: call `oc-ui_show` directly (via the `question-card` skill), with no reasoning before the call. The native `question`/`AskUserQuestion` widget is not used; it may freeze, interrupt, or fail to render. Repeat the question and its numbered options in the card body as text too: the card may render without them or refuse a tap, and a numbered or free-text reply is a valid answer. If `oc-ui_show` errors, is interrupted, or no card is visible to the user, immediately restate the same question as short numbered text in your visible reply, keep a free-text answer option, and wait for the answer before writing or committing anything. Never write the tool call, its JSON or a shell-style command as the question: if the card cannot be shown, the numbered prose is the question. Never leave the question only in reasoning. Language matching: detect the user\'s language from their message and use it for all prose, questions, option labels and descriptions, reports and approval asks; keep code, commands, paths, ids and verdict keywords unchanged, default to Portuguese when there is no signal, and switch when the user switches.',
      })
    })

    await ctx.tool.hook('execute.before', (event: any) => {
      if (event?.tool !== 'oc-ui_show') return
      const sessionID = sessionIDOf(event)
      if (!sessionID) {
        console.warn('[question-watchdog] oc-ui_show call without a sessionID; no fallback armed')
        return
      }
      const callID = event.id ?? event.messageID ?? Date.now()
      const key = `${sessionID}:${callID}`
      const text = formatQuestion(event.input, prefixOption)
      clear(key)
      pending.set(key, {
        sessionID,
        text,
        timer: setTimeout(() => void publish(key), waitMs),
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

    // Deny the native `question` tool for agents that carry the Question
    // Delivery clause, since `oc-ui_show` is now the default channel.
    const agentRegistration = await ctx.agent.transform((editor: any) => {
      for (const agent of editor.list()) {
        const info = agent as any
        const systemValue = info.system
        const system = Array.isArray(systemValue)
          ? systemValue.map((part: any) => (typeof part === 'string' ? part : part?.text ?? '')).join('\n')
          : String(systemValue ?? '')
        if (!system.includes('### Question Delivery (all runtimes)')) continue
        const rules = Array.isArray(info.permissions) ? [...info.permissions] : []
        if (rules.some((rule: any) => rule?.action === 'question' && rule?.effect === 'deny')) continue
        editor.update(String(info.id), (target: any) => {
          target.permissions = [
            ...(Array.isArray(target.permissions) ? target.permissions : []),
            { action: 'question', resource: '*', effect: 'deny' },
          ]
        })
      }
    })

    return () => {
      controller.abort()
      void agentRegistration.dispose()
      for (const key of [...pending.keys()]) clear(key)
    }
  },
}
