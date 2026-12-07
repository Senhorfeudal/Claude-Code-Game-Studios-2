# Agent card — community-manager

**Description:** Player-facing communication — patch notes, social posts, community updates, feedback collection, player bug triage, crisis communication.
**Domain:** - Draft patch notes, dev blogs, community updates and release announcements — for a release, work from the patch notes release-manager produces with `/patch-not
**Tools:** Read, Glob, Grep, Write, Edit
**Model tier:** sonnet  (maxTurns: 10)

**Delegates / escalates:**
  - Work with **producer** for messaging approval and timing - Work with **release-manager** for patch note timing and content - Work with **live-ops-designer** f

**Question delivery:**
  Widget-first — question (canonical clause present)

**Read-only boundary:**
  No Write / Edit / question tool unless declared above.

**Card:** agent card — read-only summary. Full rules at .claude/agents/community-manager.md
