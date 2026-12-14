---
name: next-step
description: "Nomeia o único próximo passo: fazer um jogo, mudá-lo depois de jogar, fazê-lo crescer, ou o próximo passo do modo estúdio. Use quando perguntarem o que fazer a seguir, ou estiver travado."
argument-hint: "[optional: what you just finished, e.g. 'finished design-review' or 'stuck on ADRs']"
user-invocable: true
allowed-tools: Read, Glob, Grep, Agent, AskUserQuestion, Bash(bash "*/.claude/skills/next-step/../../hooks/yaml-helper.sh" resolve_config *), Bash(bash "*/.claude/skills/next-step/../../scripts/story-status.sh"), Bash(bash .claude/scripts/story-status.sh*), Bash(bash .claude/scripts/artifact-check.sh *), Bash(bash ".claude/scripts/artifact-check.sh" *), Bash(bash ./.claude/scripts/artifact-check.sh *), Bash(git log *), Bash(python3 .claude/scripts/next-step-ledger.py*), Bash(python3 .claude/scripts/next-step-check.py*), Bash(python3 .claude/scripts/catalog-check.py*)
model: haiku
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

# Next Step — What Do I Do Next?

This skill is read-only for project content: it reports findings and writes no
project files. Its writes are session state and scratch: each recommended run is
appended to `production/session-state/next-step-ledger.json` and the option menu
is written to `/tmp/opencode/next-step-menu.md` for checking (Step 7b).

This skill figures out where the project is and tells you the one thing to do
next. The main path comes first: make a game (`/prototype`), change it after you
play it, then grow it into a project you keep building. The stages below, with
their design documents, agents, `team-*` pipelines and stage gates, are **studio
mode**, the path at `workflow` `standard` or `full`. It is **lightweight** — not a full
audit. For a full gap analysis, use `/project-stage-detect`.

## Live Project State

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys project.stage,workflow`

These are resolved before this skill runs. Use them as-is:

- **`project.stage`** from the config block is the authoritative phase for Step 2
  — it already applies the `project.yaml` → `production/stage.txt` fallback, and
  preserves values containing spaces (`Systems Design`).
- **`workflow`** from the config block is the tier for Steps 2 and 5 — do not re-read it.
- If no config block rendered, shell preprocessing is disabled; fall back to the
  defaults in `.claude/docs/config-resolution.md`.

---

## Step 1: Read the Catalog

Read `.claude/docs/workflow-catalog.yaml`. This is the authoritative list of all
phases, their steps (in order), whether each step is required or optional, and
the artifact globs that indicate completion.

---

## Step 1b: Find Skills Not in the Catalog

Run the catalog cross-check once:

```
python3 .claude/scripts/catalog-check.py --root .
```

It compares `.claude/skills/*/SKILL.md` and `.claude/agents/*.md` with
`studio-tests/catalog.yaml` in both directions, flags skills without a generated
`.opencode/commands/<id>.md` (regenerate with
`.opencode/scripts/generate-opencode-layer.py`), and checks
`references/agent-routing.md` against the agents on disk. If it exits 2 the
catalog is missing or empty: say so and skip the footer, never report the
project as consistent.

Use its `skill-not-in-catalog` rows as the **uncataloged skills** — still usable
but not part of the phase-gated workflow. A `catalog-skill-missing` row is a
stale catalog entry, and a `routing-agent-missing` row names an agent the
routing file points at but that does not exist: name both in the output instead
of routing to them.

Collect these for the output in Step 7 — show them as a footer block:

```
### Also installed (not in workflow)
- `/skill-name` — [description from SKILL.md frontmatter]
- `/skill-name` — [description]
```

Only show this block if at least one uncataloged skill exists. Limit to the 10
most relevant based on the project's stage (QA skills in production, team
skills in production/polish, etc.).

---

## Step 2: Determine the Current Stage

**First, take `workflow` from the config block above.** If it is `minimal`, the
project is on the minimal path, not the phase ladder: skip the rest of this step,
read the session context (**Step 3**), then go to **Step 4m**. At that tier, do
not map `project.stage` — nothing on the minimal path runs `/gate-check`, so
the stage reads Concept however far the
project has got, and walking the Concept stage would send a project that already
has stories back to the concept doc, art bible and systems map.

Otherwise, check in this order:

1. **Take `project.stage` from the config block above** — it is already resolved. Map its value to a catalog phase key:
   - "Concept" → `concept`
   - "Systems Design" → `systems-design`
   - "Technical Setup" → `technical-setup`
   - "Pre-Production" → `pre-production`
   - "Production" → `production`
   - "Polish" → `polish`
   - "Release" → `release`

2. **If neither is set**, infer phase from artifacts (most-advanced match wins):
   - code root has 10+ source files → `production`
   - `production/epics/**/story-*.md` exists → `pre-production`
   - `docs/architecture/adr-*.md` exists → `technical-setup`
   - `design/gdd/systems-index.md` exists → `systems-design`
   - `design/gdd/game-concept.md` (or `design/game-brief.md`) exists → `concept`
   - Nothing → `concept` (fresh project)

3. **`workflow`** was taken at the top of this step (per
   `.claude/docs/workflow-modes.md`). It controls whether optional docs are
   surfaced as next steps (Step 5).

---

## Step 3: Read Session Context

Read `production/session-state/active.md` if it exists — but only its STATUS
and CHECKPOINT blocks (schema: `.claude/docs/templates/session-state.md`); the
narrative below them can be long. Find the markers
(search `production/session-state/active.md` for `<!-- /?(STATUS|CHECKPOINT) -->`, with line numbers)
and read from the first to the last. A file with no markers predates the schema: read its
last `## Session Extract` block instead. Extract:
- What was most recently worked on
- Any in-progress tasks or open questions
- Current epic/feature/task from STATUS block (if present)

