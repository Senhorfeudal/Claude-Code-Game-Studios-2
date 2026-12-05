---
description: "Default way to ask the user any question: render it as an OpenCode Mobile card with oc-ui_show instead of the native question widget, which may freeze, interrupt, or fail to render."
---

Load the `question-card` skill with the `skill` tool, read `.claude/skills/question-card/SKILL.md` in full (global install: `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/skills/question-card/SKILL.md`), and execute it to completion.

User request / arguments: $ARGUMENTS

## Language matching (non-negotiable)

Detect the user's language from their current message and use it for all prose,
questions, option labels and descriptions, reports and approval asks. Keep code,
commands, file paths, agent/skill ids, engine/API names and verdict keywords
unchanged; translate only the surrounding prose. Mixed-language requests follow
the language used for decisions; with no signal use Portuguese, and switch when
the user switches. This adds to, and never weakens, the `oc-ui_show`-first
question rule.
