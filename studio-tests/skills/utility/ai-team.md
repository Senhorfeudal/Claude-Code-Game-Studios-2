# Skill Test Spec: /ai-team

## Skill Summary

`/ai-team` runs at `minimal`, `standard` and `full` entirely in the main chat. It
creates no sector sessions and never spawns a `/team-*` skill as a subagent. The
`president` loads at most **two** team skills per batch, inline; each team skill
is itself an orchestrator and delegates its specialist passes to subagents.
Results are written to `production/ai-team/results/` and consolidated by the
president in the main chat.

---

## Static Assertions (Structural)

- [ ] Frontmatter has `name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`
- [ ] Configuration gate uses resolved defaults and never blocks on rigor; an empty workspace with no `project.yaml` is accepted
- [ ] Defines `$PROJECT_ROOT` and passes `--root "$PROJECT_ROOT"` on **every** `$RUNNER` call, so the installed runner cannot write outside the project
- [ ] Names `OPENCODE_SESSION_ID` as the main chat and `production/ai-team/state.json` as its record
- [ ] Runs `python3 $RUNNER detect` first; on an existing project it offers suggestions/refine/document/separate and never treats the project as blank
- [ ] Runs `python3 $RUNNER phase` and uses `.opencode/config/ai-team-work-map.json` to choose phase-appropriate owners; a `PHASE-WARN` is confirmed with the user, not silently ignored
- [ ] Chooses a Team skill for multi-role pipelines and a direct subagent for bounded single-domain work; never passes a `/team-*` id to `subagent`
- [ ] Asks for a one-sentence description in the user's exact words, then orientation (horizontal / vertical / both), game/app type, genre/domain, style, platform and engine/stack, before planning; runs `python3 $RUNNER profile --kind ... --idea ... --orientation ...`
- [ ] Reads `.opencode/config/ai-team-sectors.json` (or the packaged copy) as the source of truth, including keyword rules, cap and batch size
- [ ] Defaults to `auto` selection capped at three sectors, split into batches of two, and records skipped sectors with reasons
- [ ] Asks Recommended N / Choose sectors / Run all before writing any AI TEAM file
- [ ] Uses `python3 $RUNNER plan|status|batch|mark|report`; `batch` handles two sectors at a time
- [ ] When no team keyword matches, the planner adds a `sa-*` sector owned by a fallback subagent; the president calls that subagent directly and never invents a `/team-*` skill
- [ ] Explicitly forbids sector sessions and `subagent` calls with a `/team-*` id
- [ ] Asks for write approval before creating files and before writing `consolidated.md`
- [ ] Loads `.claude/agents/president.md` inline in the main chat; never spawns it as a subagent
- [ ] President questions happen at every rigor and answers are relayed to the next batch
- [ ] Enforces the prototype gate: `python3 $RUNNER prototype` before any batch; veredict `PROCEED` required, `PIVOT` archives the old prototype and rebuilds, `KILL` stops with `NOT ASSESSED`
- [ ] Ends with COMPLETE / CONCERNS / NOT ASSESSED and starts no downstream skill without approval

---

## Test Cases

### Case 1: Game team at minimal rigor
**Fixture:** `modes.rigor: minimal` (default), `design/game-brief.md` exists, user types `/ai-team game`.
**Expected:** Planner selects necessary game sectors, caps at three and splits
into batches of at most two. After approval, the president loads each team skill
inline, two per batch, and each skill delegates specialist passes to subagents.
**Assertions:**
- [ ] At most three sectors are planned
- [ ] No batch has more than two sectors
- [ ] No sector session is created and no `/team-*` id is passed to `subagent`
- [ ] Verdict is COMPLETE only with all planned results

### Case 2: Software team with a sector subset
**Fixture:** `modes.rigor: standard`, user types `/ai-team software --sectors architecture,quality`.
**Expected:** Only those two sectors are planned, in one batch, with
`/create-architecture` and `/qa-plan`.
**Assertions:**
- [ ] Exactly two sectors are planned in one batch
- [ ] Unknown sector ids cause a clear error, not a silent skip

### Case 3: Minimal rigor or empty workspace
**Fixture:** `modes.rigor: minimal`, or no `project.yaml` at all and an empty helper result.
**Expected:** Skill says once that defaults apply and uses the packaged sector
map; it continues to the kind question. It never asks the user to set
`modes.rigor=full` and never changes config itself.
**Assertions:**
- [ ] No "requires modes.rigor=full" message appears
- [ ] Defaults are named and the flow continues to the first question
- [ ] An empty workspace still reaches the planner with the packaged sector map

### Case 4: One team skill fails
**Fixture:** three sectors, two batches; the second batch's QA skill returns an error.
**Expected:** QA is marked `FAIL` with the error; other sectors continue;
president lists QA under NOT ASSESSED and never returns COMPLETE.
**Assertions:**
- [ ] Other sectors still complete
- [ ] QA result path is marked NOT ASSESSED
- [ ] Verdict is CONCERNS or NOT ASSESSED

