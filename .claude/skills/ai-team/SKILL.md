---
name: ai-team
description: "AI TEAM: orquestra skills de equipe inline no chat principal, duas por vez, em qualquer rigor; cada skill de equipe delega seus subagentes especialistas e o president consolida o resultado. Use para uma equipe de IA ou uma rodada do estúdio liderada pelo president."
argument-hint: "[game|software] [--sectors combat,narrative] [--brief 'text' or @path]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Edit, Bash, AskUserQuestion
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

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys modes.rigor,modes.automation,engine.name,project.goal`

Resolved above; use as-is. No block → defaults in `.claude/docs/config-resolution.md`
(`modes.rigor: minimal`, `automation: collaborative`), and say the settings were
not read.

## 0. Runtime gate — always first

AI TEAM works at **every** `modes.rigor` value: `minimal`, `standard` and `full`.
Never block for rigor. Use the resolved config as-is; if the helper returned no
block, say once that defaults apply (`modes.rigor: minimal`,
`automation: collaborative`) and continue. Do not change the config yourself.

Set `PROJECT_ROOT` to the current project workspace: in Claude Code use
`$CLAUDE_PROJECT_DIR`; in OpenCode use the directory holding `project.yaml`.
Set `RUNNER` to `.opencode/scripts/ai-team.py` when that file exists in the
project, otherwise to `/etc/opencode/scripts/ai-team.py`. **Every** runner call
below uses `python3 "$RUNNER" --root "$PROJECT_ROOT" …`. This is mandatory: the
installed copy lives under `/etc/opencode`, and without `--root` it would write
prototypes and results beside the script instead of inside the project.

An empty workspace is valid: no `project.yaml`, no local
`.opencode/config/ai-team-sectors.json` and no design brief. In that case use the
packaged sector map and default settings, say what is missing, and continue with
the questions below. Never tell the user to set `modes.rigor=full` first.

The main chat is the first session opened in this project. Its id comes from
`OPENCODE_SESSION_ID` and is recorded in `production/ai-team/state.json`.
Everything in an AI TEAM run happens here: no sector sessions are created and no
team skill is ever spawned as a subagent.

## 0b. Existing-project gate

Before the kind question, run `python3 "$RUNNER" --root "$PROJECT_ROOT" detect`. It reports design docs,
an active checkpoint, source files and prototypes. If it reports
`NO_EXISTING_PROJECT`, continue to section 1.

If it reports `EXISTING_PROJECT`, name the signals you found and ask with the
question tool:

> This project already has work in progress. What should AI TEAM do?
> 1. **Suggest improvements** — I read the project artifacts and propose 3–5 improvements, each with an owner team skill. (Recommended)
> 2. **Refine a known area** — name the area or system to work on.
> 3. **Document what is built** — hand off to `/reverse-document`; no new idea questions.
> 4. **Start a separate project** — continue to section 1 as a fresh project.

- **Suggest improvements:** read only the sections you need from the reported
  design docs, code root and `active.md`. Propose **3–5** concrete improvements;
  each names the evidence path and the owner `/team-*` (or software) skill. Ask
  the user to pick one or more, or to type a different suggestion in their own
  words. After approval, write the picked text to
  `production/ai-team/improvements.md` and use it as `idea` and as the brief for
  `plan`. Pre-fill profile answers from `project.yaml`; still ask the user to
  confirm and ask the orientation question.
- **Refine a known area:** record the named area as `idea`; skip inventing a new
  concept and continue to the profile.
- **Document what is built:** name the exact `/reverse-document design <code root>`
  command and stop. Ask no profile, sector or idea question.
- **Start a separate project:** continue to section 1 and never write into the
  existing design documents.

Never treat an existing project as a blank one.

## 1. Choose the project kind

If the user typed `game` or `software` after the skill name, use it. Otherwise
ask with the question tool:

> Which AI TEAM should run?
> 1. **Game** — sector chats led by the nine `/team-*` skills.
> 2. **Software** — sector chats led by architecture, stories, implementation, quality and release skills.

The question is the last thing in the reply; wait for the answer. A skipped or
dismissed question is not an answer. If an existing `design/game-brief.md` or
`design/software-brief.md` makes the choice clear, name that evidence and still
offer the question so the user can override it.

## 2. Project profile — before planning

Before reading the brief or planning sectors, capture the project profile. When
the client supports several questions in one widget call, ask them together;
otherwise ask them one at a time. Each question follows the question-delivery
protocol: no reasoning before the call, options in the tool input, a free-text
answer allowed, then wait for the answer.

Ask **first** for the project description:

> What do you want to develop? Describe it in one sentence.

Offer `Use an existing design brief` when one exists, `I'll describe it in my
own words` (free text), and `I only have a rough idea`. Store the user's exact
words as `idea` — never replace them with a summary or a genre label.

For a **game**, then ask:

1. **Project orientation?** (`Orientation`) — **Horizontal**: many systems or
   features, each shallow; **Vertical**: one system or feature taken deep;
   **Both**: a balanced middle.
2. **What kind of game?** (`Game type`) — Small / jam game · Mid-size game ·
   Ambitious / live game · Prototype only.
3. **Which genre?** (`Genre`) — Action / combat · Puzzle / strategy · Narrative /
   exploration · Simulation / sandbox.
4. **Which visual style?** (`Style`) — Pixel / retro · Stylized 3D · Minimal /
   abstract · Realistic.
5. **Primary platform?** (`Platform`) — Browser · Mobile · Desktop · Console.
6. **Which engine?** (`Engine`) — Web / none yet · Godot 4 · Unity · Unreal.

For **software**, use the same six slots: orientation, app/tool type, UI style,
domain, platform and stack. If a written brief or `project.yaml` already answers
a slot, put that answer first with `(Recommended)`; still ask so the user can
override.

Record the exact answers before planning:

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" profile --kind <game|software> \\
  --idea "<description in the user's exact words>" \\
  --orientation <horizontal|vertical|both> \\
  --type "<answer 2>" --style "<answer 4>" --genre "<answer 3>" \\
  --platform "<answer 5>" --engine "<answer 6>"
```

