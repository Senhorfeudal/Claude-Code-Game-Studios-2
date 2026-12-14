# Architecture sketches

One sketch per new system, written by `lead-programmer` before implementation
starts. A sketch records the proposed module boundaries, contracts and data flow
so the user can accept, change or reject the design before code exists. It is a
design artifact, not source code: the sketch path is proposed to the user like
any other write, and no implementation starts before the sketch is `accepted`.

## Naming

`docs/architecture/sketches/<system>.md` — one file per system, `<system>` in
lowercase kebab-case matching the system id used in the GDDs and ADRs (for
example `combat-system.md`).

## Status lifecycle

- `proposed` — the sketch is written and waiting for the user's decision.
- `accepted` — the design is approved and implementation may start. Only the
  user (or `technical-director` on the user's explicit confirmation) moves a
  sketch to `accepted`.
- `superseded` — a newer sketch replaced this one. The file stays on disk and
  its `Superseded by:` line points at the successor; the successor's
  `Supersedes:` line points back at it.

Every sketch carries `Owner: lead-programmer` plus `Supersedes:` and
`Superseded by:` lines (`none` when they do not apply).

## Template

Copy this block into the new sketch and fill each section:

```markdown
# <system>

Status: proposed
Owner: lead-programmer
Supersedes: none
Superseded by: none

## Context

## Module boundaries

## Interfaces (contracts)

## Data flow

## Dependency direction

## Risks

## Alternatives considered

## Decision
```
