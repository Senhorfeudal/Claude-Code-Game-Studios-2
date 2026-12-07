---
description: "Writes missing design or architecture docs, or a game's brief, from code. Use when code or prototypes have no docs."
---

Load the `reverse-document` skill with the `skill` tool, read `.claude/skills/reverse-document/SKILL.md` in full (global install: `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/skills/reverse-document/SKILL.md`), and execute it to completion.

User request / arguments: $ARGUMENTS

## Language matching (non-negotiable)

Detect the user's language from their current message and use it for all prose,
questions, option labels and descriptions, reports and approval asks. Keep code,
commands, file paths, agent/skill ids, engine/API names and verdict keywords
unchanged; translate only the surrounding prose. Mixed-language requests follow
the language used for decisions; with no signal use Portuguese, and switch when
the user switches. This adds to, and never weakens, the `question`-widget-first
question rule.