The runner writes `production/ai-team/profile.md` and `profile.json`; `plan`
appends the profile to the brief and passes it into every team-skill batch.

## 2b. Prototype gate — before any team orchestration

Before opening any team or subagent batch, build and test a **prototype first**.
This prevents spending several team batches on an idea that the user has not
played. Run:

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" prototype --kind <game|software> --idea "..."
```

This creates `production/ai-team/prototypes/vN/` and records the state as
`PENDING`. Now run `/prototype` in the main chat to build the playable
prototype from the brief/profile. Open it in a real browser (or device) and play
it. Without a real play session, do **not** claim a verdict.

After the user has played it, ask with the question tool:

> The prototype is ready to play. What is the verdict?
> 1. **PROCEED** — it works and is worth building on. (Recommended)
> 2. **PIVOT** — change direction; keep what works and fix what does not.
> 3. **KILL** — abandon this idea; do not start any team batch.

- **PROCEED:** record `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype-verdict PROCEED` and continue to
  section 3 (phase and work queue). The president will start team batches from
  the approved prototype.
- **PIVOT:** archive the current prototype under `prototypes/vN/` (it is never
  deleted), record `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype-verdict PIVOT`, run
  `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype --kind ... --idea "<new idea>"` with a revised idea,
  build the new prototype and ask the verdict again. Repeat until PROCEED or
  KILL.
- **KILL:** record `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype-verdict KILL`. Stop the AI TEAM
  run here with `NOT ASSESSED`; no team batch is opened.

Never mark PROCEED without a real play session. Without a browser on this
device, the smoke check reports `NOT ASSESSED`; do not pretend it passed.

## 2c. Decision log — record every user decision

Every answer the user gives during the run is a decision. Record it in
`production/ai-team/decisions.json` as soon as it is made: batch or sector
choices, the prototype verdict, profile answers the user changed from the
proposed value, and any answer that changes what a batch does.

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" decision \
  --add "<the question asked>" --choice "<the user's answer>" \
  [--feeds <team-skill or sector>] [--supersede D-NNN]
```

