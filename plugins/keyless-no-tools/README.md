# keyless-no-tools

OpenCode server plugin installed with the system layer. It adapts the anonymous
keyless lanes so the studio never asks for an API key:

| Lane | Tools | Behaviour |
| --- | --- | --- |
| `kilo-free` | full | Preferred for agents that need `read`, `edit`, `write`, `shell` or `subagent`. |
| `ovh` | full | Rate-limited anonymous lane. HTTP 429 retries once with a 1 s delay, then the model hands the task back to the orchestrator. |
| `vlm` | none | Tool schemas are stripped; a system note forbids delegation and asks for a direct answer. |
| `pollinations` | none | Same gating plus a shortened system prompt for the free Classic budget. |

Tiers from the original Claude Code agents (`opus`/`sonnet`/`haiku`) are not
separate models here: they inherit the session model and are recorded only as a
note in each agent. Use `kilo-free` for tool-bearing work; tool-less lanes are
for one-shot reasoning or text only.

Source of truth: this folder. `.opencode/scripts/sync-system-layer.py` copies it
to `/etc/opencode/plugins/keyless-no-tools/`, where the OpenCode server loads it.
