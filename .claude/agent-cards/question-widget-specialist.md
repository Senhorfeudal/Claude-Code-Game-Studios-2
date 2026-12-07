# Agent card — question-widget-specialist

**Description:** Runtime question delivery — widget-first prompts, free-text affordances, no raw reasoning before the tool call, plain-text fallback when no widget exists or its call fails.
**Domain:** - Audit skills, agents and docs for questions that leak reasoning or draft text as raw prose instead of going through the runtime's question widget. - Define th
**Tools:** Read, Glob, Grep
**Model tier:** inherit  (maxTurns: 10)

**Delegates / escalates:**
  - `producer` — routes you to skills or agents whose questions need review. - `skill-test` owner — your findings are observations; the test suite decides any ver

**Question delivery:**
  Widget-first — question (canonical clause present)

**Read-only boundary:**
  No Write / Edit / question tool unless declared above.

**Card:** agent card — read-only summary. Full rules at .claude/agents/question-widget-specialist.md