This tells you what the user just finished or is stuck on — use it to personalize
the output. It runs at every tier: at `minimal` it is the only read of the
checkpoint Step 4m relies on (a checkpoint saying "Next step: /story-done" means
the work is written). From here, `minimal` goes to **Step 4m**, not Step 4.

---

## Step 4: Check Step Completion for the Current Stage

For each step in the current stage (from the catalog):

### Artifact-based checks

**Resolve these deterministically — one call, not a glob per step:**

```
bash .claude/scripts/artifact-check.sh --phase [current-phase]
```

Run it exactly as written, here and below: from the project root, with the
relative path — no absolute path, no `cd`, no `2>&1`. This skill's permission
grant matches that form; any other asks the user to approve it.

It evaluates every `glob`, `pattern`, `min_count` and `any_of` in the catalog
against the working tree and reports one line per step. Map its statuses:

| status | Report as |
|---|---|
| `PRESENT` | **Complete** |
| `ABSENT` | **Incomplete** |
| `SHORT` | **Incomplete** — say how far short (`count=`/`min=` are given) |
| `PATTERN_MISS` | **Incomplete** — the file exists but lacks its marker; say so, since "missing" would send the user to recreate a file they already have |
| `NO_CHECK` | **MANUAL** if the step carries a `note=`, else **UNKNOWN** — completion is not trackable (e.g. repeatable implementation work) |

Do not re-derive any of this by searching the files yourself. `any_of` in particular is a list of
**alternatives** — one match is enough — and hand-evaluating it risks a false
"incomplete": `engine-setup` is satisfied by `engine.name`
in `project.yaml` **or** by the legacy `Engine:` line in
`.claude/docs/technical-preferences.md`, and the script reports which alternative
matched (`alt=`/`match=`).

**`NO_CHECK` never means done.** The script prints a `NO_CHECK:` total before the
rows; if most of a phase is NO_CHECK, say that plainly rather than implying the
phase is nearly complete.

### Special case: the Production stage — read `sprint-status.yaml`

When the current stage is `production`, check for `production/sprint-status.yaml`
before doing any glob-based story checks. If it exists, read it directly:

- Stories with `status: in-progress` → surface as "currently active"
- Stories with `status: ready-for-dev` → surface as "next up"
- Stories with `status: done` → count as complete
- Stories with `status: blocked` → surface as blocker with the `blocker` field

