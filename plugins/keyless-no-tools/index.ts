// keyless-no-tools — OpenCode server plugin.
// Some keyless OpenAI-compatible gateways reject tool definitions or impose a
// very small prompt budget on their anonymous lane. Strip tool schemas for
// those providers, shorten Pollinations' free Classic prompt, and tell the
// model not to delegate when tools are unavailable. OVH's anonymous lane can
// return 429: retry once with a short delay, then hand back to the orchestrator
// so it can pick another keyless lane. Never ask the user for a key.

const SHORT_SYSTEM = 'You are a helpful assistant. Answer concisely.'
const NO_TOOLS_SYSTEM =
  'This lane has no tools. Do not delegate to subagents and do not call question, write or edit. Answer directly; if the task needs tools or a write, hand it back to the orchestrator.'
const OVH_FALLBACK_SYSTEM =
  'If this lane returns HTTP 429, retry once with a short delay. If it still fails, tell the orchestrator to switch to kilo-free (kilo-auto/free or openrouter/free). Never ask the user for an API key.'

export default {
  id: 'keyless-no-tools',

  async setup(ctx: any) {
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

    for (const providerID of ['vlm', 'pollinations']) {
      for (const hook of ['context', 'compaction', 'generate']) {
        await ctx.session.hook(
          hook,
          (event: any) => {
            stripTools(event)
            if (providerID === 'pollinations') shortSystem(event)
            if (hook === 'context') appendSystem(event, NO_TOOLS_SYSTEM)
          },
          { providerID },
        )
      }
      await ctx.session.hook(
        'title',
        (event: any) => {
          if (providerID === 'pollinations') shortSystem(event)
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
