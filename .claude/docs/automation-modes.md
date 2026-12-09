# Automation Modes — Shared Skill Pattern

This document defines the standard `modes.automation` pattern for every skill
that uses `AskUserQuestion` or writes files. Skills reference this document
instead of embedding the full mode-handling rules inline — eliminating drift
when the pattern needs updating.

**Scope**: 69 skills across authoring, review, team orchestration,
implementation, and utility categories. Any skill that gates a decision
through `AskUserQuestion` or writes files should follow this pattern.

**Companion spec**: `.claude/docs/effects-map.md`
section `modes.automation` is the source of truth for behavior. This document
is the implementation pattern.

> **Do not read `effects-map.md` during a skill run** — it is a very large file, a
> reference for authoring the spec rather than a runtime input, and **this
> document is self-sufficient** for deciding what to ask and what to proceed on.
> If a case genuinely is not covered here, read only its `modes.automation`
> section, never the file.

---

## How to Use This Document

In any skill, add a single resolution step at startup and reference the
mode-aware AskUserQuestion pattern below at each gated site.

**Startup prelude** (add near Phase 0 / Phase 1):

```
Resolve automation mode (once, store for the run):
1. Read `modes.automation` from `project.local.yaml` (if present) → use that
2. Else read `modes.automation` from `project.yaml` → use that value
3. Else → default to `collaborative`

Pattern reference: `.claude/docs/automation-modes.md`.
```

This resolution is automatic via `get_effective_yaml_key modes.automation` —
the helper deep-merges project.local.yaml on top of project.yaml.

**At each AskUserQuestion site**, follow the pattern table in §Universal
Rules below. The skill author labels each decision as **major** or **minor**
(per the classification matrix in §Major vs Minor) so the pattern can apply
the right rule.

---

## The Three Modes

| Mode | Speed | Control | What changes |
|------|-------|---------|--------------|
| `collaborative` | Slowest | Full — every decision is the user's | Default. Q→O→D→Draft→Approval strictly followed. |
| `guided` | Balanced | High — major decisions are the user's, minor ones proceed automatically | AI states recommendation and proceeds for minor decisions. AskUserQuestion reserved for major decisions. |
| `autonomous` | Fastest | Low — AI decides, logs, and proceeds | No AskUserQuestion (except `automation_always_ask` categories). All decisions logged. |

**Default**: `collaborative`. New projects start here.

**Set by**: `/start`, `/project-settings`.

---

## Universal Rules per Mode

### Language matching (all modes)

Detect the user's language from their message before asking anything, and write
the question text, every option label and description, the free-text prompt and
any approval ask in that same language. Keep code, paths, agent/skill ids,
commands and verdict keywords unchanged; translate only surrounding prose. Use
the language for the whole run, switch when the user switches, and default to
Portuguese when there is no signal. A subagent returning a pending question
writes it in the user's language so the orchestrator can render it unchanged.
This rule sits above every mode below and never weakens `question`-widget-first
delivery.

### Collaborative (current v1.0 behavior — no change)

- `AskUserQuestion` called for every multi-option decision
- 2–4 options presented with pros/cons for every design choice
- Full draft shown and approved before every file write
- "May I write this to [filepath]?" asked before every write
- Section-by-section approval in multi-section authoring skills
- Multi-file changes require explicit approval

### Guided

- `AskUserQuestion` called for **major decisions only** (see classification below)
- Minor decisions: AI states recommendation inline and proceeds — e.g.
  > *"Going with a static utility pattern here — it fits the existing architecture. Continuing unless you want to change direction."*
- Updates to existing files: draft shown briefly before writing — proceeds after a short summary, does not wait for explicit "yes"
- "May I write?" asked for **new files only**, and a new file waits for the answer — updates to existing files proceed directly
- Still presents options for major decisions but caps at 2 choices with a clear recommendation
- Multi-section authoring: writes each approved section immediately, no per-section confirmation

### Autonomous

- No `AskUserQuestion` calls **except** for categories listed in `modes.automation_always_ask`
- No draft review
- No "May I write?" prompts — writes directly
- Picks the recommended option for every decision without presenting alternatives
- All decisions logged via `log_decision` (helper in yaml-helper.sh) to
  `production/session-logs/decision-log.md`
- User reviews decision log post-session to audit choices made

### Every mode: a question with no answer

A question that comes back **skipped, dismissed or empty is not an answer**, in
every mode and on every tool: the user closing the question, a headless run that
returns every question as skipped, a reply that picks nothing.

- Do not write a file, change a mode or setting, or pick an option on its behalf.
- Ask again through the question widget (see § Question delivery), say what is
  waiting on the answer, and wait. Plain text only when the widget is unavailable.
- In `autonomous`, a question the mode did not require can be decided as usual:
  pick the recommended option and log it via `log_decision`. A question in an
  `automation_always_ask` category, or in an exempt skill, is the user's: ask
  again and wait.
