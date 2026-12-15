---
name: architecture-decision
description: "Cria um ADR documentando uma decisão técnica: contexto, alternativas consideradas, consequências."
argument-hint: "[title | retrofit <path> | accept <ADR-id>] [--review full|lean|solo]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Edit, Agent, AskUserQuestion, Bash(wc -c *), Bash(bash "*/.claude/skills/architecture-decision/../../hooks/yaml-helper.sh" resolve_config *), Bash(bash .claude/scripts/registry.sh *), Bash(python3 .claude/scripts/adr-ledger.py *), Bash(python3 .claude/scripts/adr-check.py *), Bash(python3 .claude/scripts/adr-accept-queue.py *), Bash(python3 .claude/scripts/adr-skeleton.py *), Bash(python3 .claude/scripts/adr-options.py *)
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

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys review_mode,automation,workflow,docs.density,team.size`

Resolved above — use as-is; `--review` overrides `review_mode`. No block →
defaults in `.claude/docs/config-resolution.md`.

# Architecture Decision

When this skill is invoked:

## 0. Parse Arguments — Detect Retrofit / Acceptance Mode

See `.claude/docs/director-gates.md` for the full check pattern. Individual gate definitions live in `.claude/docs/director-gates/[gate-id].md` — the spawned agent reads its own gate file; do not read it in the parent session.

Every `AskUserQuestion` call follows `.claude/docs/automation-modes.md`
(collaborative asks always · guided major-only · autonomous logs and proceeds;
`automation_always_ask` categories always prompt).

**`team.size`**: which agents validate this ADR (orthogonal to review_mode/workflow).
- **`individual`** (default): `technical-director` (TD-ADR) + the engine-specialist.
- **`small`** and **`studio`**: the same two. This skill spawns no engine
  sub-specialist and no adversarial reviewer at any size.

**`docs.density`** — it controls the *depth* of the ADR's prose sections, not
which sections the skeleton emits (that is fixed). `modes.rigor` sets it
alongside `workflow`; set `docs.density` explicitly to vary ADR verbosity alone:
`terse` (the default, via `rigor: minimal`) = decision + alternatives as bullets, one line of rationale each;
`balanced` = paragraph per section with light rationale (`rigor: standard`); `thorough` =
full prose with trade-offs and worked rationale in Decision, Alternatives, and
Consequences. Apply it to the prose sections; the Engine Compatibility, ADR
Dependencies, and GDD Requirements tables are structural and stay whole at every
density.

**`workflow`** (see `.claude/docs/workflow-modes.md`):
- `full` — all ADRs on the required ADR list must be completed.
- `standard` — critical ADRs only (Foundation-layer systems).
- `minimal` — not required. Can still be run voluntarily.

**If the argument starts with `retrofit` followed by a file path**

**Read `references/0-retrofit.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

**If the argument starts with `accept` followed by an ADR id**

**Read `references/0-accept.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

If NOT in retrofit or acceptance mode, proceed to Step 1 below (normal ADR authoring).

**No-argument guard**: If no argument was provided (title is empty), ask before
running Phase 0:

> "What technical decision are you documenting? Please provide a short title
> (e.g., `event-system-architecture`, `physics-engine-choice`)."

Use the user's response as the title, then proceed to Step 1.

---

## 1. Load Engine Context (ALWAYS FIRST)

**Read `references/1-engine-context.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## 2. Determine the next ADR number

Scan `docs/architecture/` for existing ADRs to find the next number. The same
number is computed by `.claude/scripts/adr-skeleton.py` (highest `adr-NNNN`
seen plus one, so a gap is never reused), which prints it in the skeleton
heading at Step 5.

---

## 3. Gather context

**Read `references/3-gather-context.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## 4. Guide the decision collaboratively

**Read `references/4-decide.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

Once the alternatives are gathered and before asking the user to choose, run
the options matrix and present it with the question:

    python3 .claude/scripts/adr-options.py --options <file|->

Write the options as a JSON list or a markdown `Option | Pros | Cons | Engine
risk | Effort` table first. The script validates each option (a name, at least
one pro and one con; a single option or a duplicate name is an error) and scores
engine fit, effort and net pros minus cons, ordered, ending with a
`RECOMMENDED:` line and its reason. Show the matrix, then let the user choose:
it observes, it never writes the ADR and never decides for them.

## 5. Generate the ADR

Generate the skeleton first and fill it, instead of starting from the template
by hand:

    python3 .claude/scripts/adr-skeleton.py --title "<title>" [--system <system>] --out docs/architecture/adr-NNNN-<slug>.md

