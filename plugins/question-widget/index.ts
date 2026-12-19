// question-widget — OpenCode server plugin.
// Repo-native question tool: it creates a native OpenCode form (the same
// widget the built-in question tool renders) through the server's form API and
// waits for the user's answer. Local to this repository; not installed globally.
//
// OpenCode 2.1.1 does not expose `session.form` to plugins, so the plugin uses
// the server's own HTTP API with the credentials present in its process
// environment (OPENCODE_SERVER_USERNAME / OPENCODE_SERVER_PASSWORD).

// 0 = no deadline: the widget waits for the answer and is cancelled only on
// an error (or an interrupt). Set `timeoutMs` to opt into a limit.
const DEFAULT_TIMEOUT_MS = 0
const POLL_MS = 1000

// A deadline exists only for a positive finite timeout; otherwise Infinity.
export const deadlineFor = (timeoutMs: number, now: number = Date.now()): number =>
  Number.isFinite(timeoutMs) && timeoutMs > 0 ? now + timeoutMs : Number.POSITIVE_INFINITY
const DEFAULT_BASE_URL = 'http://127.0.0.1:4097'

type Option = { label: string; description?: string }
type Question = { header?: string; question: string; options?: Option[]; multiple?: boolean }

const short = (text: string, max = 60): string =>
  text.length <= max ? text : `${text.slice(0, max - 1)}…`

// Visual marker so the repo widget is distinguishable from the native one.
// The form API has no style field; the marker goes in the title and the
// metadata carries the requested accent for renderers that read it.
export const WIDGET_MARK = '🟣'

export const formTitle = (questions: Question[]): string =>
  `${WIDGET_MARK} ${questions.length === 1 ? (questions[0].header ?? 'Pergunta') : 'Perguntas'}`

// Map the question input onto form fields. A string field with `options` is a
// single choice (the widget also allows a typed answer); multiselect is used
// only when the question allows several answers and there are options.
export const formFields = (questions: Question[]): any[] =>
  questions.map((question, index) => {
    const options = (question.options ?? []).map((option, optionIndex) => ({
      value: `opt${optionIndex + 1}`,
      label: option.label,
      ...(option.description ? { description: option.description } : {}),
    }))
    const title = question.header ?? short(question.question)
    if (question.multiple && options.length) {
      return {
        key: `q${index + 1}`,
        type: 'multiselect',
        title,
        description: question.question,
        options,
        custom: true,
        minItems: 0,
      }
    }
    return {
      key: `q${index + 1}`,
      type: 'string',
      title,
      description: question.question,
      ...(options.length ? { options, custom: true } : {}),
    }
  })

// Turn the settled form answer back into readable text for the model, using the
// option labels the user actually saw.
export const formatAnswers = (
  questions: Question[],
  fields: any[],
  answer: Record<string, any>,
): string =>
  questions
    .map((question, index) => {
      const key = `q${index + 1}`
      const field = fields.find((entry) => entry.key === key)
      const value = answer?.[key]
      const label = question.header ?? short(question.question)
      const render = (raw: string): string =>
        field?.options?.find((option: any) => option.value === raw)?.label ?? String(raw)
      if (value == null || (Array.isArray(value) && value.length === 0) || value === '') {
        return `${index + 1}. ${label}: (sem resposta)`
      }
      const text = Array.isArray(value) ? value.map(render).join(', ') : render(value)
      return `${index + 1}. ${label}: ${text}`
    })
    .join('\n')

const TOOL_INPUT = {
  type: 'object',
  properties: {
    questions: {
      type: 'array',
      minItems: 1,
      items: {
        type: 'object',
        properties: {
          header: { type: 'string', description: 'Very short label (max 30 chars)' },
          question: { type: 'string', description: 'The complete question' },
          options: {
            type: 'array',
            items: {
              type: 'object',
              properties: {
                label: { type: 'string' },
                description: { type: 'string' },
              },
              required: ['label', 'description'],
            },
          },
          multiple: { type: 'boolean' },
        },
        required: ['question', 'header'],
      },
    },
  },
  required: ['questions'],
  additionalProperties: false,
}

