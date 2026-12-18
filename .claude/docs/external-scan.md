# External scan — shared protocol

Used by `/spy`, `/brainstorm` and every skill that consumes a concept or brief.
`@spy` is the read-only sector scout. The orchestrating skill owns the question
widget, every file write, and the decision to apply a learning.

## Artifact

`design/external-scan.md` — one scan per project, created by `/brainstorm` on
every run, in both the game and the app/tool branch. Downstream skills read it
instead of re-researching. They spawn `@spy` again only when the file is
missing, the sector changed, or a pending decision needs fresh evidence.

```markdown
# External scan — [sector]

- Project kind: game | app/tool
- Sector: [genre/theme or app category and shape]
- Scanned: [date] — engine/platform/stage: [from project.yaml]
- Decision informed: [what the scan had to inform]

## Sources
| Source | URL | What it shows | Recency | Licence | Evidence strength |
| --- | --- | --- | --- | --- | --- |

## What is different out there
3-6 bullets. Each names the source id and the concrete difference — mechanic,
scope cut, architecture, workflow, pricing, onboarding — not a generic trend.

## Reapplication proposals
| Type | Proposal | Evidence | Confidence | Owner skill/agent | Status | Applied to |
| --- | --- | --- | --- | --- | --- | --- |
```

`Type` is `IMPROVEMENT`, `IMPLEMENTATION` or `FIX`. `Confidence` is `High`,
`Medium` or `Low`. `Status` is `proposed`, `applied` or `declined`; a declined
row keeps its reason in `Applied to`. Never present copied code or assets as a
drop-in: describe the mechanic or pattern precisely, credit the source and name
where it lives so it can be reimplemented independently.

### Machine view (`design/external-scan.json`)

The JSON mirrors the same scan and carries the ids and status the markdown
tables show. Both views are written in the same approved write and updated
together:

```json
{
  "scan_id": "SCAN-YYYY-MM-DD-NNN",
  "sector": "[genre/theme or category]",
  "project_kind": "game | app/tool",
  "scanned": "YYYY-MM-DD",
  "engine_platform_stage": "[from project.yaml / session state]",
  "decision_informed": "[what the scan had to inform]",
  "budget": { "sources": 8, "calls": 20 },
  "queries": ["[planned query]"],
  "decision_matrix": [
    { "option": "[...]", "evidence": ["S1"], "tradeoff": "[...]", "recommended": true }
  ],
  "sources": [
    { "id": "S1", "url": "https://...", "title": "[...]", "recency": "[...]",
      "license": "[...]", "status": "ok | dead | blocked",
      "evidence_strength": "High | Medium | Low" }
  ],
  "proposals": [
    { "id": "SCAN-YYYY-MM-DD-NNN-P1", "type": "IMPROVEMENT | IMPLEMENTATION | FIX",
      "proposal": "[...]", "evidence": ["S1", "S3"], "confidence": "High | Medium | Low",
      "impact": 1, "effort": 1, "score": 3.0,
      "owner": "[skill/agent]", "local_targets": ["path/to/file"],
      "status": "proposed | applied | declined", "applied_to": "[path]",
      "reason": "[why declined]" }
  ],
  "reviews": [
    { "artifact": "design/game-brief.md", "date": "YYYY-MM-DD",
      "verdict": "APPROVED | NOT APPROVED | NOT ASSESSED",
      "reason": "[...]", "findings": ["[...]"],
      "outcome": "approved | corrected | kept | cancelled | open",
      "round": 1 }
  ]
}
```

A source with `status: dead` is never cited as evidence. A proposal that loses
all its evidence drops to `Low` confidence or is removed with a note.

### Lifecycle

`/spy --status` lists proposals by status. `/spy --apply <id>` sets `applied`,
`applied_to` and the date; `/spy --decline <id> [reason]` sets `declined` with
the reason. Both require the question-widget approval and update the `.md` and
`.json` in the same write. A proposal id is never reused: a re-scan updates an
existing proposal's evidence instead of creating a duplicate (match by type and
normalized text).

### Scorecard

Each proposal carries `impact` and `effort` from 1 (low) to 5 (high), its
`confidence`, and `score = impact × confidence_weight ÷ effort`, with
`High=3`, `Medium=2`, `Low=1`, rounded to one decimal. Options and proposals
are presented in descending score order; ties keep the agent's order.

### Research budget and queries

Defaults: `sources=8`, `calls=20`; override with `--budget sources=N,calls=N`.
Stop early when two independent sources corroborate a claim that drives a
proposal. The 3-6 planned queries are recorded in the scan so the research is
reproducible. Every URL is opened at scan time: record its status and mark it
`dead` when it no longer resolves.