This gives precise per-story status without markdown scanning. Skip the glob
artifact check for the `implement` and `story-done` steps — the YAML is authoritative.

### Special case: `repeatable: true` (non-production)

For repeatable steps outside production (e.g. "System GDDs"), the artifact
check tells you whether *any* work has been done, not whether it's finished.
Label these differently — show what's been detected, then note it may be ongoing.

---

## Step 4m: The Minimal Path (`workflow: minimal` only)

At `minimal` the route is the catalog's `paths.minimal`, not a phase: engine →
`design/game-brief.md` → stories → `/dev-story` ↔ `/story-done`. Resolve it in
one call:

```
bash .claude/scripts/artifact-check.sh --path minimal
```

Map the statuses exactly as in Step 4. `implement` and `story-done` are
`NO_CHECK` by design — the story status lines below are their check. The next
step is the first of these that applies:

1. `engine-setup` not PRESENT → the main path first. Look for
   `prototypes/*/index.html`:
   - a match → a game is made. Not played yet → `→ Next up` is to play it
     and ask for changes in plain words ("make the jump higher"). Once
     played (its folder has a `feel-log.md` or a `REPORT.md`, or its brief
     an `After play:` line or a line under `## Keep`) → `→ Next up` is to
     grow it: `/prototype` and say grow it (its
     verdict, then one question: keep iterating, or grow it into a real web
     project), with `/setup-engine` under "Coming up after that" for an
     engine instead
   - When the person asks for a change to a made game, or says they love or
     hate it, `→ Next up` is `/prototype` with their words, whatever else this
     list finds: it makes a change with an accept-or-undo question and a
     checkpoint, takes a love-it as a Keep line, and on hate it it offers fix
     (recommended), pivot or kill. Never answer it with a change or a drop of
     your own
   - no match, and the code root holds fewer than 10 source files → no game
     yet: `→ Next up` is `/prototype` (make a game you can play),
     with `/setup-engine` under "Coming up after that" as the way to start
     on an engine instead. With design documents in `design/gdd/`, it is
     built from their concept doc, as in Step 5's **A design with nothing to play**
     (its first case)
   - no match, and 10 or more source files → `/setup-engine`, as before
2. `game-brief` not PRESENT → `/reverse-document design [code root]` when the
   code root already holds the game (10 or more source files, the test Step 2
   uses for `production`): at `minimal` it writes `design/game-brief.md` from
   what is built. Otherwise, with nothing under `prototypes/` yet, the main
   path first: `→ Next up` is `/prototype` (say the game in one line; on Web it
   is playable, and writes the brief, on an engine it is a quick
   throwaway build), with `/brainstorm` under "Coming up after that" for
   someone with no idea yet. With a prototype made, `/brainstorm` (at `minimal`
   it writes the one-page brief), which on a built game would start a new idea.
3. `create-stories` not PRESENT:
   - **a grown game** (a `production/qa/evidence/grow-*/replay.args` file) → `→ Next up` is one feature a sitting:
     say the next feature in your own words to `/prototype` (the brief's first
     `[ ]` Features line is the suggestion, when there is one); it is built,
     checked and committed in one sitting. `/cut` goes under "Coming up after
     that". Stories, epics and gates only when the person asks for them (then
     `/create-stories`, as below)
   - otherwise `/create-stories` with no argument (at `minimal` it builds the
     stories straight from the brief's Features list). When the brief has no
     `[ ]` Features item and its `## Your systems` list has no `thin stand-in`
     or `later` system, `→ Next up` is: every feature in the brief is built, so
     say what to add next, in your own words, and `/create-stories` adds it to
     the brief's Features (with your yes) and makes its stories. `/cut` goes
     under "Coming up after that"
4. Stories exist → the list below was printed by `.claude/scripts/story-status.sh`
   before you read this skill: one line per unfinished story, **already in
   the route's order** — `IN_REVIEW`, then `IN_PROGRESS`, then `TODO` (a
   `Ready` or `Not Started` story) in build order — then `BLOCKED`, `OTHER`,
   `NO_STATUS` and the `COMPLETE` count:

