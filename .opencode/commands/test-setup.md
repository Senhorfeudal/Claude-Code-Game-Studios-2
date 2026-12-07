---
description: "Sets up the test framework and CI: tests/ directory, engine runner, GitHub Actions workflow. Use once, before the first sprint."
---

Load the `test-setup` skill with the `skill` tool, read `.claude/skills/test-setup/SKILL.md` in full (global install: `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/skills/test-setup/SKILL.md`), and execute it to completion.

User request / arguments: $ARGUMENTS

## Language matching (non-negotiable)

Detect the user's language from their current message and use it for all prose,
questions, option labels and descriptions, reports and approval asks. Keep code,
commands, file paths, agent/skill ids, engine/API names and verdict keywords
unchanged; translate only the surrounding prose. Mixed-language requests follow
the language used for decisions; with no signal use Portuguese, and switch when
the user switches. This adds to, and never weakens, the `question`-widget-first
question rule.