### Decision matrix

When the brief names one decision, the scan adds a decision matrix: one row per
option with evidence source ids, the trade-off and the recommendation. The
question options trace to these rows; no option is added that the matrix does
not contain.

### Local reapplication map

Each proposal names `local_targets`: the files or systems (found with Grep)
that would change if it were applied, or `none found`.

## When to scan

- **`/brainstorm`** — mandatory, both branches, after the project-kind gate and
  before any concept question. Brief: engine/platform/stage, sector, and the
  decision to inform. The game branch reads no software reference; the app/tool
  branch reads no game director gate.
- **`/spy`** — direct invocation uses the same protocol and writes nothing.
- **Downstream skills** (`/prototype`, `/start`, `/next-step`, `/map-systems`,
  `/design-system`, `/create-architecture`, `/quick-design`) — read
  `design/external-scan.md` before deciding; use `proposed` rows as inputs. A
  new scan happens only if the file is missing or stale, the sector changed, or
  a decision needs evidence the file does not have. Offer it as an option, never
  as an unasked detour.

A scan is **stale** when any of these is true: the sector or platform changed,
a pending decision has no matching proposal row, or the scan is older than 30
days. Otherwise reuse it and spawn `@spy` only for the specific gap.

## Sector scope

- **Game:** genre, mechanic or theme, platform. Shipped games, prototypes,
  post-mortems, engine samples, repositories and genre pages. Market numbers
  need a source; otherwise say "not researched".
- **App/tool:** category, shape (CLI, app builder, data/internal tool, framework),
  platform. Repositories and their source tree, official docs, changelogs,
  developer write-ups, product sites and app-store listings.
- Prefer the last 12 months and name the recency of each source. Cross-engine
  or cross-platform findings are context, not recommendations. Research is for
  personal, non-commercial study: mechanics, rules and design ideas may be
  studied and reapplied freely, with the source credited. Licence is recorded
  only when code or assets would actually be reused; it never blocks a mechanic
  reapplication.
- `@spy` re-checks every assertion against the opened source before reporting
  it: fact vs inference, recency, corroboration, and conflicts. A claim that
  drives a suggestion needs a second independent source or an explicit `Medium`/
  `Low` confidence. `NOT ASSESSED` is preferred to a confident guess.

## Consuming the scan

- A consuming skill reads the proposals before it builds its own options for
  that decision, and presents each `proposed` row as written: adopt, defer or
  reject, with the Spy's recommendation first.
- It never regenerates the proposal set from the same research, and never
  substitutes a different option silently. When its own default suggestion
  conflicts with a proposal, the proposal is shown first and the default is
  labelled as an alternative with the reason.
- It adds an option only when no proposal covers the decision (for example
  "research another target" or "decide without external research").

## Reviewing what was created

Everything created from the scan — the applied proposal, the brief, a GDD
section, code — goes back to `@spy` before it is called done, **even when the
user chose it**. The spy compares it with the scan and returns a verdict, a
reason and one question with Correct / Keep / Cancel.

- **APPROVED**: record it (`spy-review.py record ... --outcome approved`) and
  go on.
- **NOT APPROVED**: show the reason and findings, ask the question, then:
  **Correct** — apply the corrections (with the artifact's own write approval)
  and review again (max 2 rounds, then report); **Keep** — record `kept` with
  the user's reason; **Cancel** — discard or revert the artifact and record
  `cancelled`.
- **NOT ASSESSED**: name what could not be read; it is not an approval.

`python3 .claude/scripts/spy-review.py loop-check --scan design/external-scan.json
--strict` must pass before the skill's final verdict: an open review is not done.

## Approval boundary

1. `@spy` returns four parts only: sourced brief, local comparison, typed
   reapplication proposals, and one question with 2-4 options for the
   orchestrator. It writes no file and calls no question tool.
2. The orchestrator asks that question through the widget. Only then does it
   offer the scan for writing: "May I write this to `design/external-scan.md`?"
   This may be the same approval as the brief write, as long as both paths are
   named in the question.
3. Applying a proposal to a brief, GDD, ADR or code follows that document's own
   write approval. Mark the proposal `applied` in that approved write or in a
   separate approved scan update, naming the file changed.
4. `declined` records the reason. No proposal disappears silently.
5. `NOT ASSESSED — NO DATA` is written as the scan verdict with no invented
   sources; the downstream skill proceeds from the user's words and says no
   external reference was found.

## Handoff

`@spy` output → `design/external-scan.md` → concept/brief questions →
downstream skills read proposals → user approves each application → status is
recorded. The scan is evidence, never a decision made on the user's behalf.
