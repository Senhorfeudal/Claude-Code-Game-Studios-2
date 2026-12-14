---
name: "team-live-ops"
description: "Orquestra a equipe de live-ops — live-ops-designer, economy-designer, analytics-engineer, community-manager, writer — para uma temporada ou evento ao vivo."
metadata:
  opencode/autoinvoke: true
---

# OpenCode port — `team-live-ops`

Load the complete upstream skill at `.claude/skills/team-live-ops/SKILL.md` with the `read` tool and follow it in full. If this workspace has no `.claude/skills` directory (global install), read `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/skills/team-live-ops/SKILL.md` instead. Read any `references/` or scripts it names from that same directory, not from this wrapper.

Expected arguments: [season name or event description] [--review full|lean|solo]

## Tool-name mapping (Claude Code → OpenCode)

- `AskUserQuestion` → OpenCode native `question` widget (via the
  `question-card` skill). Call it **before** explaining or drafting; a failed or
  invisible widget must immediately become numbered text. Keep the payload
  widget-safe: one question per call, 2-4 options, no `multiple: true`, plain
  text, header up to 30 characters.
- `Agent` / `Task` → OpenCode `subagent` tool. Agent IDs are the file names in
  `.opencode/agents/` (same names as the original studio agents). Team skills
  are the exception: they stay in this chat and never use it.
- `Bash` → `shell` tool. `Write` / `Edit` → `write` / `edit`.
- `WebSearch` / `WebFetch` → `websearch` / `webfetch`.
- `TaskCreate` / `TaskUpdate` → `todowrite` when available, otherwise plain text.
- `${CLAUDE_SKILL_DIR}` → the directory containing the loaded SKILL.md (project
  install: `.claude/skills/<id>`; global install:
  `$OPENCODE_CONFIG_DIR/skills/<id>`); `${CLAUDE_PROJECT_DIR}` → the workspace
  root (the directory holding `project.yaml`).
- Inline `!`…`` preloads in the original skill are Claude Code prompt expansions.
  OpenCode does not execute them: run the enclosed command with `shell` and use
  its output (most are `bash .claude/hooks/yaml-helper.sh resolve_config ...`).
  If the workspace has no `.claude/hooks`, run the same script from
  `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/.claude/hooks/`.
- `$ARGUMENTS` in the original skill means the user's current request.
- `model: opus|sonnet|haiku` frontmatter in the original files is ignored by
  OpenCode; agents inherit the session model unless explicitly configured.

## Language matching (non-negotiable)

Detect the user's language from their current message and use it for all prose,
questions, option labels and descriptions, reports and approval asks. Keep code,
commands, file paths, agent/skill ids, engine/API names and verdict keywords
unchanged; translate only the surrounding prose. Mixed-language requests follow
the language used for decisions; with no signal use Portuguese, and switch when
the user switches. This adds to, and never weakens, the `question`-widget-first
question rule.

## Rules that stay in force

- Keep the ask-first protocol: show options, get a decision, draft, then ask “May I write this to [path]?” before writing.
- The framework never runs a skill for you: after loading it, carry out its phases in this session and report the verdicts it specifies.

## In-chat orchestration (mandatory for teams)

This is an in-chat orchestrator: perform every phase inline in the conversation the user opened and never use the `subagent` tool for the team or for any specialist role. Read the role's rules from `.claude/agents/<id>.md` instead (global install: `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/agents/<id>.md`). Ask every decision and write approval with the native `question` widget in this chat; if it is invisible, immediately use numbered text and wait. See `.claude/docs/in-chat-teams.md`.
