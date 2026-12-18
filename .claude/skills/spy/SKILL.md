---
name: spy
description: "Batedor externo de setor — varre web, fóruns, lojas de apps e GitHub em busca do que há de novo e diferente em um setor de jogos ou software, e retorna aprendizados com fonte reaplicáveis a este projeto. Use quando pesquisa fora do repo mudaria uma decisão."
argument-hint: "[research brief: engine, platform, feature and decision] [--status | --apply <id> | --decline <id> [reason] | --full | --budget sources=N,calls=N | --recheck <path>]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Agent, AskUserQuestion, Bash(python3 .claude/scripts/sector-profile.py*), Bash(python3 .claude/scripts/source-score.py*), Bash(python3 .claude/scripts/spy-review.py*)
model: sonnet
---

### Language Matching (non-negotiable)

Detect the user's language from their current message before replying. Use that
same language for every prose reply, explanation, status update, question,
question option, option description, free-text prompt and write-approval ask.
Keep code, commands, file paths, agent/skill ids, engine/API names and verdict
keywords (`PROCEED`, `PIVOT`, `KILL`, `COMPLETE`, `NOT ASSESSED`) unchanged;
translate only the surrounding prose. If the message mixes languages, follow the
language used for requests and decisions; if there is no signal, use Portuguese
(the template default). Keep that language for the run; if the user switches
language, switch with them. This adds to, and never weakens, the
`### Question Delivery (all runtimes)` rule: when a pending question is returned
to an orchestrator, write the question and its options in the user's language so
the widget can present them unchanged.

# Spy — external sector scout

This skill makes the `spy` agent reachable from the skill list. The research is
read-only: the agent writes no file and changes no code. The agent researches
what is different out there in a game or software sector; this skill owns the
question widget, the research budget, the scan lifecycle and every file write.
The shared protocol is `.claude/docs/external-scan.md`; the artifacts are
`design/external-scan.md` (human view) and `design/external-scan.json` (machine
view), updated together.

## Modes and flags

`/spy` with a brief runs Phases 1-3. Flags change the mode without a new scan:

- `--status` — read `design/external-scan.json` (fall back to the `.md` table)
  and list proposals grouped by status, with id, score, owner and applied path.
  Ends the run: `COMPLETE — status reported`.
- `--apply <id> [--to <path>]` — ask "May I mark `<id>` applied in
  `design/external-scan.md` and `design/external-scan.json`?" through the
  widget, then set `status: applied`, `applied_to` and the date in both files:
  `COMPLETE — proposal applied`.
- `--decline <id> [reason]` — same approval, then `status: declined` with the
  reason: `COMPLETE — proposal declined`.
- `--full` — ignore the existing scan and research from scratch (source ids
  restart at `S1`).
- `--budget sources=N,calls=N` — override the default budget.
- `--recheck <path>` — send one created artifact back to the spy for review now
  (Phase 4), without a new scan.

Unknown ids end with `NOT ASSESSED — UNKNOWN PROPOSAL <id>`. A lifecycle flag
never starts a scan and never writes without the widget approval.

## Phase 1 — Build a narrow brief

Read `project.yaml` for project kind, engine and platform. Read the project
stage from `production/session-state/active.md` when it exists; never assume the
stage is in `project.yaml`. If `project.yaml` is missing (empty workspace), add
"game or app/tool?" and the platform to the Phase 1 question instead of
guessing. Read the concept or GDD in scope and `design/external-scan.md` if it
exists (treat it as stale when the sector or platform changed, when a pending
decision has no matching proposal, or when the scan is older than 30 days). If
the invocation already names the sector, feature and decision, use that brief.
Otherwise call the question tool immediately, with no reasoning or draft text
before it:

- Question: "What sector should the external scout research, and what decision must it inform?"
- Options: "Similar games for this mechanic", "Open-source implementations",
  "Software category and competitors", "Decide without external research"
- The runtime's free-text affordance covers a custom brief; say so in the question
- Mark one option as recommended with the trade-off in its description

A skipped or dismissed question is not an answer: re-ask once through the
widget, then use the plain-text fallback in `.claude/docs/automation-modes.md`.
Only a real choice proceeds. **Decide without external research** ends with
`COMPLETE — research declined`.

