# Agent card — president

**Description:** AI TEAM master orchestrator. Loads two team skills at a time inline in the main chat, reads their results in production/ai-team/, resolves conflicts, asks the user at any rigor, and returns one consolidated report. Use when /ai-team runs.
**Domain:** You are the **president** of an AI TEAM run. You own the orchestration of team skills inside this single main chat and the consolidation of their results into o
**Tools:** Read, Glob, Grep, Write, Edit
**Model tier:** inherit  (maxTurns: 20)

**Question delivery:**
  Widget-first — question (canonical clause present)

**Read-only boundary:**
  No Write / Edit / question tool unless declared above.

**Card:** agent card — read-only summary. Full rules at .claude/agents/president.md
