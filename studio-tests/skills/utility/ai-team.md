# Skill Test Spec: /ai-team

## Skill Summary

`/ai-team` runs at `minimal`, `standard` and `full`. It creates real OpenCode
sessions only for the sectors the project needs, loads each team skill with its
lead agent, and tells the skill to delegate specialist passes to subagents.
Results are written to `production/ai-team/results/` and consolidated by the
`president` agent inline in the main chat. The president asks the user at every
rigor and relays answers to the orchestrated team skills.

---

## Static Assertions (Structural)

- [ ] Frontmatter has `name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`
- [ ] Configuration gate uses resolved defaults and never blocks on rigor; an empty workspace with no `project.yaml` is accepted
- [ ] Names `OPENCODE_SESSION_ID` as the main chat and `production/ai-team/state.json` as its record
- [ ] Reads `.opencode/config/ai-team-sectors.json` as the sector source of truth, including keyword rules and the device cap
- [ ] Defaults to `auto` selection capped at three sectors and records skipped sectors with reasons
- [ ] Asks Recommended N / Choose sectors / Run all before creating sessions
- [ ] Uses `python3 .opencode/scripts/ai-team.py plan|run|report|status` with `--max-sectors` and `--pause-seconds`
- [ ] Asks for write approval before creating sessions and before writing `consolidated.md`
- [ ] Loads `.claude/agents/president.md` inline in the main chat; never spawns it as a subagent
- [ ] Requires the president sections Run, Sector results, Decisions needed, Conflicts, NOT ASSESSED, Next steps, Verdict
- [ ] Ends with COMPLETE / CONCERNS / NOT ASSESSED and starts no downstream skill without approval

---

## Test Cases

### Case 1: Game team at full rigor
**Fixture:** `modes.rigor: full`, `design/game-brief.md` exists, user types `/ai-team game`.
**Expected:** Planner lists the necessary game sectors, capped at three; after
approval, those sessions are created; each loads its `/team-*` skill and
delegates specialist passes; results are written per sector; president reports
COMPLETE only when all planned results exist.
**Assertions:**
- [ ] At most three sector sessions are recorded in `state.json`
- [ ] Each sector names its team skill and lead agent
- [ ] No result file is treated as complete unless it exists
- [ ] Verdict is COMPLETE only with all planned results

### Case 2: Software team with a sector subset
**Fixture:** `modes.rigor: full`, user types `/ai-team software --sectors architecture,quality`.
**Expected:** Only those two sectors run, with `/create-architecture` and
`/qa-plan`; other sectors are absent from `plan.json`.
**Assertions:**
- [ ] Exactly two sectors are planned
- [ ] Unknown sector ids cause a clear error, not a silent skip

### Case 3: Minimal rigor or empty workspace
**Fixture:** `modes.rigor: minimal` (default), or no `project.yaml` at all and an
empty helper result.
**Expected:** Skill says once that defaults apply (`minimal`, `collaborative`)
and uses the packaged sector map; it continues to the kind question. It never
asks the user to set `modes.rigor=full` and never changes config itself.
**Assertions:**
- [ ] No "requires modes.rigor=full" message appears
- [ ] Defaults are named and the flow continues to the first question
- [ ] An empty workspace still reaches the planner with the packaged sector map

### Case 4: One sector fails
**Fixture:** full rigor, three sectors; the QA API call returns an error.
**Expected:** QA is recorded as `FAIL` with the error; other sectors continue;
president lists QA under NOT ASSESSED and never returns COMPLETE.
**Assertions:**
- [ ] Other sectors still complete
- [ ] QA result path is marked NOT ASSESSED
- [ ] Verdict is CONCERNS or NOT ASSESSED

### Case 5: President has open decisions
**Fixture:** two complete sector results with three unanswered questions.
**Expected:** Questions appear in Decisions needed with 2-4 options and a
recommendation; the main chat asks them with the question tool; no write occurs
before approval.
**Assertions:**
- [ ] Every pending question is carried forward
- [ ] Each option block includes `(Recommended)`
- [ ] `consolidated.md` is not written before explicit yes

### Case 6: Auto selection protects the device
**Fixture:** `modes.rigor: full`; brief says "a calm fishing game with no
combat"; no `--sectors` flag.
**Expected:** Planner selects `qa`, `ui` and one brief-matched sector if any,
never more than three; combat is skipped because the brief excludes it even
though its keyword list contains combat terms; skipped sectors carry reasons.
The question offers Recommended N / Choose sectors / Run all.
**Assertions:**
- [ ] `plan.json` has at most three sectors
- [ ] `selection.skipped` names the skipped sectors with reasons
- [ ] No session is created before the sector question and write approval
- [ ] "Run all" requires `--max-sectors 9` and is named as heavier