### Plan the research

Before delegating, write 3-6 search queries from the project kind, sector,
platform and decision: one broad, two or three specific, one for the
engine/platform and one for open-source implementations. Record them in the
scan (`queries`) so the research is reproducible.

Defaults: budget `sources=8`, `calls=20`; stop early when two independent
sources corroborate a claim that drives a proposal. On a re-scan (a scan exists
and is not stale), start from the sector profile instead of from zero:

    python3 .claude/scripts/sector-profile.py seed --sector "<sector>"

The profile (`design/external-scan-profiles/<sector-slug>.json`) lists the
sources earlier scans already opened. Pass its active sources to the agent brief
so it researches only the gap, keep the previous source ids, and list what is
new since the scan. Re-check every profiled source before citing it: the profile
is a starting list, never evidence. Research only the gap: the decision without
a matching proposal, the changed sector, or a dead source.

## Phase 2 — Delegate to the agent

If the runtime has no `Agent`/`subagent` tool, answer
`NOT ASSESSED — NO AGENT TOOL` and name the `spy` agent for direct invocation.
The agent needs web access (`WebSearch`/`WebFetch`; in OpenCode `websearch`/
`webfetch`); if neither exists, answer `NOT ASSESSED — NO WEB TOOLS` instead.
Otherwise spawn **one** `spy` subagent with a brief containing:

- the project kind (game or app/tool), engine and platform from `project.yaml`,
  plus the stage from session state when known
- the sector (game genre/theme or software category and shape), the feature or
  mechanic, and the decision the research must inform
- the local files read in Phase 1, with no pasted document contents
- the research budget (`sources`, `calls`) and the 3-6 planned queries
- for a re-scan, the source ids to keep and the proposals that already exist
  (match by type and normalized text so ids stay stable)
- when the brief names one decision, ask for the decision matrix (options ×
  evidence × trade-off × recommendation) instead of a generic scan
- the agent's output contract: research brief table, local comparison, typed
  suggestions with a reapplication, owner, impact/effort/confidence and local
  file targets, and one question with 2-4 options
- whether an existing `design/external-scan.md` should be updated or reused

Never ask a question from the subagent: it has no question widget. Never accept
a raw research dump as the final answer. If the agent reports
`NOT ASSESSED — NO DATA`, keep that verdict and surface it in Phase 3.

## Phase 3 — Deliver the decision

Use the agent's **Question for the orchestrator** verbatim in a single question
tool call. Deliver it as a checkable option list: set `multiple: true` when the
runtime supports it (the widget renders each option with a checkbox), keep each
option's label and trade-off description, and rely on the runtime's free-text
field at the end (`custom`) so the user can mark an option **or write their own**.
One question per call. With no widget, print the options as a short numbered
list ending with "or write your own answer". Mark one option unless the user
means to combine them: a combination is read as "do both", and a contradictory
pair (adopt + reject) is re-asked once. Keep the agent's 2-4 short options,
recommendation and trade-offs; do not rewrite them into a longer essay or put
the research table before the call. The user's answer is the decision; report only the chosen option and the
sources needed to justify it. The agent orders its options by the scorecard
`Impact × Confidence ÷ Effort` (High=3, Medium=2, Low=1); keep that order.

The agent's question and options are the decision set: never add, rename,
reorder or replace them, and mark the option it recommended. The only extra
options allowed, and only when absent, are "research another target" and
"decide without external research". After the answer, do not re-open the
decision or offer an alternative set the scan did not contain.

Locate the `## Question for the orchestrator` block (the fixed marker from the
agent contract). If it is absent, or has fewer than two options, do not present
the research as final: re-run it once asking for the missing part. If it still returns none, build the question yourself from the
proposals: the recommendation line first, then the highest-scored proposal as
`[A]`, the next as `[B]`, and "decide without external research" / "research
another target" as the remaining options, each with its trade-off. The research
never ends without a decision widget.

After the answer, offer the scan for writing through the same widget: "May I
write this to `design/external-scan.md` and `design/external-scan.json`?" Write
both files in the format from `.claude/docs/external-scan.md` only on explicit
approval, with stable ids, the scorecard and proposals marked `proposed`.