- Where nobody can answer (CI, a headless run), stop and report what is waiting
  rather than choosing.

---

## Question delivery — native `question` widget first, no raw reasoning

The default delivery channel for every user question is the runtime question
widget (see the `question-card` skill): a repo-native tool such as `ask` when
the project ships one (it may disable the native `question` tool), otherwise
the native `question` tool. Every user question goes through it.

- Call `question` directly. Do not emit reasoning, a draft, or a "thinking"
  paragraph immediately before the call: that text reaches the user as raw text
  next to the widget and reads like leaked internal reasoning.
- Put the context the user needs in the question text and in each option's
  description. Keep option labels short; the widget always accepts a free-text
  answer for open questions.
- Widget-safe payload: one question per call, 2-4 options, no `multiple: true`,
  plain text only (no markdown tables, code blocks or JSON in the question),
  header up to 30 characters. Ask the next question after the answer.
- Plain text is a **fallback only**: use it when `question` is unavailable,
  errors, or renders no visible widget. In that case say so in one short line,
  then ask in plain text.
- When a skill says "ask in plain text", "ask again in plain text", or "not a
  widget", read it as "plain text only if `question` is unavailable" — the
  widget wins whenever available. This applies to the shared "a skipped or
  dismissed question is not an answer: ask again in plain text" line in skill
  front matter. Reports and result lines that are meant to be plain text (for
  example `Run result:`) are output, not questions, and are unaffected.
- A question returned skipped, dismissed or empty is still not an answer (see
  § Every mode: a question with no answer): re-ask through `question` once.
  If it is again skipped, or `question` is unavailable, state briefly what is
  waiting and ask in plain text — do not dump a reasoning draft as the question.
- A question drafted in reasoning or printed as chat text is **not a question**
  when `question` is available — the widget is the delivery channel, and a
  timer running under that text is not a running prompt. If you are a subagent
  or are otherwise in a context with no `question` tool, return the pending
  decision to the orchestrating conversation with 2–4 options and a
  recommendation, then stop; do not ask in your own output, where nobody can
  answer.
- Use the tool the current runtime provides. Never mention a question tool the
  runtime does not have, and never narrate the tool choice to the user.

### `question` failure or abort

A `question` call that errors, is interrupted, or never renders a visible
widget is a **failed delivery**, not an answered question and not a skipped
question to silently retry.

- On the **first** failure, immediately restate the question as plain numbered
  text in the user-visible reply: the question, one line per option with its
  label and context, and a free-text answer line. Never leave it only in
  reasoning.
- Never leave raw tool JSON as the question: rewrite the payload as formatted
  numbered text (question, one line per option with its label and context, a
  free-text answer line). SQML is not supported by OpenCode: never emit SQML
  tool-call syntax (or XML/JSON tool-call markup) as text instead of calling
  the tool.
- Wait for that answer before writing, committing, pushing, or picking an option
  on the user's behalf. A text fallback is still a question; silence is not
  consent.
- When `question` works again, the next question goes through the widget first.
  The fallback applies per failed call; it is not a switch to text mode.
- No server-side watchdog is needed: a widget call either returns the answer or
  fails visibly. Do not duplicate the fallback.

`question-widget-specialist` audits this protocol and recommends wording,
option shapes and fallbacks. It owns the harness question widget only — not
in-game UI widgets, which belong to the UI agents.

---

## Major vs Minor Decision Classification

Skills label each gated decision as **major** or **minor** before applying
the mode rules.

### Major — always use AskUserQuestion in guided mode

| Decision type | Example |
|---------------|---------|
| Choosing a system name or document path | "What should we call this system?" |
| Mutually exclusive design directions | "Real-time or turn-based?" |
| Any choice that gates downstream work | Engine choice, architecture approach |
| Scope changes | "Cut this feature or slip the deadline?" |
| Any decision that can't be changed without significant rework | Core loop mechanic |

### Minor — AI recommends and proceeds in guided mode

| Decision type | Example |
|---------------|---------|
| Which section to work on next | "Moving to Edge Cases next" |
| Optional section inclusion | "Adding a Visual Notes section — fits the system" |
| Formatting and structure choices | Heading levels, table vs prose |
| Adding detail to an already-decided direction | Sub-options within an approved approach |
| Next-step routing after a phase completes | "Running design-review now" |

---

## `automation_always_ask` Categories

Even in `autonomous` mode, certain decision categories ALWAYS trigger
`AskUserQuestion`. The configured list lives at
`modes.automation_always_ask` in `project.yaml`.

**Default** (when unset): `[scope_changes, file_deletions, schema_changes]`.

### Recognized categories