The runner assigns `D-NNN` ids: a repeated question+choice merges into the same
entry instead of duplicating it, and a new choice for the same question marks
the previous entry `superseded`. List the log with:

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" decisions [--open] [--json]
```

At the start of every batch read `decisions --open` and pass those decisions
into the batch context. If a new answer contradicts an earlier open decision,
do not apply it silently: show the earlier decision (`D-NNN: question =>
choice`) and the new answer to the user, ask which one wins, and only then
record the answer (with `--supersede D-NNN` when the new one wins). A skipped
or dismissed question is not a decision and is never recorded.

## 3. Phase and work queue — before sector selection

Run `python3 "$RUNNER" --root "$PROJECT_ROOT" phase`. It reads project artifacts and reports the detected
phase, its goal, the team skills that fit, the direct subagents that fit and the
skills to avoid. The source of truth is
`.opencode/config/ai-team-work-map.json`.

State the phase in one line and ask with the question tool: `Keep this phase` /
`Choose another phase` / `Describe the current goal`. If the user overrides, pass
`--phase <id>` to `plan`. Never select a team skill just because its keyword
appeared when its `phases` do not include the current phase — `plan` prints a
`PHASE-WARN` for that case and the president must confirm with the user before
orchestrating it.

Choose the owner with these rules:

- **Team skill** when the work spans two or more specialist roles and needs a
  pipeline with decisions or gates (design → implementation → review).
- **Direct subagent** when one specialist can return a scoped decision, audit or
  document without a multi-role pipeline. The fallback `sa-*` sectors cover
  these cases.
- Never pass a `/team-*` id to `subagent`; a team skill is an orchestrator.
- Never replace a cross-discipline pipeline with a single subagent to save time.

## 4. Brief, sectors and batches

Read `.opencode/config/ai-team-sectors.json` when it exists; if it does not, use
the packaged copy in the installed studio. It is the source of truth for sector
ids, lead skills, lead agents, keyword rules, the device cap and the batch size.
Use existing `design/game-brief.md` / `design/software-brief.md` as the brief when
present; otherwise use the user's `--brief` text or ask for a one-line brief. In
an empty workspace, ask instead of assuming goals. Never invent goals the brief
does not contain.

Resolve the runner first: use `.opencode/scripts/ai-team.py` in the current
project when it exists; otherwise use the installed copy
`/etc/opencode/scripts/ai-team.py` (or the packaged studio copy). Call it
`$RUNNER` below, and always pass `--root "$PROJECT_ROOT"` as defined in section
0. An empty workspace falls back to the packaged sector map.

Run the planner (no API calls, no sessions). The default is `auto`: it selects
the always-required sector, the default core sector and sectors whose keywords
appear in the brief, caps the list at **three** sectors and splits them into
batches of **two** team skills. Skipped sectors are recorded with a reason.

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" plan --kind <game|software> \
  [--sectors auto|<ids>|all] [--max-sectors N] [--batch-size 2] \
  [--phase <id>] --brief <text or @path>
```

Show the printed batches, sector → skill → lead agent table, the selection reason
for each and the skipped-sector list. Then ask with the question tool:

> Which sector chats should run?
> 1. **Recommended N** — the sectors above (least load on this device).
> 2. **Choose sectors** — name the ids to include, still capped at N.
> 3. **Run all** — every sector; needs `--max-sectors 9` and many more batches.

The question is the last thing in the reply; wait for the answer. If the user
picks a different set, re-run `plan` with `--sectors <ids>` before the write
approval. Then ask:

> "May I prepare the AI TEAM files and run the batches here? This writes
> `production/ai-team/plan.json`, `state.json`, `brief.md` and one result file
> per selected sector."

Wait for explicit yes. Everything from here happens **in this main chat**.

## 5. Orchestrate two team skills at a time

Do **not** create sector sessions and do **not** pass a `/team-*` id to
`subagent`. The team skills are orchestrators themselves: they run inline here
and delegate their specialist passes to subagents.

Before each batch, run
`python3 "$RUNNER" --root "$PROJECT_ROOT" decisions --open` and include the
listed decisions in the batch context; record every user answer with the
`decision` command (section 2c).

