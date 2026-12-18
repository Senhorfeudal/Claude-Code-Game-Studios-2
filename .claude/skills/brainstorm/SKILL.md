---
name: brainstorm
description: "Decide primeiro jogo vs app/ferramenta, depois guia o usuário até um conceito escrito e os agentes/skills certos. Use para ideias de jogo, ideias de app/ferramenta, conceitos novos ou para explorar outras direções."
argument-hint: "[idea, 'open', or 'app/tool'] [--review full|lean|solo]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, WebSearch, Agent, AskUserQuestion, Bash(bash "*/.claude/skills/brainstorm/../../hooks/yaml-helper.sh" resolve_config *), Bash(python3 .claude/scripts/brainstorm-ledger.py *), Bash(python3 .claude/scripts/brief-check.py *), Bash(python3 .claude/scripts/scan-check.py *)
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

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys review_mode,automation,docs.density,workflow`

Resolved above; use as-is. No block → the defaults in `.claude/docs/config-resolution.md`
(`workflow: minimal`, `review_mode: solo`, `automation: collaborative`, `docs.density: terse`), and
say that the settings were not read.

## 0. Project state gate — always first

Before asking anything, read the project's signals. **Never ask "What are we
creating?", "Do you have an idea?" or "Do you want an idea?" when work is already
in progress.** Those questions belong to a new project only.

**Open brainstorm records (check first).** Look for
`production/session-state/brainstorm-*.json`. For each record, read its `status`.
If any record is `open` (not `brief-written`, not `abandoned`):

- If there is one, show it with
  `python3 .claude/scripts/brainstorm-ledger.py show --slug <slug>`, then ask one
  question: "I found an unfinished brainstorm (`<slug>`). What should we do?"
  Options: `Resume it` (Recommended) / `Start a new brainstorm` / `Mark it abandoned`.
- If there are several, list each slug with kind/status/date and ask which one to
  resume, or whether to start a new one.
- **Resume:** load the record's answers, phases, brief/scan paths and kind. State
  what is already known, do not re-ask answered questions, and continue from the
  next missing piece of that branch. If the record already has a brief path, read
  that brief before asking.
- **Mark it abandoned:** record it with
  `python3 .claude/scripts/brainstorm-ledger.py record --slug <slug> --status abandoned`,
  then continue below.
- **Start a new brainstorm:** continue below without changing the record.

If no open record exists, continue.

**Existing-project signals** — any one is enough:

- `production/session-state/active.md` has an in-progress task, epic or next step
  (read only its STATUS/CHECKPOINT markers, as `/next-step` does);
- `design/game-brief.md`, `design/gdd/game-concept.md` or
  `design/software-brief.md` exists;
- the code root from `project.yaml` (`engine.code_root`, default `src/`) holds
  two or more source files (`.gd`, `.cs`, `.ts`, `.tsx`, `.js`, `.cpp`, `.h`,
  `.java`, `.kt`);
- `prototypes/` has a folder with `index.html`.

If no signal matches, continue to the project-kind gate below.

If a signal matches, state briefly which one you found (path or file count) and
ask ONE question with the question tool:

> This project already has work in progress. What should this brainstorm do?
> 1. **Refine the existing design** — read the brief/concept that exists and ask which decisions to change. (Recommended)
> 2. **Document what is built** — hand the current code to `/reverse-document`; no new idea questions.
> 3. **Change direction** — keep the built work, but revisit the concept or add a new system.
> 4. **Start a separate project** — only then use the project-kind gate below for a new game or app/tool.

The question is the last thing in the reply; wait for the answer. A skipped or
dismissed question is not an answer.

- **Refine the existing design:** read the discovered document first and show a
  compact summary of its current fields (field: current value, one line each).
  Never overwrite its "In your words" section or locked pillars. Ask one question:
  "Which part do you want to change?" with grouped options that fit the document:
  `Pitch / hooks / feel` (pitch, hooks, question, look, audience/feel),
  `Loop / goal / challenge` (core loop, goal & fail state, first minute, challenge),
  `Scope / features / order` (features, out of scope, build order, kill condition),
  `Another field` (I'll name it in chat). After the answer, ask for the specific
  change, apply only the named fields, show before/after for each changed field, and
  ask for write approval before saving. Follow the workflow tier for the branch
  already recorded in `project.yaml`.
- **Document what is built:** name the exact `/reverse-document design <code root>`
  command and stop. Ask no concept, genre, idea or game-vs-app question.
- **Change direction:** ask what to preserve and what to change, then use the
  normal branch for the project kind already in `project.yaml`. Do not ask the
  project-kind question again unless the kind is genuinely unknown.
- **Start a separate project:** continue to the project-kind gate below, treat
  this as a new project and never write into the existing design documents.

Pass the discovered paths, engine/platform and stage into the external scan
below; never ask the spy to invent a new sector when an existing one is recorded.

## 1. Project-kind gate — new projects only

Before any concept question on a **new** project, ask with the question tool:

> What are we creating?
> 1. **Jogo** — a game with rules, player goals and playtesting.
> 2. **Aplicativo ou ferramenta** — software, a web/mobile app, CLI, internal tool or library.

The question is the last thing in the reply; wait for the answer. A skipped or
dismissed question is not an answer.

- **Jogo:** continue with the game flow below. Never read the software reference.
  Run the mandatory external scan below before any concept question. If
  `project.yaml` names Web or a browser/mobile target, name `web-android-specialist`
  as the runtime consultant in the brief and in the crew shown to the user; it
  owns browser/Android capability and packaging, not game rules.
- **Aplicativo ou ferramenta:** read `.claude/skills/brainstorm/references/software-concept.md`
  and follow it. It writes `design/software-brief.md`, chooses one `sw-*` agent and
  routes to generic software skills. Do **not** load `references/full-concept.md`,
  game director gates or the game brief template in this branch. Say the chosen
  agent and skills in the reply so the user can override them. For a web/mobile
  app, include `web-android-specialist` as the runtime consultant alongside the
  `sw-*` owner. Run the mandatory external scan below before the shape question.

The 38 `sw-*` agents and the routing table live in `docs/software-agents.md`.

## 2. Concept record (`brainstorm-ledger.py`) — both branches

Keep the concept outside the conversation so it survives a pause, compaction or a
later session: `production/session-state/brainstorm-<slug>.json` holds the kind, every
answer with its source, the phases done, the brief/scan paths and the status. Use the
concept slug (kebab-case working title, 2 to 4 words) for `<slug>`.

- **Right after the project-kind answer (new project),** create the record:
  `python3 .claude/scripts/brainstorm-ledger.py record --slug <slug> --kind <game|app/tool> --answer project-kind=<game|app/tool> --source user`.
  For an existing project, start it at the first concept answer with the branch already
  recorded (`design/software-brief.md` means `app/tool`, otherwise `game`).
- **After every answered question,** record it: `--answer <key>=<value>` with
  `--source user` for what the user said, `inferred` for what you inferred from the
  project, `default` for a config or template default. One call per source group; keys
  are short, stable ids (`genre`, `platform`, `shape`, `primary-role`, `engine`), so a
  later answer updates the same key instead of duplicating it.
- **When the brief or the scan is written,** record both paths in the same call:
  `--brief design/game-brief.md --scan design/external-scan.md --status brief-written`.
- `--phase <name>` marks a phase done; `show --slug <slug>` prints the record and
  `diff --slug <slug>` what the last call changed. At the end of the run, show the record
  path so the user can resume the concept later.

# Brainstorm

Turns no idea, or a rough one, into a written design the next step builds from. The state
gate and project-kind gate above decide which branch you are in. How much it writes
depends on `workflow`:

- **`minimal`, game:** the Lean Brief flow below: a one-page `design/game-brief.md`, then stop. No
  discovery questions, pillars, director gates or `game-concept.md`, and do not load
  `references/full-concept.md`.
- **`standard` or `full`, game:** read `references/full-concept.md` and follow it. It writes
  `design/gdd/game-concept.md` from `.claude/docs/templates/game-concept.md`. Its gates follow
  `.claude/docs/director-gates.md`; each director agent is given its own gate file,
  `.claude/docs/director-gates/<gate-id in lower case>.md` (`cd-pillars.md`,
  `ad-concept-visual.md`, `td-feasibility.md`, `pr-scope.md`), and you do not read those files
  yourself.
- **app/tool:** use `references/software-concept.md` instead; it writes
  `design/software-brief.md` and selects one `sw-*` agent plus generic software skills.

**Brief self-check.** After writing a brief (`design/game-brief.md` or
`design/software-brief.md`), run `python3 .claude/scripts/brief-check.py --strict` and fix
every ERROR before the closing; re-run it until it reports none. A full concept
(`design/gdd/game-concept.md`) is not a brief: `/design-review` validates it.

`--review` in the text typed after the skill name overrides `review_mode` for this run.
`docs.density` sets each section's depth: `terse` = bullets; `balanced` = with brief rationale;
`thorough` = rationale and alternatives. Questions follow `.claude/docs/automation-modes.md`
(collaborative asks, guided asks only for major decisions, autonomous logs and proceeds; the
always-ask categories always ask).

Ask with the question tool. Without one, list the options numbered and end your turn to wait. The
question is the last thing in the reply: no advice or lean after it. A skipped or dismissed
question is not an answer: ask again in plain text.

### External scan (`@spy`) — mandatory, both branches

After the state gate and, for new projects, the project-kind gate — and **before
any concept question** — run one sector scan. Follow `.claude/docs/external-scan.md`. Spawn `spy` once with a narrow
brief: project kind, engine/platform/stage from `project.yaml`, the sector (game
genre/theme or app category and shape), and the decision this scan must inform.
Skip the scan only for the state gate's "Document what is built" option: that
path hands off to `/reverse-document` and asks no concept or idea question.
The game branch never reads the software reference; the app/tool branch never
reads game director gates. Reuse `design/external-scan.md` from this session
when its sector still matches — never spawn a second spy for the same sector.

Return contract: "Return only (1) the sourced research brief, (2) 3-6 bullets of
local comparison, (3) typed suggestions with owner skills/agents and a concrete
reapplication proposal, and (4) one question with 2-4 options and a
recommendation for the user. Write no files." Use its question as the next
question to the user, widget-first, with the trade-offs in the option
descriptions. Feed the proposals into the concept questions as evidence; never
paste the whole research table before the question. If it returns
`NOT ASSESSED — NO DATA`, continue from the user's words without inventing
references and record that verdict in the scan.

Offer the scan for writing with the brief's write approval: name both paths in
that question and write `design/external-scan.md` only on explicit yes. Applying
any proposal to the brief or GDD needs that document's own approval.

**Scan self-check.** Before the concept questions, run
`python3 .claude/scripts/scan-check.py --strict`. On an ERROR (no scan), say the scan is
mandatory and run `/spy`; on a stale WARNING, offer a re-scan. Never go on to the brief
with a missing scan.

Then read the shared learning:
`python3 .claude/scripts/knowledge-base.py brief --for brainstorm --topic "<concept or sector>"`
and use it as a reference, citing the KB ids. Empty base: go on without it.

## Lean Brief flow (`workflow: minimal`, game branch)

A few exchanges, not fifteen: capture the thinking that carries the game on one page, then get to
a playable game. Write from the template `.claude/docs/templates/game-brief.md` (six required
fields, the rest one line each). If `design/game-brief.md` exists, read it and refine it instead
of starting over; its In your words section is never rewritten, only added to.

1. **Concept.** From the hint typed after the skill name (or one quick open question if there is
   none), choose one path:

   - **Detailed idea (fast path):** if the message already gives enough detail to fill most
     required fields (clear action/genre, goal or fail condition, some features, feel, or a
     strong reference), do **not** propose 3 concepts. Extract one clean concept line from the
     user's own words, draft the brief from what they gave, mark inferred fields as
     `*(inferred)*` or `*(guessed)*`, and go straight to step 2 showing what is missing or
     needs confirmation. Keep the external scan mandatory.
   - **Rough/empty idea:** propose **2 or 3 one-line concepts** (verb-first or a mashup of
     genre and theme), not full concept cards. Ask the user to pick or combine them. This is
     the one creative question every run asks.

   **No engine set, at this tier:** for a rough idea, the pick is the only question.
   (`engine.name` in `project.yaml` absent, empty or `web`.) On the pick, write nothing and
   say, with the picked concept and their hint in the brackets:
   "Type `/prototype <the picked concept, in their words>` to build it: it asks one round of
   questions, writes the one-page brief from the genre's sheet and builds a playable browser
   game." End with `Verdict: COMPLETE — concept picked; /prototype writes
   the brief.` Go on to step 2 only when they ask to write the brief here first ("write it
   down", "formalize it", or `/start`'s `Formalize it first`). For a detailed idea with no
   engine set, prefer the same handoff: summarize the extracted concept in one line and point
   to `/prototype <concept>` unless the user asked to write the brief here first.
2. **Fill the brief** in conversation, several fields per exchange. In the fast path, show the
   draft brief already filled from the user's message and ask only for missing required fields or
   fields that need confirmation; do not re-ask what the user already specified.
   - **In your words:** everything the user writes about the game, word for word: the hint, their
     descriptions, their changes. Never your concept lines; when they only picked one, it holds
     their hint and which concept they picked.
   - **Working title:** the brief's title line. Offer one from the chosen concept and let the user
     change it; `/create-stories` names the epic folder after it.
   - **Pitch:** the excited one-liner.
   - **Genre**, **Controls** (how you play) and **Look** (how it looks and sounds, in their
     words, under Look and references): one line each.
   - **Question** (what a first playable build must answer) and **Hooks** (what makes it this
     game and not its genre): propose them from the concept; the user changes them.
   - **Core loop:** the 2 to 4 steps the player repeats.
   - **Goal & fail state**: what the player tries to do, and how they lose. `/create-stories` turns
     it into acceptance criteria.
   - **Features:** the short list that makes it the game, each `[ ]` (not built yet); each becomes
     a story. **More than 7 items: push back.** Say it is too long for an MVP, propose which items
     to cut (the ones the core loop works without), and keep the brief to 7 or fewer.
   - **Out of scope:** what they are deliberately not building (the cut items go here).
   - **Avoid:** every removal in their words ("no combat", "no waiting"), and anything they reject.
   - **Build order:** the riskiest or least proven part first.
   - **Intent:** only from their words or a game they name ("no game over", "a toy, no goal");
     usually empty.
   - **Kill condition** (when to drop it), **Who it's for / what they feel**, **Games you love /
     don't** (any number, a word on why each): one line each; offer, don't force.

   Mark each field the user did not give *(guessed)*, or *(provisional)* when they said "you
   pick". **Keep** stays empty: it fills after they play.
3. **Show the filled brief in full.** Then ask, as its own question: "Brief is ready. May I write it
   to `design/game-brief.md`? The external scan goes to `design/external-scan.md` in the same
   approval." `Yes — write both` / `Revise a field first`. Write only on an explicit
   yes to this question; agreeing to a cut or saying "go on" is not a yes to the write. On a
   revision, change the named field, show it before and after, and ask again. Then write
   `design/game-brief.md` and the approved `design/external-scan.md`, creating folders as
   needed. Never write `design/gdd/game-concept.md` at this tier. Record the write:
   `python3 .claude/scripts/brainstorm-ledger.py record --slug <slug> --brief design/game-brief.md --scan design/external-scan.md --status brief-written`.
   Then run
   `python3 .claude/scripts/brief-check.py --brief design/game-brief.md --kind game --strict`
   and fix every ERROR (re-run it) before the closing.
4. **Next steps.** Read `engine.name` in `project.yaml`:
   - **Absent, empty or `web`:** one step, `/prototype`: it builds the brief as a playable
     browser game, after a card of what it will build. Say "Type `/prototype` to build
     it." and do not start it yourself: a typed `/brainstorm` runs its turn on this skill's model,
     and the build must run on the session's.
   - **An engine set:**
     1. `/create-stories`: turn the Features list into stories. At `minimal` there is no separate
        `/create-epics` or `/sprint-plan`; the build order is the plan.
     2. `/dev-story`: the first line of game code.

     Then one line: "`/prototype --path html` makes a browser sketch first; not recommended, since
     the game is rebuilt in [engine]."

   **AI TEAM option.** After the written brief exists, ask with the question tool:
   "Use `/ai-team` on this brief?" with `Yes — game team pass` / `No — continue
   with the steps above`. If yes, name `/ai-team game --brief
   @design/game-brief.md` and stop — do not start it yourself. The president
   will run two team skills at a time in this chat and ask you between batches.

   Then one summary line: the pitch, the number of Features, and `design/game-brief.md`. Say the
   concept record path (`production/session-state/brainstorm-<slug>.json`) so the concept can be
   resumed later with `show --slug <slug>`. End with the line
   `Verdict: COMPLETE — game brief written; next stop is code.`

If the user stops before the write, say the brief was not written, so it lives only in this
conversation.
