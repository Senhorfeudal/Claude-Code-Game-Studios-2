# keyless-no-tools

OpenCode server plugin installed with the system layer. It adapts the anonymous
keyless lanes so the studio never asks for an API key:

| Lane | Tools | Behaviour |
| --- | --- | --- |
| `kilo-free` | full | Preferred for agents that need `read`, `edit`, `write`, `shell` or `subagent`. |
| `ovh` | full | Rate-limited anonymous lane. HTTP 429 retries once with a 1 s delay, then the model hands the task back to the orchestrator. |
| `vlm` | none | Tool schemas are stripped; a system note forbids delegation and asks for a direct answer. |
| `pollinations` | none | Same gating plus a shortened system prompt for the free Classic budget. |
| `grexlabs` | full | Anonymous gateway with `:free` models; use as an alternative to `kilo-free`. |
| `llm7` | full | Anonymous gateway with intermittent 429; treat as a fallback lane. |
| `aihorde` | none | Community worker network; ~2 req/s per IP, low queue priority. |

### Strict tool schemas

Some free OpenAI-compatible lanes (for example Beam) reject the whole request
with `invalid_function_parameters` when a tool schema has `oneOf`, `anyOf`,
`allOf`, `enum`, `const` or `not` at the **top level**. A native tool schema
with a top-level `not` made those lanes reject the whole request, so an agent
never got an answer. A global `context` hook removes those keywords from any
tool schema that still has object properties, and drops tools whose whole shape
is a union. The `question` tool keeps working, so the widget path and the
numbered-text fallback stay available.

Tiers from the original Claude Code agents (`opus`/`sonnet`/`haiku`) are not
separate models here: they inherit the session model and are recorded only as a
note in each agent. Use `kilo-free` for tool-bearing work; tool-less lanes are
for one-shot reasoning or text only.

Source of truth: this folder. `.opencode/scripts/sync-system-layer.py` copies it
to `/etc/opencode/plugins/keyless-no-tools/`, where the OpenCode server loads it.