For each batch shown by `python3 "$RUNNER" --root "$PROJECT_ROOT" status`:

1. Run `python3 "$RUNNER" --root "$PROJECT_ROOT" batch [--number N]`. It prints the exact instructions
   for the two team skills in that batch and marks the batch `IN_PROGRESS`.
2. Load each named team skill **inline in this chat** with the `skill` tool (or
   read its `SKILL.md`). Inside it, delegate each named specialist pass to the
   matching subagent with `subagent`, collect the returns and use them as
   evidence. A team skill returns decisions, conflicts and open questions to the
   president; it does not call the question tool itself. If a sector has
   **no team skill** — because no team keyword matched the need — the president
   orchestrates the named subagent directly with `subagent`, reading its agent
   file first. That is the only case where the president calls `subagent`; never
   wrap a `/team-*` id in a subagent call.
3. After each skill's report, show it compactly and ask approval before writing
   `production/ai-team/results/<sector>.md`.
4. Run `python3 "$RUNNER" --root "$PROJECT_ROOT" mark --sector <id> --status COMPLETE --result <path>`.
   A failed skill is marked `FAIL`; the others still continue.
5. Between batches, run `python3 "$RUNNER" --root "$PROJECT_ROOT" report`, let the president ask any user
   question, relay the answer to the **next batch** by naming its sector and the
   exact decision, then continue with the following batch.

Never claim a sector completed unless its result file exists. If a tool is
unavailable, report `NOT ASSESSED` with the exact command; never fake results.

## 6. President consolidation

After the last batch, run:

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" report
```

Build the digest first and consolidate from it:

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" digest
```

The digest table lists every result as Sector | Verdict | Open questions | Next
action, and flags a missing verdict (shown as `NOT ASSESSED`), an empty or
placeholder-only result, a duplicate sector and a result older than the
plan/profile. Use it as the index into the result files. Every `NOT ASSESSED`
sector it names is carried into the final report with its reason; never
summarize it away as if it had passed. When the digest is right, ask "May I
write this to `production/ai-team/digest.md`?" and only after a yes run:

```bash
python3 "$RUNNER" --root "$PROJECT_ROOT" digest --write
```

Then read `.claude/agents/president.md` in full and perform its pass **inline in
this main chat**. The president reads `plan.json`, `state.json` and every result
file, and returns the consolidated report with Run, Sector results, Decisions
needed, Conflicts, NOT ASSESSED, Next steps and Verdict. Present that report
here. Do not spawn the president as a subagent — it belongs in the chat with the
question widget.

Carry the president's pending questions to the user through the question tool,
with 2-4 options, one-sentence descriptions and `(Recommended)` on the pick.
This happens at **every** rigor mode, independent of `modes.automation`: the
president is the only role that asks the user during an AI TEAM run. After an
answer, relay it to the team skills already orchestrated or to the next batch —
name the sector and the exact decision — without creating any new sector or
subagent for the team skill itself.

Write `production/ai-team/consolidated.md` only after "May I write this to
`production/ai-team/consolidated.md`?" is answered yes.

## 7. Verdict

Before printing the final verdict, run the checker on the real run files:

```bash
python3 .claude/scripts/ai-team-check.py --root "$PROJECT_ROOT" --strict
```

An `ERROR` row means the run is **not** `COMPLETE`: name the error (its
`file:line` and message) in the verdict and keep the verdict at `CONCERNS` or
`NOT ASSESSED` until it is fixed. Warnings never block the verdict, but name
them too when they touch a sector's result. The checker validates the profile,
the prototype gate, the sector owners, the result files and the decision log;
it never edits anything.

End with `Verdict: COMPLETE` only when every planned sector has a result and no
decision is open. Use `CONCERNS` when results exist but need user decisions, and
`NOT ASSESSED` when a tool, a team skill or a result file is missing. Never start a
downstream skill from here without a separate approval.

Questions follow `.claude/docs/automation-modes.md`: collaborative asks always,
guided asks only for major decisions, autonomous logs and proceeds; the
always-ask categories always prompt. Without a widget, list the options numbered
and end the turn to wait. Plain text is a fallback, not a parallel announcement.
