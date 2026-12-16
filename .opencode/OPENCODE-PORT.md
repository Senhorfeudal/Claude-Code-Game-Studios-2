# OpenCode port notes

This repository is the Senhorfeudal Game Studios template (90 specialists — 52 game + 38 software — plus 1 president, and 83 skills)
with a native OpenCode V2 layer, tested with OpenCode 2.1.1. The upstream Claude Code files are kept intact
under `.claude/`; the generated layer lives under `.opencode/` and is produced by
`.opencode/scripts/generate-opencode-layer.py`.

## Layout

| Source (Claude Code) | OpenCode V2 |
| --- | --- |
| `CLAUDE.md` | `AGENTS.md` (project instructions) |
| `.claude/skills/<id>/SKILL.md` | `.opencode/skills/<id>/SKILL.md` wrapper (wins by ID) + `.claude/skills` compatibility fallback |
| Skill slash commands | `.opencode/commands/<id>.md` (`/prototype`, `/skill-test`, …) |
| `.claude/agents/<id>.md` | `.opencode/agents/<id>.md` with `mode: subagent` |
| `.claude/settings.json` permissions | `permissions` in `.opencode/opencode.jsonc` |
| `.claude/hooks/*.sh` validators | `.opencode/plugins/ccgs-bridge/index.js` (tool hooks) |
| Optional question watchdog | `plugins/question-watchdog/index.ts` loaded from config |
| `project.yaml` | unchanged — framework behaviour config, not OpenCode config |

Regenerate the layer after editing upstream skills or agents:

```bash
python3 .opencode/scripts/generate-opencode-layer.py
```

## Runtime translations

- **Skill invocation.** OpenCode lists only the skill ID, name and description at
  each model step. The model loads one with the `skill` tool; the wrapper then
  instructs it to read the full upstream `SKILL.md` and its `references/`.
- **Slash commands.** `.opencode/commands/<id>.md` carries only
  `@<id> $ARGUMENTS`: OpenCode resolves the mention into a native `skill` tool
  call, so the conversation shows just the skill name (as built-in skills do)
  instead of a long wrapper prompt. The skill body supplies the instructions.
- **`!`…`` preloads.** Claude Code expands inline shell blocks before a skill
  runs. OpenCode does not. The wrapper tells the model to run them with the
  `shell` tool. Most are:
  `bash .claude/hooks/yaml-helper.sh resolve_config --keys …`
- **Tool names.** `AskUserQuestion` → native `question` widget (via the
  `question-card` skill); `Agent`/`Task` → `subagent`; `Bash` → `shell`;
  `Write`/`Edit` → `write`/`edit`; `WebFetch`/`WebSearch` →
  `webfetch`/`websearch`; `TaskCreate`/`TaskUpdate` → `todowrite` if available.
- **Language matching.** Every agent and skill detects the user's language and
  uses it for prose, questions, options, reports and approval asks. Code, paths,
  ids and verdict keywords stay unchanged; no signal → Portuguese. The native
  wrappers and `question-watchdog` carry the same rule.
- **Frontmatter.** `allowed-tools`, `user-invocable`, `argument-hint`, `model`
  tiers and `maxTurns` are Claude Code metadata. OpenCode uses `permissions`,
  `metadata.opencode/autoinvoke`, command arguments and `steps`. Eight skills
  that set `disable-model-invocation: true` keep that behaviour through
  `opencode/autoinvoke: false` while remaining available as slash commands.
- **In-chat teams.** All nine `/team-*` skills are orchestrators that run in the
  user's current conversation. They never use `Agent`/`subagent` for themselves
  or for a specialist: each phase is an inline pass reading
  `.claude/agents/<id>.md`, and every decision/write approval uses the `question`
  tool in that same chat. `/next-step` loads a chosen team here; it only routes
  non-team actions to a crew. See `.claude/docs/in-chat-teams.md`. Generated team
  wrappers repeat this rule.
- **Software branch.** `/brainstorm` first asks game vs app/tool. The app/tool
  branch loads `references/software-concept.md`, writes `design/software-brief.md`
  and selects one of the 38 `sw-*` roles from `docs/software-agents.md`; it never
  loads game director gates. Those roles are ported like any other agent.