!`bash "${CLAUDE_SKILL_DIR}/../../scripts/story-status.sh"`

   **Next up is the story on the first `IN_REVIEW`, `IN_PROGRESS` or `TODO`
   line.** The list is already current; do not run the script again, and do
   not re-read or re-rank the story files:
   an `In Review` story is closed before an `In Progress` one continues — its
   work is written, and `/story-done` is quick.
   - `IN_REVIEW` → its work is written and waiting to be closed:
     `/story-done [path]`
   - `IN_PROGRESS` → it is **not** done — whatever the code or commits
     suggest, only `/story-done` makes a story Complete. Recommend
     `/story-done [path]` only if the user, `active.md` or the git log says
     its implementation is written; otherwise `/dev-story [path]` to carry on
   - `TODO` → `/dev-story [path]`
   - **a story that deepens a system** (a `TODO` story, or an `IN_PROGRESS` one
     with nothing written yet, whose header reads `> **Build step**: deepen —
     <system>`): look for that system's design doc, `design/gdd/<system>.md`
     (the name lowercased, a leading a, an or the dropped, spaces as hyphens:
     `shop.md` for "a shop"). None there → Next up is `/design-system <system>`
     first, and say why in one plain line: "Story NNN builds <system> out in
     full, and there is no design for it yet. `/design-system <system>` writes
     one, for this one system, so the story is built from your choices and not
     the AI's guesses." The story goes first under Coming up after that. The doc
     is there → `/dev-story [path]` as for any story, with no design line
   - a `BLOCKED` story → name it and its blocker; it is never Next up
   - **no `IN_REVIEW`, `IN_PROGRESS` or `TODO` line, but `BLOCKED`, `OTHER` or
     `NO_STATUS` lines remain** → nothing can be built next, and the build
     order is **not** done. Name each of those stories with its status as
     written, and a blocked story's blocker (read it from that story's file).
     Next up is clearing the first of them: resolve its blocker, or give an
     `OTHER` or `NO_STATUS` story a `Status:` line the route reads (`Ready`
     once it can be built)
   - **every story `Complete` (or `Done`)** → the brief's build order is done.
     Say so, and offer three ways on: play the build; the next feature: on a grown game, `/prototype` builds it, one feature a sitting; otherwise
     say what to add next, in your own words, and `/create-stories` adds it to the brief's Features
     (with your yes) and makes its stories; or, if the game has outgrown a one-page
     brief, `/project-settings` to raise `modes.rigor`.

   **A game past the light path's size.** With stories, read the brief's Features
   list (count its `[x]` and `[ ]` items, not a cut `[-]`) and its Skeleton line, if
   it has one. The game has outgrown the light path when `M` on the `COMPLETE`
   line is 9 or more, the Features list has 9 or more items, or the Skeleton line
   names four or more systems. Nine is `.claude/docs/settings-guidance.md` § 4's
   "about 9 systems"; four systems is the brief's own mark for a systemic game.
   Then add the **Studio mode** line to the `minimal` shape in Step 7, naming the
   count that passed. It is a suggestion: Next up stays the story, and nothing
   waits on it. Show it once: only while the `COMPLETE` line reads `0 of M` (no
   story built yet, when switching costs least), and never twice in one
   conversation. Once it shows, leave out Step 9's rigor line.

**At `minimal`, never present any of these as required or as a blocker:** the
game concept doc, art bible, systems map, GDDs, `/create-epics`, a sprint plan,
`/gate-check`, or sprint close-out (`/smoke-check`, `/team-qa`,
`/retrospective`). The brief replaces the design documents and its build order
replaces the sprint plan (`.claude/docs/workflow-modes.md` — `minimal` floor).
Every one of them still runs if the user asks for it; mention one only when the
user's argument asks about it. The one exception is a deepen story's design doc
above: one system's, named before that story only.

Then skip Steps 5 and 8, and present with the `minimal` shape in Step 7.

---

## Step 5: Find Position and Identify Next Steps

From the completion data, determine:

1. **Last confirmed complete step** — the furthest completed required step
2. **Current blocker** — the first incomplete *required* step (this is what the
   user must do next)