It fills only what the project already answers: the next number and title,
Status `Proposed` with the acceptance note, today's Date and Last Verified,
Engine (and Layer when `--system` resolves in `systems-index.md`), the ADR
Dependencies table, and one GDD Requirements row per active TR id of the
system. Domain, Knowledge Risk, Context, Decision and Alternatives stay
prompts: decide those in Step 4, never let the skeleton choose. `--out` refuses
an existing file without `--force`.

**Read `references/5-generate.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

After the ADR file is written (and before the registry update and the closing next-steps widget), validate it:

    python3 .claude/scripts/adr-check.py --adr docs/architecture/adr-NNNN-[slug].md --strict

Fix every ERROR it reports in the ADR, then re-run it until it is clean. Warnings are shown to the user but do not block. If the checker cannot run, say so explicitly and do not claim the ADR was validated.

## 6. Closing Next Steps

After the ADR is written (and registry optionally updated), refresh the ADR ledger before closing with `AskUserQuestion`.

Run `python3 .claude/scripts/adr-ledger.py scan` and then `python3 .claude/scripts/adr-ledger.py status` from the project root (add `--root <path>` only when the project root is not the current directory). Show the status rows to the user: Proposed ADRs, ADRs with no `## Status`, stale `Last Verified` dates, superseded ADRs with no successor named, duplicate numbers and numbering gaps. The script only reports; never edit an ADR because of a row it prints.

Then offer to write the ledger with `AskUserQuestion`:

> "ADR ledger refreshed. May I save it to `docs/architecture/adr-ledger.json`?"
> - [A] Yes — write the ledger (`adr-ledger.py scan --write`)
> - [B] Not now

Then run the acceptance queue:

    python3 .claude/scripts/adr-accept-queue.py

Show the queue with the just-written ADR's row first, then the rest in the script's order. When that row is `READY TO ACCEPT`, add an "Accept [ADR-NNNN] now" option to the widget below (`/architecture-decision accept ADR-NNNN`); when it is `BLOCKED BY` or `INCOMPLETE`, say why on its row and do not offer acceptance.

Before generating the widget:
1. Read the `## Required ADRs` section of `docs/architecture/architecture.md` (by section) and list `docs/architecture/adr-*.md`: a required ADR with no file is still unwritten. Without `architecture.md`, look for ADRs flagged in technical-preferences.md or systems-index.md as prerequisites
2. Check if all prerequisite ADRs are now written. If yes, include a "Start writing GDDs" option.
3. List ALL remaining priority ADRs as individual options — not just the next one or two.

Widget format:
```
ADR-[NNNN] written and registry updated. What would you like to do next?
[1] Write [next-priority-adr-name] — [brief description from prerequisites list]
[2] Write [another-priority-adr] — [brief description]  (include ALL remaining ones)
[N] Accept ADR-[NNNN] now — run `/architecture-decision accept ADR-[NNNN]` (only when the queue says READY TO ACCEPT)
[N+1] Start writing GDDs — run `/design-system [first-undesigned-system]` (only show if all prerequisite ADRs are written)
[N+2] Stop here for this session
```

If there are no remaining priority ADRs and no undesigned GDD systems, offer only "Stop here" (plus "Accept [ADR-NNNN] now" when the queue says READY TO ACCEPT) and suggest delegating `/architecture-review` to a subagent (fresh context, same session).

**Always include this fixed notice in the closing output (do NOT omit it):**

> To validate ADR coverage against your GDDs, delegate `/architecture-review` to a
> **subagent** (fresh context window, same session).
>
> **Never run `/architecture-review` inline in the session that wrote the ADRs.**
> The reviewing agent must be independent of the authoring context to give an unbiased
> assessment. A subagent's own context window keeps that independence; running it
> inline here would invalidate the review.

**Do NOT unblock stories here.** This ADR is `Proposed` — Step 5 guarantees it,
and a story blocked *pending this decision* is still pending it. Unblocking on
authoring defeats the guard at the moment it becomes relevant: the pipeline
appears to flow while running on decisions nobody has accepted.

Instead, tell the user what is now waiting on acceptance:

> "ADR-NNNN is written and `Proposed`. [N] stories remain `Blocked` pending it.
> Run `/architecture-decision accept ADR-NNNN` when the decision is settled —
> that is what moves them to `Ready`."

List the blocked stories by path so the cost of leaving it Proposed is visible.
(Acceptance has consequences enforced across many skills and an authority
recorded in only a few, so the route between them must stay explicit.)