### Case 5: President has open decisions between batches
**Fixture:** first batch complete with three unanswered questions; second batch pending.
**Expected:** Questions appear in Decisions needed with 2-4 options and a
recommendation; the main chat asks them with the question tool at `minimal`
rigor; answers are relayed to the second batch by naming sector and decision.
**Assertions:**
- [ ] Every pending question is carried forward
- [ ] Each option block includes `(Recommended)`
- [ ] Answer is routed to the next batch without creating a new sector
- [ ] `consolidated.md` is not written before explicit yes

### Case 6: Auto selection protects the device
**Fixture:** brief says "a calm fishing game with no combat"; no `--sectors` flag.
**Expected:** Planner selects `qa`, `ui` and at most one brief-matched sector;
combat is skipped because the brief excludes it. Batches contain at most two
team skills each.
**Assertions:**
- [ ] `plan.json` has at most three sectors and batches of at most two
- [ ] `selection.skipped` names the skipped sectors with reasons
- [ ] No file is written before the sector question and write approval
- [ ] "Run all" is named as heavier but not required

### Case 7: Project profile is captured before orchestration
**Fixture:** user types `/ai-team game`; no brief yet.
**Expected:** Before the planner, a first question asks for the project
description in the user's exact words, then six questions ask orientation,
game type, genre, style, platform and engine. Answers are written with `$RUNNER profile`, `plan`
appends them to `brief.md` and stores them in `plan.json`, and every batch
instruction shows the profile.
**Assertions:**
- [ ] No sector is planned before the description and profile are recorded
- [ ] `Description:` in `brief.md` matches the user's words, not a summary
- [ ] `profile.md` and `profile.json` exist
- [ ] `plan.json` contains the six answers (including orientation) and `brief.md` has the profile section
- [ ] Batch output repeats the profile for the team skills

### Case 8: Existing project gets improvement suggestions
**Fixture:** `design/game-brief.md`, `src/main.ts`, `src/ui.ts` and an active
checkpoint exist; user types `/ai-team` with no kind.
**Expected:** `detect` reports the signals before any kind/profile question. The
skill asks what to do; on `Suggest improvements`, it reads only needed sections,
proposes 3–5 improvements with evidence path and owner team skill, lets the user
pick or type a different suggestion, writes `improvements.md` after approval and
uses it as idea/brief. No existing document is overwritten.
**Assertions:**
- [ ] No new-project description question appears before the state question
- [ ] Each proposed improvement names an evidence path and an owner skill
- [ ] User can pick one or more or type a free-text suggestion
- [ ] `improvements.md` is written only after approval and feeds `plan`
- [ ] `Document what is built` hands off to `/reverse-document` and stops

### Case 9: No team skill matches — direct subagent fallback
**Fixture:** brief says "strong localization and RTL support"; no `/team-*`
keyword matches, but `fallback_agents.localization` does.
**Expected:** Planner adds `sa-localization` with `team_skill: null` and
`lead_agent: localization-lead`. The batch instruction says no team skill matched
and tells the president to call that subagent directly. Output marks the owner as
`subagent:localization-lead`.
**Assertions:**
- [ ] `plan.json` contains the fallback sector with a reason
- [ ] No `/team-*` id is passed to `subagent`
- [ ] The subagent's agent file is read before delegation
- [ ] Result is recorded under the fallback sector

### Case 10: Phase-aware queue
**Fixture:** `design/game-brief.md` and no ADRs, stories or code; user types
`/ai-team game`.
**Expected:** `phase` detects `concept`, lists narrative/UI team skills plus
game-designer/writer/UX subagents, and avoids release/live-ops/polish. The user
confirms or changes the phase; `plan` records `phase`, `phaseGoal` and
`phaseWarnings`. If a keyword selects a team skill from another phase, the
president asks before orchestrating it.
**Assertions:**
- [ ] No release or polish team is opened during `concept`
- [ ] `plan.json` has a phase and a warnings list
- [ ] A `PHASE-WARN` becomes a user question, not a silent run
- [ ] Batch instructions name the owner objective from the work map

### Case 11: Prototype gate before team orchestration
**Fixture:** `modes.rigor: minimal`, `design/game-brief.md` exists, user types
`/ai-team game`. No `production/ai-team/prototypes/v1/` or
`prototype-state.json` yet.
**Expected:** Skill runs `python3 $RUNNER prototype --kind game --idea "..."`
before `plan`. It records `production/ai-team/prototypes/v1/` and
`prototype-state.json` with verdict `PENDING`. The skill asks the user to play
the prototype and answer PROCEED / PIVOT / KILL.
- On **PROCEED**: record veredict and continue to `plan`; no team batch runs
  before approval.
- On **PIVOT:** archive `prototypes/v1/` as `v1` (never delete), run prototype
  again with the revised idea, then re-ask the verdict.
- On **KILL:** stop with `NOT ASSESSED`; no team batch is opened.
**Assertions:**
- [ ] No team batch runs before prototype verdict `PROCEED`
- [ ] `prototype-state.json` exists with the veredict
- [ ] `PIVOT` archives the old prototype under `prototypes/vN/` and never deletes it
- [ ] `KILL` stops with `NOT ASSESSED`
- [ ] Old prototype versions are preserved, not deleted
