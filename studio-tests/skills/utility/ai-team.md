# Skill Test Spec: /ai-team

## Skill Summary

`/ai-team` runs only at `modes.rigor=full`. It creates one real OpenCode session
per sector, loads that sector's team skill with its lead agent, and tells the
team skill to delegate specialist passes to subagents. Results are written to
`production/ai-team/results/` and consolidated by the `president` agent inline
in the main chat.

---

## Static Assertions (Structural)

- [ ] Frontmatter has `name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`
- [ ] Full-rigor gate appears before any question and refuses to run at `minimal`, `standard` or unknown rigor
- [ ] Names `OPENCODE_SESSION_ID` as the main chat and `production/ai-team/state.json` as its record
- [ ] Reads `.opencode/config/ai-team-sectors.json` as the sector source of truth
- [ ] Uses `python3 .opencode/scripts/ai-team.py plan|run|report|status`
- [ ] Asks for write approval before creating sessions and before writing `consolidated.md`
- [ ] Loads `.claude/agents/president.md` inline in the main chat; never spawns it as a subagent
- [ ] Requires the president sections Run, Sector results, Decisions needed, Conflicts, NOT ASSESSED, Next steps, Verdict
- [ ] Ends with COMPLETE / CONCERNS / NOT ASSESSED and starts no downstream skill without approval

---

## Test Cases

### Case 1: Game team at full rigor
**Fixture:** `modes.rigor: full`, `design/game-brief.md` exists, user types `/ai-team game`.
**Expected:** Planner lists the nine game sectors; after approval, nine real
sessions are created; each session loads its `/team-*` skill and delegates
specialist passes; results are written per sector; president reports COMPLETE
only when all nine exist.
**Assertions:**
- [ ] Nine sector sessions are recorded in `state.json`
- [ ] Each sector names its team skill and lead agent
- [ ] No result file is treated as complete unless it exists
- [ ] Verdict is COMPLETE only with all nine results

### Case 2: Software team with a sector subset
**Fixture:** `modes.rigor: full`, user types `/ai-team software --sectors architecture,quality`.
**Expected:** Only those two sectors run, with `/create-architecture` and
`/qa-plan`; other sectors are absent from `plan.json`.
**Assertions:**
- [ ] Exactly two sectors are planned
- [ ] Unknown sector ids cause a clear error, not a silent skip

### Case 3: Rigor is not full
**Fixture:** `modes.rigor: standard` or no `modes` block.
**Expected:** Skill stops before any question, names `modes.rigor=full`, offers
`/project-settings modes.rigor=full`, and creates no sessions or files.
**Assertions:**
- [ ] No question tool call occurs before the stop
- [ ] No `plan.json`, `state.json` or session is created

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