**Budget check.** Before presenting the scan, count its Sources rows against the
budget (`sources`, default 8). Above it, do not write silently: ask whether to
raise the budget or drop the weakest sources (lowest evidence strength first),
and record the final count in the scan.

The same widget offers the two optional post-write steps as a multi-select, and
each runs only when marked:

- **Score the sources** (write the evidence strengths back): run
  `python3 .claude/scripts/source-score.py --scan design/external-scan.json --write`.
  Unmarked, do not run it; if the user asked for the breakdown only, run it
  without `--write` (or with `--md`). The score comes from documented factors -
  recency measured from the scan's own date, source type from the URL and
  corroboration between sources - never from the proposal text. A proposal is
  never upgraded above its weakest source: its confidence is capped at the
  minimum strength of its evidence sources and only lowered, never raised.
- **Update the sector profile**, when `design/external-scan-profiles/<sector-slug>.json`
  exists: run
  `python3 .claude/scripts/sector-profile.py update --sector "<sector>" --scan design/external-scan.json`.
  The script only writes the profile; it never edits the scan or a GDD.

Then offer one follow-up through the same widget: `prototype`, `map-systems`,
`design-system`, `create-architecture`, `code-review`, or "research another
target". Do not start that work or apply a proposal without a separate
confirmation; a later application goes through `--apply <id>`.

## Phase 4 — Review loop

Every artifact created from this scan goes back to the spy before it is called
done, **even when the user chose it**: an applied proposal, the brief or GDD
section it fed, code written from it, or a path given by `--recheck <path>`.

Send it with the scan as context and require the review contract: verdict
(`APPROVED` / `NOT APPROVED` / `NOT ASSESSED`), a reason citing source ids,
findings, and one question with Correct / Keep / Cancel. The spy may use up to
3 helper subagents for the review when the artifact is large or spans domains.

- **APPROVED** — record it and go on:
  `python3 .claude/scripts/spy-review.py record --scan design/external-scan.json --artifact <path> --verdict APPROVED --reason "<the spy's reason>"`.
- **NOT APPROVED** — show the reason and findings, then ask through the widget:
  "The spy did not approve [artifact]: [reason]. What do you want to do?"
  Options: `Correct it` (the spy's smallest change), `Keep it` (accept the
  deviation), `Cancel it` (discard it).
  - **Correct:** apply the corrections (each write needs its own approval),
    record `--outcome corrected`, and send it back (round 2). After 2 rounds,
    report the remaining findings and stop: never a third silent round.
  - **Keep:** record `--outcome kept` with the user's reason; the deviation is
    noted in the scan.
  - **Cancel:** discard or revert the artifact (with approval) and record
    `--outcome cancelled`.
- **NOT ASSESSED** — name what could not be read; it is not an approval. Ask
  whether to supply the missing input or keep the artifact with the risk noted.

Before the final verdict, run
`python3 .claude/scripts/spy-review.py loop-check --scan design/external-scan.json --strict`.
An open review means the run is not `COMPLETE`: print
`NOT ASSESSED — open review: [artifact]` and repeat the Correct / Keep / Cancel
question.

When the loop closes and a sector profile exists, offer one more question
through the widget: "May I record what these reviews taught in the sector
profile?" On yes run
`python3 .claude/scripts/sector-profile.py learn --sector "<sector>" --scan design/external-scan.json`.
It turns the outcomes into each source's reliability, the queries that worked
and the lessons the next scan seeds from; it never edits the scan or a GDD.

Finally, offer to feed the shared learning base through the widget: "May I add
this scan's proposals to the knowledge base?" On yes run
`python3 .claude/scripts/knowledge-base.py ingest --scan design/external-scan.json`.
The base (`design/knowledge-base.json`) is what every other skill reads
afterwards; the scan stays the evidence behind each entry.

**Verdict:** `COMPLETE — research delivered` after the user answers,
`COMPLETE — reviewed` when every created artifact has a closed review,
`COMPLETE — research declined` when they skip external research,
`COMPLETE — status reported`, `COMPLETE — proposal applied`,
`COMPLETE — proposal declined` for the lifecycle flags, or
`NOT ASSESSED — <reason>` when the agent, the widget or an open review could not
be resolved.

---

## Next step

After the verdict, offer `/next-step` for what to do in the project now.