export default {
  id: 'question-widget',

  async setup(ctx: any) {
    const timeoutMs = Number(ctx.options?.timeoutMs ?? DEFAULT_TIMEOUT_MS)
    const baseUrl = String(ctx.options?.baseUrl ?? DEFAULT_BASE_URL).replace(/\/+$/, '')
    const username = process.env.OPENCODE_SERVER_USERNAME ?? 'opencode'
    const password = process.env.OPENCODE_SERVER_PASSWORD ?? process.env.OPENCODE_PASSWORD ?? ''
    const auth = `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`

    const api = async (
      method: string,
      path: string,
      body?: unknown,
      signal?: AbortSignal,
    ): Promise<any> => {
      const response = await fetch(baseUrl + path, {
        method,
        headers: { 'Content-Type': 'application/json', Authorization: auth },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
      })
      const text = await response.text()
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}${text ? `: ${text.slice(0, 200)}` : ''}`)
      }
      return text ? JSON.parse(text) : undefined
    }

    const registration = await ctx.tool.transform((editor: any) => {
      // The repo widget is the only question channel while it is loaded.
      editor.remove('question')
      editor.add({
        name: 'ask',
        description:
          'Ask the user a question through the native OpenCode form widget and wait for the answer. ' +
          'Use it for every user decision; never print tool-call JSON or markup as text.',
        input: TOOL_INPUT,
        execute: async (input: any, context: any) => {
          const sessionID = context?.sessionID
          if (!sessionID) {
            return { content: 'ask: no sessionID in the tool context. Restate the question as plain numbered text.' }
          }
          const questions: Question[] = Array.isArray(input?.questions) ? input.questions : []
          if (!questions.length) {
            return { content: 'ask: no questions provided. Restate the question as plain numbered text.' }
          }
          const fields = formFields(questions)
          const base = `/api/session/${encodeURIComponent(sessionID)}/form`
          let formID: string
          try {
            const created = await api('POST', base, {
              title: formTitle(questions),
              metadata: { source: 'question-widget', accent: 'purple' },
              fields,
            })
            formID = created?.data?.id ?? created?.id
          } catch (error: any) {
            return {
              content:
                `ask: could not create the form (${String(error?.message ?? error)}). ` +
                'Restate the question as plain numbered text and wait.',
            }
          }

          const deadline = deadlineFor(timeoutMs)
          while (true) {
            if (context?.signal?.aborted) {
              await api('DELETE', `${base}/${formID}?message=interrupted`).catch(() => {})
              return { content: 'ask: the question was interrupted; nothing was answered.' }
            }
            let detail: any
            try {
              detail = await api('GET', `${base}/${formID}`).then((payload) => payload?.data ?? payload)
            } catch (error: any) {
              // An error is the one case that cancels the widget.
              const message = String(error?.message ?? error)
              await api('DELETE', `${base}/${formID}?message=${encodeURIComponent(`error: ${message}`)}`).catch(() => {})
              return {
                content: `ask: the question failed (${message}). Restate it as plain numbered text.`,
              }
            }
            const state = detail?.state ?? {}
            if (state.status === 'answered') {
              return { content: formatAnswers(questions, fields, state.answer ?? {}) }
            }
            if (state.status === 'cancelled') {
              return {
                content:
                  'ask: the question was cancelled' + (state.message ? ` (${state.message})` : '') + '.',
              }
            }
            if (Date.now() > deadline) {
              await api('DELETE', `${base}/${formID}?message=timeout`).catch(() => {})
              return { content: 'ask: no answer in time. Ask again as plain numbered text.' }
            }
            await new Promise((resolve) => setTimeout(resolve, POLL_MS))
          }
        },
      })
    })

    // Keep question delivery inside the native widget while this plugin is
    // loaded, and never let a raw payload reach the user as the question.
    await ctx.session.hook('context', (event: any) => {
      event.system.push({
        type: 'text',
        text: 'Question delivery in this project: use only the `ask` tool (repo-native widget) for every user decision; the native `question` tool is disabled while this plugin is loaded. SQML is not supported by OpenCode: never emit SQML tool-call syntax or tool-call markup (XML, JSON) as text. Never print tool-call JSON or a raw payload; if no widget can be used, write the question as short numbered text with a free-text answer line.',
      })
    })

    return () => {
      void registration.dispose()
    }
  },
}
