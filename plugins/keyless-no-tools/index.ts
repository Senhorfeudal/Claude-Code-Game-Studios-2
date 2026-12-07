// keyless-no-tools — OpenCode server plugin.
// Some keyless OpenAI-compatible gateways reject tool definitions or impose a
// very small prompt budget on their anonymous lane. Strip tool schemas for
// those providers, shorten Pollinations' free Classic prompt, and tell the
// model not to delegate when tools are unavailable. OVH's anonymous lane can
// return 429: retry once with a short delay, then hand back to the orchestrator
// so it can pick another keyless lane. Never ask the user for a key.

const SHORT_SYSTEM = 'You are a helpful assistant. Answer concisely.'
const NO_TOOLS_SYSTEM =
  'This lane has no tools. Do not delegate to subagents and do not call question, write or edit. Answer directly; if the task needs tools or a write, hand it back to the orchestrator. Never print tool-call JSON or raw tool payloads: if you must ask the user something, write it as short numbered text with the options.'
const OVH_FALLBACK_SYSTEM =
  'If this lane returns HTTP 429, retry once with a short delay. If it still fails, tell the orchestrator to switch to kilo-free (kilo-auto/free or openrouter/free). Never ask the user for an API key.'

// Some free OpenAI-compatible lanes (for example Beam) reject an entire
// request when a tool schema has a composition keyword at the TOP level. A
// native tool with a top-level `not` triggers `invalid_function_parameters`
// before the model can answer. Keep the useful
// object properties and drop only the offending top-level keywords. If a tool
// has no object properties at all (its shape lives entirely in a union), drop
// that tool instead of sending a schema the model cannot fill. OpenCode V2
// exposes the JSON schema as `input`; older shapes are checked as fallbacks.
const TOP_LEVEL_COMPOSITION = ['oneOf', 'anyOf', 'allOf', 'not', 'const', 'enum']

export const sanitizeSchemas = (event: any): number => {
  if (!event || typeof event !== 'object') return 0
  const tools = event.tools
  if (!tools || typeof tools !== 'object') return 0
  let fixed = 0
  for (const [key, raw] of Object.entries(tools)) {
    const tool = raw as any
    const schemas = [tool?.input, tool?.parameters, tool?.inputSchema, tool?.function?.parameters]
    for (const schema of schemas) {
      if (!schema || typeof schema !== 'object') continue
      const offenders = TOP_LEVEL_COMPOSITION.filter((word) => word in schema)
      if (!offenders.length) continue
      const props = (schema as any).properties
      if (!props || typeof props !== 'object' || !Object.keys(props).length) {
        delete tools[key]
        fixed += 1
        break
      }
      for (const word of offenders) delete (schema as any)[word]
      ;(schema as any).type = 'object'
      fixed += 1
    }
  }
  return fixed
}

export default {
  id: 'keyless-no-tools',

  async setup(ctx: any) {
    // Global: a strict gateway can reject a schema on any lane, not only the
    // tool-less ones. Run before provider-specific hooks. No system note is
    // added: the tool stays callable when it has object properties, and the
    // existing question-delivery rules already cover a missing card widget.
    await ctx.session.hook('context', (event: any) => {
      sanitizeSchemas(event)
    })

    const stripTools = (event: any) => {
      if (!event || typeof event !== 'object') return
      if (event.tools && typeof event.tools === 'object') {
        for (const key of Object.keys(event.tools)) delete event.tools[key]
      }
    }

    const shortSystem = (event: any) => {
      if (!event || !Array.isArray(event.system)) return
      event.system.splice(0, event.system.length, {
        type: 'text',
        text: SHORT_SYSTEM,
      })
    }

    const appendSystem = (event: any, text: string) => {
      if (!event || !Array.isArray(event.system)) return
      event.system.push({ type: 'text', text })
    }

    for (const providerID of ['vlm', 'pollinations', 'aihorde']) {
      for (const hook of ['context', 'compaction', 'generate']) {
        await ctx.session.hook(
          hook,
          (event: any) => {
            stripTools(event)
            if (providerID === 'pollinations' || providerID === 'aihorde') shortSystem(event)
            if (hook === 'context') appendSystem(event, NO_TOOLS_SYSTEM)
          },
          { providerID },
        )
      }
      await ctx.session.hook(
        'title',
        (event: any) => {
          if (providerID === 'pollinations' || providerID === 'aihorde') shortSystem(event)
        },
        { providerID },
      )
    }

    await ctx.session.hook(
      'context',
      (event: any) => appendSystem(event, OVH_FALLBACK_SYSTEM),
      { providerID: 'ovh' },
    )

    // Retry once on the rate-limited anonymous lane, then stop. The OVH
    // context note above tells the orchestrator which keyless lane to use next.
    await ctx.session.hook(
      'retry',
      (event: any) => {
        if (event?.error?.status !== 429) return
        if (event.attempt === 1) {
          event.decision = { retry: true, delay: 1000 }
        } else {
          event.decision = { retry: false }
        }
      },
      { providerID: 'ovh' },
    )
  },
}
