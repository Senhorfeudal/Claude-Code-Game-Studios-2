---
name: spy
description: "Batedor externo de setor — varre web, fóruns, lojas de apps e GitHub em busca do que há de novo e diferente em um setor de jogos ou software, e retorna aprendizados com fonte reaplicáveis a este projeto. Use quando pesquisa fora do repo mudaria uma decisão."
argument-hint: "[research brief: engine, platform, feature and decision]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Agent, AskUserQuestion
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

This skill makes the `spy` agent reachable from the skill list. It is
read-only: it writes no files and changes no code. The agent researches what
is different out there in a game or software sector; this skill owns the
question widget and puts the agent's recommendation to the user. The shared
protocol is `.claude/docs/external-scan.md`; the artifact is
`design/external-scan.md`.

## Phase 1 — Build a narrow brief

Read `project.yaml` for project kind, engine, platform and stage. Read the
concept or GDD in scope and `design/external-scan.md` if it exists. If the
invocation already names the sector, feature and decision, use that brief.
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

## Phase 2 — Delegate to the agent

If the runtime has no `Agent` tool, answer
`NOT ASSESSED — NO AGENT TOOL` and name the `spy` agent for direct invocation.
Otherwise spawn **one** `spy` subagent with a brief containing:

- the project kind (game or app/tool), engine, platform and stage from `project.yaml`
- the sector (game genre/theme or software category and shape), the feature or
  mechanic, and the decision the research must inform
- the local files read in Phase 1, with no pasted document contents
- the agent's output contract: research brief table, local comparison, typed
  suggestions with a reapplication and owner, and one question with 2-4 options
- whether an existing `design/external-scan.md` should be updated or reused

Never ask a question from the subagent: it has no question widget. Never accept
a raw research dump as the final answer. If the agent reports
`NOT ASSESSED — NO DATA`, keep that verdict and surface it in Phase 3.

## Phase 3 — Deliver the decision

Use the agent's **Question for the orchestrator** verbatim in a single question
tool call. Keep the agent's 2-4 short options, recommendation and trade-offs;
do not rewrite them into a longer essay or put the research table before the
call. The user's answer is the decision; report only the chosen option and the
sources needed to justify it.

The agent's question and options are the decision set: never add, rename,
reorder or replace them, and mark the option it recommended. The only extra
options allowed, and only when absent, are "research another target" and
"decide without external research". After the answer, do not re-open the
decision or offer an alternative set the scan did not contain.

After the answer, offer the scan for writing through the same widget: "May I
write this to `design/external-scan.md`?" Write the file in the format from
`.claude/docs/external-scan.md` only on explicit approval; mark proposals
`proposed`. Then offer one follow-up through the same widget: `prototype`,
`design-system`, `create-architecture`, `code-review`, or "research another
target". Do not start that work or apply a proposal without a separate
confirmation.

**Verdict:** `COMPLETE — research delivered` after the user answers,
`COMPLETE — research declined` when they skip external research, or
`NOT ASSESSED — <reason>` when the agent or widget could not run.

---

## Next step

After the verdict, offer `/next-step` for what to do in the project now.
