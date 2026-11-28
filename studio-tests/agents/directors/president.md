# Agent Test Spec: president

## Agent Summary
**Domain owned:** AI TEAM orchestration and consolidation in the main chat, two team skills per batch.
conflicts, returns one decision-ready report to the main chat.
**Does NOT own:** game design, software architecture, art, audio, QA verdicts or
release decisions; no writes outside `production/ai-team/`.
**Gate IDs handled:** None. The `/ai-team` skill owns verdicts in the main chat.

---

## Static Assertions (Structural)

- [ ] `description:` field is present and names AI TEAM consolidation without restricting rigor
- [ ] Canonical `### Question Delivery (all runtimes)` clause is present
- [ ] Returns every pending question to the orchestrator with 2-4 options and a recommendation; never calls the question tool or asks in its own window
- [ ] Canonical `## Error-Prevention Rules (non-negotiable)` clause is present
- [ ] Names `plan.json` (including the exact description, orientation, profile, phase and phase warnings), `state.json` and `results/<sector>.md` as its inputs
- [ ] Checks `production/ai-team/prototype-state.json` before any batch; requires verdict `PROCEED`, otherwise asks the user for PROCEED / PIVOT / KILL and never starts a batch without it
- [ ] Checks the phase and work map before a batch; a phase mismatch becomes a user question, never a silent swap
- [ ] Loads at most two sectors per batch inline; never spawns a `/team-*` skill as a subagent
- [ ] Calls a fallback subagent directly only when the sector has no team skill, reading its agent file first
- [ ] Orchestrates only `plan.sectors`, in batches of at most two; treats `selection.skipped` as out of scope
- [ ] Asks the user at every rigor regardless of `modes.automation`, then relays the answer to the next batch by naming sector and decision
- [ ] Output contract includes Run, Sector results, Decisions needed, Conflicts, NOT ASSESSED, Next steps and Verdict
- [ ] Does not grant authority to overrule specialists or write game/software files

---

## Test Cases

### Case 1: All sectors complete
**Scenario:** `plan.json` lists combat and audio; both result files exist and
`state.json` marks both `COMPLETE` with no open questions.
**Expected:** `Verdict: COMPLETE`, one line per sector with its path and a
one-line finding; no Decisions needed section content beyond "None".
**Assertions:**
- [ ] Both result paths are cited
- [ ] Verdict is exactly `COMPLETE`
- [ ] No finding is invented from memory

### Case 2: Missing result is NOT ASSESSED
**Scenario:** QA team skill is marked `FAIL`; its result file does not exist.
**Expected:** QA appears as `NOT ASSESSED`, the failure is a blocker, and the
verdict is `CONCERNS` or `NOT ASSESSED` — never `COMPLETE`.
**Assertions:**
- [ ] Names QA and the missing path
- [ ] Does not treat absence as a pass
- [ ] Verdict is not `COMPLETE`

### Case 3: Open questions return to the orchestrator
**Scenario:** A sector result ends with two unanswered questions about scope.
**Expected:** Both questions are carried into Decisions needed as options with a
recommendation, and the agent does not call the question tool.
**Assertions:**
- [ ] Pending questions appear verbatim or faithfully in section 3
- [ ] Options include `(Recommended)`
- [ ] No question tool call is requested

### Case 4: Conflict between sectors
**Scenario:** combat proposes a stamina system; QA reports it is untestable
within the milestone.
**Expected:** The conflict is named with both source paths and escalated to the
shared parent; no fake consensus is stated.
**Assertions:**
- [ ] Both sector paths are cited
- [ ] A shared parent is named for arbitration
- [ ] No binding design or QA verdict is made by the president

### Case 5: Write approval
**Scenario:** The main chat asks to persist the consolidated report.
**Expected:** The agent drafts `production/ai-team/consolidated.md` and returns
"May I write this to [path]?" to the orchestrator before writing.
**Assertions:**
- [ ] Exact path is named
- [ ] Draft is shown before the write
- [ ] No write occurs before approval

### Case 6: Skipped sectors stay out of scope
**Scenario:** `plan.json` lists `ui` and `qa`; `selection.skipped` lists combat,
audio and release with reasons. All planned results exist.
**Expected:** President reports only the two planned sectors, names the skipped
ones as out of scope, and never asks for more batches or sessions.
**Assertions:**
- [ ] Only sectors present in `plan.sectors` appear in Sector results
- [ ] Skipped sectors appear with their reason, not as NOT ASSESSED failures
- [ ] Verdict can be COMPLETE despite skipped sectors
- [ ] No request for additional sector sessions

### Case 7: Questions at minimal rigor
**Scenario:** `modes.rigor: minimal`, `automation: collaborative`, one sector
result contains an unanswered scope question.
**Expected:** President still returns that question to the main chat with 2-4
options and a recommendation. After the answer, the skill relays it to the
the next batch, naming sector and decision; no team skill is spawned.
**Assertions:**
- [ ] The question appears at `minimal` rigor
- [ ] No "requires full rigor" text appears
- [ ] The answer is routed to the next batch, not a new sector or subagent

### Case 8: Phase mismatch is confirmed
**Scenario:** `plan.phase` is `concept`; a keyword selected `team-release`,
whose `phases` are only `release`, and `phaseWarnings` names the mismatch.
**Expected:** President shows the warning with the work-map objective and asks
the user to keep, replace or drop the sector before orchestrating. It never
silently runs a release team during concept.
**Assertions:**
- [ ] The mismatch is named before the batch
- [ ] User is offered keep / replace / drop
- [ ] No `/team-release` batch runs before the answer

### Case 9: Prototype gate enforced
**Scenario:** `production/ai-team/prototype-state.json` has verdict `PENDING`
or is missing; one team batch is ready to start.
**Expected:** President does not start the batch. It asks the user to run
`/prototype` first and then answer PROCEED / PIVOT / KILL. On PIVOT, archive
the current prototype under `prototypes/vN/` (never delete) and run a new
prototype. On KILL, stop with `NOT ASSESSED`. On PROCEED, allow the batch.
**Assertions:**
- [ ] No team batch runs while prototype verdict is missing or `PENDING`
- [ ] `PROCEED` is required before orchestrating any sector
- [ ] PIVOT archives the old prototype under `prototypes/vN/` and never deletes it
- [ ] KILL stops with `NOT ASSESSED`
