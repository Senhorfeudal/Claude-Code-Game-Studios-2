# Subagent session handoffs

**Status:** normative for skills that would otherwise send the user to a fresh
session for an independent review (`/design-review`, `/architecture-review` and
the skills that hand off to them).

A subagent runs in its own context window. Delegating an independent review to
one keeps the review independent of the authoring session **and** keeps the
user's work in a single conversation. Use this pattern wherever a skill would
say "open a fresh session".

## Pattern

Spawn the runtime's general-purpose subagent (`Agent` in Claude Code,
`subagent` in OpenCode) with a prompt that carries:

1. **The target and mode** — the document path, the review mode and any flags
   the user chose.
2. **What to read** — the skill's `SKILL.md` at the path this session loaded it
   from (`${CLAUDE_SKILL_DIR}/SKILL.md`, or the global install path in OpenCode),
   and the document to review. The subagent does not inherit this session's
   reads.
3. **What to run** — the analysis phases only, through the review's output
   phase. Interactive phases stay in the parent session.
4. **No questions** — the subagent has no user to answer it. Tell it: "You have
   a fresh context window and no user. Never ask a question; if a decision is
   needed, return it in your report as `PENDING DECISION: ...` with the options."
5. **What to return** — the full review output, plus any pending decisions.

Example prompt:

> Read `.claude/skills/design-review/SKILL.md` and run its Phases 1-4 in `solo`
> mode for `design/gdd/combat.md`. You have a fresh context window: do not
> assume anything from the parent session. Never ask the user a question;
> return any pending decision as `PENDING DECISION:` with its options. Return
> the full Phase 4 output.

## In the parent session

- When the subagent returns, present its report unchanged (tag findings with
  their source where the review names agents).
- Run the review's interactive phase here: tracking widgets, review-log writes,
  systems-index updates and next steps.
- Surface disagreements and pending decisions with the question widget in this
  session, never inside the subagent.

## What does not move to a subagent

- **Authoring that needs decisions** (`/design-system`, the decision dialogue
  of `/architecture-decision`): a subagent cannot show the question widget, so
  run it in the user's session.
- **Team skills** (`/team-*`): they stay in the chat by their own rule
  (`.claude/docs/in-chat-teams.md`).
