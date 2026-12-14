# /architecture-review — Phase 7: Output the Review Report

> Part of `/architecture-review`. `SKILL.md` names when to read this file; the settings it
> resolved and the rules under its later headings still apply here.

## Phase 7: Output the Review Report

```
## Architecture Review Report
Date: [date]
Mode: [full / coverage / consistency / engine / single-gdd path/to/gdd.md]
Workflow: [the resolved workflow tier]
Engine: [name + version, or "none configured"]
GDDs Reviewed: [N]
ADRs Reviewed: [M]
Ledger: docs/architecture/architecture-review-[date].json

[the receipt — one Reviewed-Content-Hash line per review input, taken in
 Phase 8 when the report is written, never in this draft. Phase 1a's freshness
 check reads them, with the Mode and Workflow lines, on the next run]

---

### Traceability Summary
Total requirements: [N]
✅ Covered: [X]
⚠️ Partial: [Y]
❌ Gaps: [Z]

### Coverage Gaps (no ADR exists)
For each gap:
  ❌ TR-[id]: [GDD] → [system] → [requirement]
     Suggested ADR: "/architecture-decision [suggested title]"
     Domain: [Physics/Rendering/etc]
     Engine Risk: [LOW/MEDIUM/HIGH]

### Cross-ADR Conflicts
[List all conflicts from Phase 4]

### ADR Dependency Order
[Topologically sorted implementation order from Phase 4 — dependency ordering section]
[Unresolved dependencies and cycles if any]

### GDD Revision Flags
[GDD assumptions that conflict with verified engine behaviour — from Phase 5b]
[Or: "None — all GDD assumptions consistent with verified engine behaviour"]

### Engine Compatibility Issues
[List all engine issues from Phase 5]

### Architecture Document Coverage
[List missing systems and orphaned architecture from Phase 6]

### Coverage Trend (previous reviews)
[`arch-review-ledger.py diff` summary: NEW / RECURRING / REOPENED / RESOLVED
counts and the coverage line, then the `trend` table when prior reviews exist.
First review for this project: say so.]

---

### Verdict: [PASS / NOT ASSESSED / CONCERNS / FAIL]

PASS: All requirements covered by **Accepted** ADRs, no conflicts, engine consistent
NOT ASSESSED: The review could not be performed over its stated scope — name why
CONCERNS: Some gaps, partial coverage, or coverage resting on `Proposed` ADRs,
      but no blocking conflicts
FAIL: Critical gaps (Foundation/Core layer requirements uncovered),
      or blocking cross-ADR conflicts detected

**`NOT ASSESSED` ranks above PASS and below CONCERNS and FAIL.** Emit it when:

- **No ADRs exist, or none could be read.** Zero requirements traced is not full
  coverage — it is an untraced architecture, and a matrix of `❌ Gap` rows at
  least says so while an empty matrix says nothing.
- **The requirement source is missing** — no `tr-registry.yaml` and no GDD
  requirements to trace *from*. A review with no left-hand column cannot report
  coverage; it can only report that it had nothing to compare.
- **An ADR is unreadable or has no `## Status`**, so its rows are `❓` and their
  coverage is unknown rather than absent.
- **Phase 6 could not run** — no `docs/architecture/architecture.md`. It must
  appear as a named `NOT ASSESSED` **line item** in the report rather than as
  absent findings. ADR traceability can still be complete, so a CONCERNS or FAIL
  finding elsewhere still stands; but in `full` mode, whose scope includes
  Phase 6, the verdict cannot be PASS — a review that could not look at part of
  its scope has not shown that part is sound, so it is NOT ASSESSED.
- **No engine is configured** (`full` and `engine` modes) — Phase 5 has no pinned
  engine reference to audit the ADRs against, and the specialist look was
  skipped. Record the `Engine validation: NOT ASSESSED` line item; like Phase 6
  above, it keeps the verdict from PASS.

Do not resolve any of these to PASS on the grounds that no gap was *found*. No
gap was looked for.

### Blocking Issues (must resolve before PASS)
[List items that must be resolved — FAIL verdict only]

### Required ADRs
[Filled from the planner, never hand-written, most foundational first:

Bash: python3 .claude/scripts/adr-gap-plan.py --root .

Paste its table here. It proposes one ADR per uncovered group, ordered by layer
then requirement count, each with its requirements, layer, priority and
dependencies; the evidence lines under the table name the GDD, the registry
line and any ADR that cites each requirement. When it prints "no TR registry:
cross-check skipped", keep that line: the section was not assessed, not empty.]
```

---
