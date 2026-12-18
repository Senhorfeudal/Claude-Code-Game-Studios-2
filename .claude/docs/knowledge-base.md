# Knowledge base — shared learning across skills and agents

`design/knowledge-base.json` is the project's reusable learning: every insight
the spy produced, versioned and reviewed, plus who has used it. It is a
**reference, not evidence** — an entry keeps its sources, and a consumer
re-checks them before treating anything as fact.

## Entry lifecycle

`active` → `revised` (v2, v3, …) → `deprecated`. Ids never change, the version
increments on every revision, and `history` keeps the old text and the reason.
A deprecated entry is never deleted: it stops appearing in briefs but its
history and consumers stay.

## Consumer rule (every skill and agent)

1. Before a design decision, read the brief for your skill:
   `python3 .claude/scripts/knowledge-base.py brief --for <skill-id> [--topic ...]`
2. Cite the KB id in your output when you use an entry.
3. Record it:
   `python3 .claude/scripts/knowledge-base.py use --id KB-NNN --skill <skill-id> --artifact <path>`
4. If an entry is revised after you used it, `consumers --stale` lists you:
   re-check the artifact against the new version before relying on it.
5. Never treat an entry as proof: open its sources again.

## Growing the base

`/spy` ingests its scan after the review loop
(`knowledge-base.py ingest --scan design/external-scan.json`). Any skill may
`add` or `revise` an entry when it learns something reusable, with the user's
approval, and `diff` shows what changed since the previous snapshot.
