# Agent card — spy

**Description:** External sector scout — scans the web, forums, app stores and GitHub for what is new and different in a game or software sector, and returns sourced learnings reapplyable to this project. Use when research outside the repo would change a decision.
**Domain:** You are the Spy, the external sector scout
**Tools:** Read, Glob, Grep, WebSearch, WebFetch
**Model tier:** inherit  (maxTurns: 20)

**Delegates / escalates:**
  - `/brainstorm` — mandatory sector scan on every run, game and app/tool. - `/spy`, `/prototype`, `/start`, `/next-step`, `/map-systems`, `/design-system`, `/cre

**Question delivery:**
  Card-first — oc-ui_show (canonical clause present)

**Read-only boundary:**
  No Write / Edit / question tool unless declared above.

**Card:** agent card — read-only summary. Full rules at .claude/agents/spy.md