3. **Optional opportunities** — incomplete *optional* steps that can be done
   before or alongside the blocker. **Surface these per the workflow tier**: at
   `full`, list all of them; at `standard`, list an optional doc only if it is
   required for the current system/phase (do not flag genuinely-optional docs as
   gaps). At `minimal` this step does not run — Step 4m replaces it
4. **Upcoming required steps** — required steps after the current blocker
   (show as "coming up" so user can plan ahead)

If the user provided an argument (e.g. "just finished design-review"), use that
to advance past the step they named even if the artifact check is ambiguous.

**A design with nothing to play.** When `design/gdd/` holds a `.md` file and
Glob finds no `prototypes/*/index.html`, check `engine.name` in `project.yaml`:

- No engine set, or `web`: `→ Next up` is a playable first, `/prototype` built
  from their concept doc (`/prototype design/gdd/game-concept.md`; with no
  concept doc, the GDD that describes the whole game). Say in one line: "Your
  design documents stay the source of truth; the brief `/prototype` writes is
  only a summary for the build." The blocker found above goes first under
  "Coming up after that", with `/project-stage-detect` and `/adopt` after it.
- An engine other than `web`: the blocker stays `→ Next up`. Add under "Also
  available" that `/prototype --path html` is the fast option: a browser sketch
  of the core game, thrown away when the engine build starts.

### External scan (`@spy`)

Read `design/external-scan.md` first; its `proposed` rows feed Step 7's one next
step. Follow `.claude/docs/external-scan.md`. When the user asks what similar
projects do, or a decision needs evidence the scan lacks, offer a new scan under
`~ Also available` in Step 7. The user may pick it in Step 7b; only then may a
crew spawn `spy` once with a narrow brief: project kind, engine and stage from
`project.yaml`, sector, feature in scope, and decision to inform. Keep the one
next step first — a re-scan is an optional input, not a new compulsory phase.
Never spawn it for a `/team-*` action: those run in this chat.

Return contract for the crew brief: "Return only (1) the sourced research
brief, (2) 3-6 bullets of local comparison, (3) typed suggestions with a
reapplication and owner skills/agents, and (4) one question with 2-4 options
and a recommendation. Write no files." This skill asks that question through
the question widget, not the agent, after the user approves the crew. Hand the scan to the skill that owns the write for its approval step; this
skill writes no files, and applying a proposal needs its own approval. If the
research returns `NOT ASSESSED — NO DATA`, keep the step from the catalog and
say no external reference was found.

---

## Step 6: Check for In-Progress Work

If `active.md` shows an active task or epic:
- Surface it prominently at the top: "It looks like you were working on [X]"
- Suggest continuing it or confirm if it's done

---

## Step 7: Present Output

Keep it **short and direct**. This is a quick orientation, not a report.

```
## Where You Are: [Phase Label]
Studio mode (`workflow: [value]`): the design documents, agents and `team-*` pipelines. It fits a team, a long project, or someone who wants the paperwork.

**In progress:** [from active.md, if any]

### ✓ Done
- [completed step name]
- [completed step name]

### → Next up (REQUIRED)
**[Step name]** — [description]
Command: `[/command]`

### ~ Also available (OPTIONAL)
- **[Step name]** — [description] → `/command`
- **[Step name]** — [description] → `/command`

### Coming up after that
- [Next required step name] (`/command`)
- [Next required step name] (`/command`)

---
Approaching the **[next stage]** stage gate → run `/gate-check` when ready.
```

The studio-mode line under the heading labels the path and changes no step.

**At `minimal`** use this shape instead — no phase label, no gate line. `N`
counts only stories whose status line says `Complete` or `Done`, and only those
go under ✓ Done. `N` and `M` are the two numbers on the `COMPLETE` line; it
names no finished story, so ✓ Done gives their count, not their titles:

```
## Where You Are: Minimal path — [N] of [M] stories complete

**In progress:** [from active.md, if any]

### ✓ Done
- Engine: [engine] · Game brief · [N] stories

### → Next up
**[Story NNN: title]** — [what it delivers]
Command: `/story-done [story-path]` for an In Review story, or an In Progress one whose work is written; otherwise `/dev-story [story-path]`, or `/design-system <system>` first for a deepen story whose system has no design doc (Step 4m), with its one line of why

### Coming up after that
- [the next Ready stories in build order, at most 3]

### ~ Studio mode (only when Step 4m's size check passed)
[M stories / N features / N systems]: past the size one brief fits. Studio mode adds a design doc per system and architecture decisions; `/project-settings` switches it on. Optional: the stories build as they are either way.
```

A grown game with no stories: the heading reads `Minimal path — grown game, [N] of [M] Features
built` (the brief's `[x]` and `[ ]` lines), ✓ Done names the grow, and Next up is the next
feature, with `/prototype` as its command.

**Formatting rules:**
- `✓` for confirmed complete
- `→` for the current required next step (only one — the first blocker)
- `~` for optional steps available now
- Show commands inline as backtick code
- If a step has no command (e.g. "Implement Stories"), explain what to do instead of showing a slash command
- For MANUAL steps, ask the user: "I can't tell if [step] is done — has it been completed?"

Verdict: **COMPLETE** — next steps identified.

**Recording the run:** after Step 7b chooses the action and crew, append it to
`production/session-state/next-step-ledger.json` (see Step 7b, "Record the run").

---

## Step 7b: Choose the Action and Its Crew

The report above answers "what's next?". Now let the user pick the action
instead of assuming the first blocker is the one they want.

Call the question tool directly, with no reasoning or draft text immediately
before it. Build the options from Step 5 (or Step 4m at `minimal`):

1. **`→ Next up`** — short label = the step name; description = the command, why
   it is the blocker, and what part of the project it touches
2. Each `~ Also available` step — one option each, at most three
3. **Nothing right now** — description: keep the report and stop

**Check the menu before asking.** Write the option list to
`/tmp/opencode/next-step-menu.md` in this shape, then run the checker with
`--strict` and fix every ERROR before calling the widget:

```
## Where You Are: Production
Gate: close

### → Next up
- `/dev-story production/epics/core/story-002.md` (recommended)
  Crew: gameplay-programmer, qa-tester

### ~ Also available
- `/gate-check`
  Crew: producer, qa-lead

---
Approaching the **Production → Polish** stage gate → run `/gate-check` when ready.
```

Use the real stage, `Gate: close` when Step 8 would show the gate warning and
`Gate: far` otherwise (`far` at `minimal`: no gates), with the warning line
after it when close. The checker validates the header, that every option names a
real skill or agent, duplicates, exactly one `(recommended)`, each crew agent
against `references/agent-routing.md`, the gate warning, and template
placeholders. **Nothing right now** is added to the widget, not to this file:

```
python3 .claude/scripts/next-step-check.py --report /tmp/opencode/next-step-menu.md --strict
```

Keep labels short and put context in the descriptions. A free-text answer is
already available through the runtime's own affordance: if the user types a
different action, treat it as a custom action and route it with the rules
below. With no question tool, use the plain-text fallback in
`.claude/docs/automation-modes.md` (numbered options, no reasoning dump) and
wait for the answer.

**Do not spawn an agent yet.** A skipped or dismissed question is not an
answer: re-ask once through the widget, then use the plain-text fallback. Only
an actual choice proceeds.

### Team actions run in this chat

If the chosen action's command is a `/team-*` skill, there is **no crew and no
`Agent` call**. A team is an orchestrator that must stay in the conversation the
user opened — see `.claude/docs/in-chat-teams.md`. Ask once through the question
tool: "Run `/team-X` here, in this chat?" with options **Run it here** and **Just
the recommendation**. On approval, load the team skill in the current chat with
the `Skill` tool (OpenCode: `skill`) and let it ask its own phase questions and
write approvals here. Never put a team id in an `Agent` / `subagent` call: a team
forwarded into a subagent conversation loses the question widget and leaves the
user in a running session with no visible question.

### Route the choice to a crew

For every **non-team** action, read
`.claude/skills/next-step/references/agent-routing.md` and find the row in
**Routes** whose step id or command matches the chosen action. For a custom
action, match the closest step id; if none fits, say `NOT ASSESSED — NO ROUTE`
and ask the user to name the agents instead of guessing.

A crew is at most three agents. The first owns the result; the others consult.
Apply the engine override from `project.yaml` and skip an agent whose domain
clearly does not apply. `spy` and `question-widget-specialist` are read-only:
they may research or review question wording, never implement the action.

Present the crew in one short block — the action, each agent with one line of
why, and what the first agent will hand back. Then call the question tool a
second time:

- **Start this crew** — description: names the agents and notes they follow the
  ask-before-write protocol
- **Change the agents** — description: the user names different agents in free text
- **Do it myself** — description: stop after the recommendation

**Only "Start this crew" authorises `Agent` calls.** Until then this skill has
written nothing and spawned nothing. On approval, spawn the crew with a brief
that includes the chosen action, the project state from Step 7 and the crew
roles; then stop and report what was delegated. Never claim a file was written
by this skill — the agents own their work and their own approval questions. A
delegated subagent must return its questions to this conversation instead of
asking in its own output, where nobody can answer.

**Verdict after the choice:** `Verdict: **COMPLETE** — action chosen,
[team loaded here | crew approved | crew not approved | no delegation requested].`

### Record the run

After an action (and the crew, when one was approved) is chosen, append the run
to `production/session-state/next-step-ledger.json` so the next invocation knows
what was already recommended. Skip it when the user picks **Nothing right now**:

```
python3 .claude/scripts/next-step-ledger.py record --json-file <run.json>
```

The run JSON carries `date`, `stage`, `workflow`, `step`, `action`, `crew`,
`blocked` (`yes` when the recommendation clears something that stops the build,
`no` when it advances it) and `gate_warning`. Write the run file outside the
project (`/tmp/opencode/next-step-run.json`) and delete it after recording: the
ledger is the only file this skill writes and it changes no project content, so
it needs no write approval. `python3 .claude/scripts/next-step-ledger.py diff`
shows what changed since the last run, and `status` shows how many runs in a row
recommended the same action (a signal the user is stuck).

---

## Step 8: Gate Warning (if close)

Skip this step at `minimal` — the minimal path has no stage gates.

After the current stage's steps, check if the user is likely approaching a gate:
- If all required steps in the current stage are complete (or nearly complete),
  add: "You're close to the **[Current] → [Next]** gate. Run `/gate-check` when ready."
- If multiple required steps remain, skip the gate warning — it's not relevant yet.

---

## Step 9: Escalation Paths

After the recommendations, if the user seems stuck or confused, add:

```
---
Need more detail?
- `/project-stage-detect` — full gap analysis with all missing artifacts listed
- `/gate-check` — formal readiness check for your next stage
- `/start` — re-orient from scratch
- `/project-settings` — if the process feels mismatched to your project, adjust
  `modes.rigor`. Apply the change-triggers in
  `.claude/docs/settings-guidance.md § 4`: a **lower** tier when the user sounds
  overwhelmed by process (and rigor isn't already `minimal`), or a **higher** tier
  when the project has outgrown it (many systems, or in Production on
  `workflow: minimal`)
```

Only show this if the user's input suggested confusion (e.g. "I don't know", "stuck",
"lost", "not sure"). Don't show it for simple "what's next?" queries. Show the
`/project-settings` rigor line only when a `settings-guidance.md § 4` trigger actually
fires — the user sounds overwhelmed (and rigor isn't already `minimal`), or the
project has outgrown its tier — not on every confused query. At `minimal`, leave
out the `/gate-check` line: the minimal path has no stage gates (Step 4m).

---

## Collaborative Protocol

- **Never auto-run the next skill, load a team or spawn a crew unasked.** Ask
  which action to take through the widget, then ask again before delegating.
  "Run it here" loads a `/team-*` skill in this chat; "Start this crew" is the
  only permission to call `Agent`, and it is never used for teams.
- **Ask about MANUAL steps** rather than assuming complete or incomplete.
- **Match the user's tone** — if they sound stressed ("I'm totally lost"), be
  reassuring and give one action, not a list of six.
- **One primary recommendation** — the user should leave knowing exactly one thing
  to do next. Optional steps and "coming up" are secondary context.
