---
description: "AI TEAM: orchestrate team skills inline in the main chat, two at a time, at any rigor; each team skill delegates its specialist subagents and the president consolidates the result. Use for an AI team or president-led studio run."
---

Load the `ai-team` skill with the `skill` tool, read `.claude/skills/ai-team/SKILL.md` in full (global install: `${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/skills/ai-team/SKILL.md`), and execute it to completion.

User request / arguments: $ARGUMENTS

## Language matching (non-negotiable)

Detect the user's language from their current message and use it for all prose,
questions, option labels and descriptions, reports and approval asks. Keep code,
commands, file paths, agent/skill ids, engine/API names and verdict keywords
unchanged; translate only the surrounding prose. Mixed-language requests follow
the language used for decisions; with no signal use Portuguese, and switch when
the user switches. This adds to, and never weakens, the `question`-widget-first
question rule.
