# Senhorfeudal Game Studios -- Game Studio Agent Architecture

Indie game and software development managed through 91 coordinated Claude Code subagents (52 game + 38 software + `president`).
Each agent owns a specific domain, enforcing separation of concerns and quality.

## Technology Stack

- **Engine**: [CHOOSE: Web / Godot 4 / Unity / Unreal Engine 5]
- **Language**: [CHOOSE: TypeScript / GDScript / C# / C++ / Blueprint]
- **Version Control**: Git with trunk-based development
- **Build System**: [SPECIFY after choosing engine]
- **Asset Pipeline**: [SPECIFY after choosing engine]

> **Note**: Engine-specialist agents exist for Godot, Unity, and Unreal with
> dedicated sub-specialists. Use the set matching your engine.

## Project Structure

@.claude/docs/directory-structure.md

## Engine Version Reference

<!-- ENGINE-REFERENCE-IMPORT: the line under this comment is engine-specific,
     and there is none until an engine is set. /setup-engine, the grow's record
     step and /project-settings (engine.name) write
     @docs/engine-reference/<engine>/VERSION.md here for the chosen engine. Skills
     that need the pinned version read that file on demand either way. -->


## Technical Preferences

`project.yaml` at the repo root is the primary config store — engine, specialists,
naming, platform, performance, modes. Skills resolve it via `resolve_config`
(see `.claude/docs/config-resolution.md`).

`.claude/docs/technical-preferences.md` is the **legacy fallback**, read on demand
when a key is absent from `project.yaml`. It is not imported here: before
`/setup-engine` runs it is almost entirely `[TO BE CONFIGURED]` placeholders, and
after it runs `project.yaml` holds the real values.

## Coordination Rules

@.claude/docs/coordination-rules.md

## Language Matching

Detect the user's language from their current message before replying, and use
that same language for every prose reply, status update, question, question
option, option description, report and write-approval ask. Keep code, commands,
file paths, agent/skill ids, engine/API names and verdict keywords (`PROCEED`,
`PIVOT`, `KILL`, `COMPLETE`, `NOT ASSESSED`) unchanged; translate only the
surrounding prose. Mixed-language messages follow the language used for requests
and decisions; with no signal, use Portuguese (the template default). Keep the
language for the run and switch when the user switches. This applies to every
agent and skill, including subagents that return pending questions to the
orchestrator. It adds to the question-delivery rule below; it never weakens it.

## Collaboration Protocol

**User-driven collaboration, not autonomous execution.**
Every task follows: **Question -> Options -> Decision -> Draft -> Approval**

- Agents MUST ask "May I write this to [filepath]?" before using Write/Edit tools
  (exempt: `active.md` appends, agent memory, a subagent's new file at the path
  its orchestrating skill named; see `.claude/rules/agent-memory.md`)
- **Questions go through the runtime's question widget** (`AskUserQuestion` in Claude Code,
  `question` in OpenCode and other harnesses): no reasoning or draft text before the call,
  context belongs in the question and option descriptions. Plain text is a fallback only when
  no widget tool exists, or when a widget call errors, is interrupted, or never renders —
  then restate the question as numbered text immediately and wait. A skipped question is
  re-asked through the widget. See `.claude/docs/automation-modes.md` § Question delivery.
- Agents MUST show drafts or summaries before requesting approval
- Multi-file changes require explicit approval for the full changeset
- No commits without user instruction
- A skipped or dismissed question is not an answer: act on nothing, re-ask through
  the question widget, and wait. Plain text only when no widget tool exists
  (`.claude/docs/automation-modes.md` § Question delivery)
- Started outside this file's folder? Warn first: hooks, deny rules and the
  ask-first mode load only when Claude Code starts here

See `docs/COLLABORATIVE-DESIGN-PRINCIPLE.md` for full protocol and examples.

> **First session?** Say "make me a game" (`/prototype`), or run `/start` to begin
> the guided onboarding flow.

## Coding Standards

@.claude/docs/coding-standards.md

## Context Management

Read `.claude/docs/context-management.md` on demand — it is a reference, not
session context. Two of its conventions are load-bearing and cited by name
elsewhere in the repo, so they are restated here rather than lost:

- **`production/session-state/active.md` is the session checkpoint.** The file is
  the memory, not the conversation. Read it first after any compaction, crash, or
  `/clear`.
- **Helpers in `.claude/scripts/` emit observations, never verdicts.** A script
  that scores or judges will eventually contradict a mode or override it cannot
  see. (Cited by `artifact-check.sh` and `adr-dep-graph.sh`.)