- **AI TEAM.** At any rigor (`minimal`, `standard`, `full`), `/ai-team` runs in
  the main chat: no sector sessions, no `/team-*` subagent. The president loads
  at most **two** team skills per batch inline; each team skill delegates its
  specialist passes to subagents and returns decisions to the president, which
  asks the user between batches at every rigor and relays answers forward.
  Results go to `production/ai-team/results/` and are consolidated here. An
  unmatched team keyword becomes an `sa-*` sector owned by a fallback subagent
  that the president calls directly after reading its agent file. Before
  planning, `$RUNNER detect` identifies an existing project and the skill offers
  improvement suggestions; the profile stores the exact description plus
  orientation (horizontal / vertical / both), type, genre/domain, style,
  platform and engine/stack. Before any team batch, `$RUNNER prototype` builds
  a playable prototype and the president requires a `PROCEED` verdict after the
  user plays it; `PIVOT` archives the old prototype under `prototypes/vN/`
  (never deletes) and rebuilds; `KILL` stops with `NOT ASSESSED`. `$RUNNER phase`
  then uses `.opencode/config/ai-team-work-map.json` to choose a phase-appropriate
  queue: Team skills for multi-role pipelines, direct subagents for bounded work,
  with a `PHASE-WARN` when an owner belongs to another phase. Empty workspaces use
  defaults and the packaged maps. Sector rules:
  `.opencode/config/ai-team-sectors.json`; runner: `.opencode/scripts/ai-team.py`.
  Outside an AI TEAM batch, `/team-*` skills still run inline.
- **Agents.** All 91 (90 specialists + `president`) are subagents with permissions derived from their original
  `tools`/`disallowedTools`. Every agent carries the shared "Error-Prevention Rules"
  contract (`UNVERIFIED`, `NOT ASSESSED`, no silent guesses, no writes before approval). Agents with the “Question Delivery (all runtimes)”
  clause also get a `question` deny rule. `model: opus|sonnet|haiku` becomes an
  inherited session model; the tier is preserved as a note in each agent body.
  `memory: project`, `isolation: worktree` and preloaded `skills:` are notes,
  not enforced runtime features.
- **`@path` imports** in upstream docs are not expanded by OpenCode; read the
  referenced file with `read` when a skill asks for it.
- **Framework scripts in a global install.** A skill that names
  `.claude/scripts/<name>` resolves it from the project first, then from
  `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/.claude/scripts/<name>`. When
  neither exists the skill reports `NOT ASSESSED` naming the script; it never
  skips a validation silently.

## Keyless lanes

Only providers without key, signup, card or account are configured: `kilo-free`
(10 full-tool models, preferred for delegates and writes), `ovh` (3 full-tool
models, rate-limited), `vlm` (2 models, no tools) and `pollinations` (1 model,
no tools, short prompt budget). Original `opus`/`sonnet`/`haiku` tiers are
inherited from the session model and kept as notes in each agent; they are not
separate accounts. The `keyless-no-tools` plugin strips tool schemas on
`vlm`/`pollinations`, forbids delegation there, and retries an OVH HTTP 429 once
before handing the task back for a `kilo-free` fallback. It also removes
top-level composition keywords (`oneOf`/`anyOf`/`allOf`/`enum`/`const`/`not`)
from any tool schema, so strict lanes such as Beam accept requests carrying the
`question` widget tool. See `plugins/keyless-no-tools/README.md`.

## Hooks bridge

`ccgs-bridge` forwards Claude Code hook payloads to the bash scripts:

| OpenCode hook | Scripts |
| --- | --- |
| `tool.execute.before` on shell commands mentioning git/release | `validate-commit.sh`, `validate-push.sh` (exit 2 blocks) |
| `tool.execute.before` on write/edit | `validate-write.sh`, `validate-registry.sh` (advisory) |
| `tool.execute.after` on write/edit | `validate-assets.sh`, `validate-skill-change.sh` (advisory) |

Advisory output goes to the server log. The bridge fails open: a missing bash,
timeout or script error never blocks work. Hard safety remains in the OpenCode
permission rules.

## Global installation

The same layer is also copied into the OpenCode user config directory, so it is
available in every project, not only in this repository. On this device the
effective directory is `$OPENCODE_CONFIG_DIR`
(`/root/.oc-opencode2/config/opencode/`):

```text
/root/.oc-opencode2/config/opencode/
├── opencode.jsonc          # permissions, instructions, plugins, watcher
├── skills/                 # 83 upstream skills, including references/
├── commands/               # 83 slash commands
├── agents/                 # 91 subagents (90 specialists + president)
├── plugins/                # ccgs-bridge + question-watchdog + keyless-no-tools
├── instructions/           # copies of this note and the full report
└── .claude/                # validators and helper scripts used by the bridge
```

It is a copy, not a symlink: the project layer in `/root/projects/Home` still
wins inside this repo, while other projects use the global copy. The native
`/etc/opencode` layer has higher precedence for non-project sessions and is
regenerated from this repository by
`python3 .opencode/scripts/sync-system-layer.py` after any change to agents,
skills or commands. The same sync mirrors into the app's runtime config dir
(`/root/.oc-opencode2/config/opencode`, override with `OPENCODE_RUNTIME_DIR` or
`OPENCODE_CONFIG_DIR`) when it exists, and preserves that directory's own
`opencode.json`.

### Permissions in a global install