**This table is the set you may configure, NOT the set that always asks.** Only
the categories actually listed in `modes.automation_always_ask` — the three
defaults above, unless the project overrides them — interrupt an `autonomous`
run. The other rows do nothing until a project opts into them. Read the resolved
list with `resolve_config` rather than assuming a row here is active. Treating a
category the project never configured, such as `architecture_decisions`, as
active reports rule violations the project never asked for.

| Category | Examples of decisions in this category |
|----------|----------------------------------------|
| `scope_changes` | Cutting a feature, slipping a deadline, splitting/merging an epic, removing acceptance criteria |
| `file_deletions` | Removing a story, deleting a GDD, removing a system, removing a test file |
| `schema_changes` | Changes to project.yaml, story template, control manifest, ADR template, GDD template |
| `architecture_decisions` | New ADR creation, ADR replacement, system boundary changes |
| `version_bumps` | Engine version change, framework version bump, dependency major version change |
| `external_calls` | Invoking external APIs (asset gen, AI services) when in autonomous mode |

### Helper

```bash
is_always_ask_category <category>
```

Returns 0 if the named category is in `modes.automation_always_ask`,
1 otherwise. Skills use this at decision points that fall into any
of the six categories above.

---

## Exemptions — Skills That Ignore the Automation Setting

These skills always behave as `collaborative` regardless of the setting:

| Skill | Why always collaborative |
|-------|--------------------------|
| `hotfix` | Emergency decisions — user must approve scope and risk before any action |
| `gate-check` | Results must be reviewed — a gate verdict without acknowledgement defeats the purpose |
| `day-one-patch` | Release-critical — every action needs explicit sign-off |
| `setup-engine` | One-time irreversible choice that affects the entire project |

These skills do NOT add the automation prelude described above. They keep
the v1.0 Q→O→D→Draft→Approval protocol exactly.

---

## Decision Log Format (Autonomous Mode)

When `autonomous` mode skips an `AskUserQuestion`, the skill calls
`log_decision` to write a structured entry. Format per entry:

```markdown
## [timestamp] — [skill-name]

**Decision point:** [what was being decided]
**Options considered:** [list of options that would have been presented]
**Chosen:** [what was picked]
**Reason:** [one-line rationale]
**Category:** [scope_changes | file_deletions | schema_changes | … or "minor"]
```

Written to `production/session-logs/decision-log.md` (append-only, never
truncated, created if absent). The user reviews the log post-session to
audit choices made.

### Helper

```bash
log_decision "<skill-name>" "<decision-point>" "<options>" "<chosen>" "<reason>" "<category>"
```

Wraps the format above. Skills call this at every decision point in
autonomous mode, including ones where the chosen value differs from
the recommended default (so the audit trail is complete).

### What to log, and at what granularity

These rules keep autonomous logs consistent across runs:

- **Log every decision that would have shown an `AskUserQuestion` widget** —
  including option/framing choices, not only final approvals. The
  framing/options decisions (which approach, which formula, which edge
  cases) are usually the most informative entries; do not log only the
  rote "approve this section" steps.
- **Collapse a single multi-tab widget into ONE entry.** List each tab's
  choice under **Chosen** rather than emitting one entry per tab.
- **Do NOT log conversational answers the model synthesizes for itself**
  (e.g. internal Q&A while drafting a section) — only log what would have
  been an explicit user decision.
- **Do NOT emit a separate entry for routine "may I write?" file gates** —
  fold the write into the decision it implements (autonomous mode writes
  directly anyway).

### Categorizing data-file writes

The most common categorization mistake is treating a data-file append as a
`schema_changes` decision:

- **Appending facts to a registry or index** — e.g.
  `design/registry/entities.yaml`, `design/gdd/systems-index.md` — is
  **`minor`**. It adds data without altering a *template*.
- **`schema_changes`** means editing the *structure* of `project.yaml` or a
  template (story / ADR / GDD / control-manifest template). These are
  always-ask.
- **When genuinely unsure** between `minor` and an always-ask category,
  prefer the always-ask category and prompt — failing safe.

---

## The Pattern Skills Apply at Each AskUserQuestion Site

```
At each decision point in this skill:

1. Classify the decision: major or minor (see §Major vs Minor above).
2. Check whether the decision falls into an `automation_always_ask`
   category: scope_changes, file_deletions, schema_changes,
   architecture_decisions, version_bumps, external_calls.
3. Apply the mode rule:

   collaborative:           AskUserQuestion always.
   guided + major:          AskUserQuestion with capped options + recommendation.
   guided + minor:          State recommendation inline, proceed.
   autonomous + always_ask: AskUserQuestion (regardless of mode).
   autonomous + other:      Pick recommended, log via log_decision, proceed.
4. If the question comes back skipped, dismissed or empty, it is not an
   answer: see §Every mode: a question with no answer.
```

This is the contract. Skills that follow this pattern produce
consistent behavior across all three automation modes.