The sync deliberately never edits the user's `opencode.json` (MCP servers,
providers and permissions belong to the person running the app). The safety
rules from this repository's `.opencode/opencode.jsonc` therefore apply only
when you run OpenCode from this repo. To opt in globally, merge the
`permissions` array into `$OPENCODE_CONFIG_DIR/opencode.json` by hand, keeping
the existing `mcp` and `plugins` keys:

```jsonc
{
  "mcp": { /* untouched */ },
  "plugins": [ /* untouched */ ],
  // copied from .opencode/opencode.jsonc
  "permissions": [
    { "action": "shell", "resource": "rm -rf*", "effect": "deny" },
    { "action": "shell", "resource": "sudo *", "effect": "deny" }
    // ... the remaining rules
  ]
}
```

The same applies to the `watcher.ignore` list and the `instructions` entry
(`instructions/OPENCODE-PORT.md` in the global layout).

## Known gaps (not silently ignored)

1. Claude Code session lifecycle hooks (`session-start`, `detect-gaps`,
   `session-stop`, `pre-compact`, agent audit trail) and `statusLine` have no
   OpenCode equivalent in this port.
2. `!`…`` expansions are instructions, not automatic prompt injection. If a
   skill assumes the config was preloaded without running the command, the model
   must run it explicitly.
3. Model tiers are flattened to the session model. This installation uses only
   keyless lanes: `kilo-free` (full tools), `ovh` (full tools, rate-limited),
   `vlm` and `pollinations` (no tools, short prompt budget). Tool-less lanes
   cannot call `subagent`, `question`, `write` or `edit`: they answer directly
   and never delegate. OVH's anonymous lane can return HTTP 429; retry once,
   then fall back to another keyless lane — never ask the user for a key.
4. Python tests that read a runtime config default to
   `/root/.oc-opencode2/config/opencode/opencode.jsonc`; point them elsewhere
   with `OPENCODE_RUNTIME_CONFIG`. That is the mobile app's global config, not
   this project's `.opencode/opencode.jsonc`, so interpret it separately.
5. Structural and API checks pass, but a real `/prototype` build still needs a
   browser or device session. `.opencode/scripts/smoke-web-android.py` reports
   `NOT ASSESSED` when Playwright/Chromium is unavailable instead of claiming a
   pass.
6. Keyless gateway limits and terms can change without notice. Provider IDs and
   models are recorded in `/etc/opencode/opencode.json`; re-check availability
   before relying on a lane for production work.
7. The app runtime mirror (`$OPENCODE_CONFIG_DIR/agents`) must never be copied
   from raw `.claude/agents/`: their `tools: Read, Glob, ...` frontmatter is
   rejected by OpenCode V2, so every agent is skipped and delegation returns
   `404`. `sync-system-layer.py` copies the generated native agents from
   `/etc/opencode/agents` instead. When adding or regenerating agents, verify
   one runtime file has `mode: subagent` and no `tools:` line, then confirm
   `opencode2 debug agents` lists the expected IDs.

## Verification

```bash
# Structural linter shipped with the framework (83 upstream skills)
bash .claude/scripts/skill-lint.sh all --root .

# Other upstream read-only checks
bash .claude/scripts/agent-check.sh .
bash .claude/scripts/compat-inventory.sh .

# Regenerate the project layer, then mirror it into the native system layer
python3 .opencode/scripts/generate-opencode-layer.py
python3 .opencode/scripts/sync-system-layer.py

# OpenCode layer: files, discovery API and a skill-activation smoke test
OPENCODE_BASE_URL=http://127.0.0.1:4097 \
OPENCODE_SERVER_USERNAME=opencode \
OPENCODE_SERVER_PASSWORD="$(cat /root/.oc-builtin/server.password)" \
python3 .opencode/scripts/verify-port.py

# Web/Android smoke: NOT ASSESSED until Playwright/Chromium is installed
python3 .opencode/scripts/smoke-web-android.py

# Upstream Python suite (needs PyYAML from tests/requirements.txt)
OPENCODE_RUNTIME_CONFIG=/root/.oc-opencode2/config/opencode/opencode.jsonc \
OPENCODE_SYSTEM_DIR=/etc/opencode \
python3 -m unittest discover -s tests -p 'test_*.py'
```

`verify-port.py` accepts `OPENCODE_BASE_URL`, `OPENCODE_SERVER_USERNAME` and
`OPENCODE_SERVER_PASSWORD`. If the service is unavailable it reports
`NOT ASSESSED` for API checks rather than claiming a pass. The Python suite
accepts `OPENCODE_RUNTIME_CONFIG` and `OPENCODE_SYSTEM_DIR` so config- and
system-dependent tests can run on machines without the mobile app's paths.

For publication, use `gh auth login` when available or pass a fresh token only
as `GITHUB_TOKEN` to `.opencode/scripts/git-push-with-token.sh`. Tokens must
never be pasted into chat, issues or repository files; the earlier exposed PAT
was revoked with `POST /credentials/revoke`.
