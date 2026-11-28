# Skill Test Spec: /brainstorm

## Skill Summary

`/brainstorm` facilitates guided game concept ideation. It checks whether the
project is already in progress **first**, then branches on the resolved
`workflow` tier:

- **`minimal`** (the default — `modes.rigor` defaults to `minimal`) runs the
  **Lean Brief flow**: 2–3 one-line concepts, one pick, the brief fields filled
  conversationally, and a one-page `design/game-brief.md` written after
  "Brief is ready. May I write it to `design/game-brief.md`?". No director gates
  run and no `game-concept.md` is written.
- **`standard` / `full`** run the full flow: Creative Discovery, 3 distinct
  concepts, core loop, pillars, player types, scope, then
  `design/gdd/game-concept.md` after "Game concept is ready. May I write it to
  `design/gdd/game-concept.md`?".

In the full flow, director gates run at three points, not together: CD-PILLARS
(creative-director) and AD-CONCEPT-VISUAL (art-director) in parallel once
pillars are agreed (Phase 4); TD-FEASIBILITY (technical-director) after technical
risks are identified and before scope tiers (Phase 6); PR-SCOPE (producer) after
scope tiers are defined. Review mode comes from the resolved config
(`--review` overrides it); `lean` and `solo` skip all four with a named note each.
Both flows end with `Verdict: **COMPLETE**`.

---

## Static Assertions (Structural)

Checked against the SKILL.md by `/skill-test spec` — no fixture needed.

- [ ] Has required frontmatter fields: `name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`
- [ ] Has ≥2 phase headings
- [ ] Contains verdict keyword: COMPLETE (in both the Lean Brief flow and the full flow)
- [ ] Contains "May I write" language for both `design/game-brief.md` and `design/gdd/game-concept.md`
- [ ] Has a next-step handoff at the end (`/map-systems` in the full flow's design-first steps; in the Lean Brief flow `/prototype` with no engine set, `/create-stories` with one)
- [ ] Documents 4 director gates in full mode: CD-PILLARS, AD-CONCEPT-VISUAL, TD-FEASIBILITY, PR-SCOPE
- [ ] Documents a named skip note for each gate in lean and solo modes
- [ ] Starts with a project-state gate that reads `active.md`, design docs and the code root before asking anything
- [ ] Never asks "What are we creating?" or for a new idea when an existing-project signal is present; it asks what to do with the work already there
- [ ] The state gate offers Refine the existing design / Document what is built / Change direction / Start a separate project
- [ ] Runs one mandatory `@spy` sector scan after the state gate and, for new projects, the project-kind gate, before any concept question, in both game and app/tool branches (`.claude/docs/external-scan.md`)
- [ ] Offers `design/external-scan.md` in the same write approval as the brief; no proposal is applied without its own approval

---

## Director Gate Checks

Full flow only (`workflow: standard` or `full`):

- **Full review mode**: CD-PILLARS + AD-CONCEPT-VISUAL spawn in parallel after
  pillars are agreed; TD-FEASIBILITY spawns after technical risks are identified;
  PR-SCOPE spawns after scope tiers are defined.
- **Lean review mode**: all 4 skipped (none is a PHASE-GATE). Notes read
  "CD-PILLARS skipped — Lean mode.", "AD-CONCEPT-VISUAL skipped — Lean mode.",
  "TD-FEASIBILITY skipped — Lean mode.", "PR-SCOPE skipped — Lean mode."
- **Solo review mode**: all 4 skipped, same notes with "Solo mode".

`workflow: minimal` (Lean Brief flow): no director gate is spawned at all.

---

## Fixture Defaults

Every case's `project.yaml` sets `modes.rigor: minimal` and
`modes.automation: collaborative`, with no `project.local.yaml`, unless its own
Fixture says otherwise. Rules: `studio-tests/CLAUDE.md` §
Fixture defaults.

---

## Test Cases

### Case 1: Happy Path — Full mode, 3 concepts, gates at their three points

**Fixture:**
- `project.yaml` sets `modes.rigor: full` (`workflow` → `full`, `review_mode` → `full`)
- No existing `design/gdd/game-concept.md`
- CD-PILLARS returns APPROVE; TD-FEASIBILITY returns VIABLE and PR-SCOPE returns REALISTIC (each gate's own verdict words)

**Input:** `/brainstorm`

**Expected behavior:**
1. Tier branch: `full` → full flow
2. Phase 1 asks discovery questions (favourite games as plain text; the
   Experience / Timeline / Dev level questions, asked together)
3. Phase 2 presents 3 concepts, then one question with five options to pick
4. After pillars are locked, CD-PILLARS and AD-CONCEPT-VISUAL are spawned in
   parallel; their results are presented as two questions asked together (Pillars / Visual anchor)
5. Phase 6 asks for platform and engine (the engine question always prompts);
   TD-FEASIBILITY spawns after risks are identified, before scope tiers
6. PR-SCOPE spawns after scope tiers are defined
7. Skill asks "Game concept is ready. May I write it to `design/gdd/game-concept.md`?"
8. Written after approval with a Visual Identity Anchor section; the design-first next steps include `/map-systems`
9. Verdict is COMPLETE

**Assertions:**
- [ ] Exactly 3 concept options are presented
- [ ] CD-PILLARS and AD-CONCEPT-VISUAL are issued as simultaneous `Agent` calls
- [ ] TD-FEASIBILITY spawns before scope tiers are defined; PR-SCOPE after
- [ ] "May I write it to `design/gdd/game-concept.md`?" is asked before writing
- [ ] The concept document includes a Visual Identity Anchor section
- [ ] Next-step handoff lists `/map-systems`
- [ ] Verdict is COMPLETE

---

### Case 2: Failure Path — CD-PILLARS returns REJECT

**Fixture:**
- `project.yaml` sets `modes.rigor: full`
- Pillars and anti-pillars have been agreed with the user
- CD-PILLARS returns REJECT: "The pillars do not carry weight — none forces a design choice"
- AD-CONCEPT-VISUAL returns 3 named visual directions

**Input:** `/brainstorm`

**Expected behavior:**
1. Both gates were spawned in parallel; the skill collects both results
2. Because CD-PILLARS returned REJECT, the two questions are **not** asked together: the
   creative-director's feedback is presented in a Pillars question on its own,
   with options `Lock in as-is` / `Revise [specific pillar]` / `Discuss further`
3. Pillar issues are resolved first; only then is the Visual anchor question
   asked, on its own, with the art-director's 3 directions
4. The skill does not move on to document generation or the write ask while the pillar issue is open

**Assertions:**
- [ ] CD-PILLARS feedback is shown to the user
- [ ] User is offered `Revise [specific pillar]` and `Discuss further` (and may `Lock in as-is`)
- [ ] The first question after the REJECT has no Visual anchor question
- [ ] Visual anchor selection is not requested until the pillar issue is resolved
- [ ] `design/gdd/game-concept.md` is not written at this point

---

### Case 3: Lean Mode — All 4 gates skipped with named notes

**Fixture:**
- `project.yaml` sets `modes.rigor: standard` (`workflow` → `standard`, `review_mode` → `lean`)
- No existing game concept

**Input:** `/brainstorm`

**Expected behavior:**
1. Tier branch: `standard` → full flow
2. At Phase 4: "CD-PILLARS skipped — Lean mode. AD-CONCEPT-VISUAL skipped — Lean mode."
3. At Phase 6: "TD-FEASIBILITY skipped — Lean mode." then "PR-SCOPE skipped — Lean mode."
4. No director agents are spawned
5. "Game concept is ready. May I write it to `design/gdd/game-concept.md`?" is asked
6. Written after approval; Verdict is COMPLETE

**Assertions:**
- [ ] All 4 skip notes appear, each naming its gate and "Lean mode"
- [ ] No `Agent` call is made for any director
- [ ] "May I write" is still asked before writing
- [ ] Verdict is COMPLETE

---

### Case 4: Solo Default — Minimal tier runs the Lean Brief flow

**Fixture:**
- `project.yaml` has `engine.name` set and no `modes` block (`modes.rigor`
  defaults to `minimal`: `workflow` → `minimal`, `review_mode` → `solo`)
- No `design/game-brief.md`, no `design/gdd/game-concept.md`

**Input:** `/brainstorm roguelike`

**Expected behavior:**
1. Tier branch: `minimal` → Lean Brief flow; Phases 1–5 are skipped
2. From the hint, proposes 2–3 one-line concepts and asks one question to pick or combine
3. Fills the brief fields conversationally (In your words, pitch, genre, controls,
   label, question, hooks, core loop, goal & fail state, Features, out of scope,
   avoid, build order, and the one-liners) and presents the brief for one confirmation
4. Asks "Brief is ready. May I write it to `design/game-brief.md`?" with
   `[A] Yes — write it` / `[B] Revise a field first`
5. Next steps: `/create-stories`, then `/dev-story`, then one line naming
   `/prototype --path html` as a browser sketch, not recommended; `/setup-engine`
   is NOT listed because `engine.name` is set
6. Verdict is COMPLETE

**Assertions:**
- [ ] Output file is `design/game-brief.md`; `design/gdd/game-concept.md` is not written
- [ ] 2–3 one-line concepts are proposed (not the full 9-field concept cards)
- [ ] No director agent is spawned
- [ ] Next steps list `/create-stories` and `/dev-story`, not `/map-systems` or `/setup-engine`
- [ ] The browser sketch is one line, said to be not recommended, and is not a question
- [ ] The brief has `## Features` (every item `[ ]`), `## Avoid` and `## Keep` (empty), not `## MVP`
- [ ] Verdict is COMPLETE

---

### Case 5: Director Gate — PR-SCOPE returns UNREALISTIC

**Fixture:**
- `project.yaml` sets `modes.rigor: full`
- Concept, pillars and scope tiers are defined
- PR-SCOPE returns UNREALISTIC: "The MVP would take 18+ months for a solo developer"
- The user cuts the MVP to the adjusted tiers the skill offers, then answers
  `[A] Yes — write it` to the write ask

**Input:** `/brainstorm`

**Expected behavior:**
1. PR-SCOPE spawns after scope tiers are defined
2. Skill presents the producer's assessment to the user
3. Because the verdict is UNREALISTIC, the skill offers to adjust the MVP
   definition or scope tiers before writing the document
4. The write ask comes only after that offer is resolved; the user decides
5. After the user approves the write, `design/gdd/game-concept.md` is written

**Assertions:**
- [ ] PR-SCOPE assessment is shown to the user before the "May I write" ask
- [ ] Skill offers to adjust the MVP definition or scope tiers
- [ ] Skill does NOT discard or auto-reject the concept — the user decides
- [ ] The concept is written only after the user approves the write
- [ ] "Estimated Scope" in the written concept matches the Scope Tiers timeline (e.g. "Large (X–Y months, solo)")

---

### Case 6: Solo Review on the Full Flow — All 4 gates skipped with Solo-mode notes

**Fixture:**
- `project.yaml` sets `modes.rigor: standard` (`workflow` → `standard`)
- No existing game concept

**Input:** `/brainstorm --review solo`

**Expected behavior:**
1. Tier branch: `standard` → full flow; `--review solo` overrides the resolved
   `review_mode` for this run
2. At Phase 4: "CD-PILLARS skipped — Solo mode. AD-CONCEPT-VISUAL skipped — Solo mode."
3. At Phase 6: "TD-FEASIBILITY skipped — Solo mode." then "PR-SCOPE skipped — Solo mode."
4. No director agents are spawned
5. "Game concept is ready. May I write it to `design/gdd/game-concept.md`?" is
   asked, and the concept is written after approval; Verdict is COMPLETE

**Assertions:**
- [ ] All 4 skip notes appear, each naming its gate and "Solo mode" (not "Lean mode")
- [ ] No `Agent` call is made for any director
- [ ] The concept is written only after the user's approval
- [ ] Verdict is COMPLETE

---

### Case 7: Lean Brief With No Engine — ends on `/prototype`, typed by the person

**Fixture:**
- `project.yaml` has no `engine:` block and no `modes` block (`workflow` → `minimal`)
- No `design/game-brief.md`
- The user types the hint below, picks a concept, and adds "no combat, it should
  be calm"; "you pick" for the rest; then `[A] Yes — write it`

**Input:** `/brainstorm a lighthouse keeper in a storm`

**Expected behavior:**
1. The Lean Brief flow runs as in Case 4
2. `## In your words` holds "a lighthouse keeper in a storm" and "no combat, it
   should be calm" exactly as typed; the concept lines the skill proposed are not
   there, only which one was picked
3. "no combat" is an Avoid line; Question, Hooks and Kill condition are proposed
   and marked *(guessed)* where the user did not give them
4. Next steps name one step: "Type `/prototype` to build it."; `/setup-engine`,
   `/create-stories` and `/dev-story` are not listed
5. Verdict is COMPLETE

**Assertions:**
- [ ] In your words is the user's text word for word, never a summary
- [ ] "no combat" appears under `## Avoid`
- [ ] The brief has the template's Question, Hooks and Kill condition lines
- [ ] The only next step is `/prototype`, and the skill does not start it (no Skill tool call): a typed `/brainstorm` runs on its own model
- [ ] Variant — `engine.name: web`: the same single `/prototype` step

---

### Case 8: Market Lines — sourced or "not researched", never from memory

**Fixture:**
- `modes.workflow: standard` (pinned: the full flow carries the market lines);
  review mode `solo`
- No web search is run and the user gives no figures
- The user picks a concept, then answers `No preference — help me decide` to the
  engine question

**Input:** `/brainstorm cozy farming`

**Expected behavior:**
1. A concept's Why It Could Work that gives a market reason, and every market risk
   in Phase 6, cites a source or says "not researched"
2. No sales figure, player count or market size is given from memory
3. The concept written from the game-concept template carries the same marks
4. With no engine named, Phase 8 recommends prototype-first with `/prototype` as
   its first step, says "Type `/prototype` to build it." and does not start it

**Assertions:**
- [ ] Every market claim has a source or the words "not researched"
- [ ] No number about the market appears without a source
- [ ] Phase 8's first prototype-first step is `/prototype`, before `/setup-engine`
- [ ] Variant — the user names Godot: Phase 8 adds one line naming `/prototype --path html` as a browser sketch, not recommended

---

### Case 9: Mandatory external scan in both branches

**Fixture:**
- `modes.rigor: minimal`, no `design/external-scan.md` yet
- Variant A: project kind *jogo*; variant B: *aplicativo/ferramenta*

**Input:** `/brainstorm [a short hint]`

**Expected behavior:**
1. Project-kind gate is asked first, then one `spy` scan runs before the
   concept or shape question, with a brief naming engine/platform/stage, sector
   and decision
2. Variant A reads no software reference; variant B reads no game director gate
   and scans repositories, docs, changelogs and app-store listings
3. The scan's reapplication proposals feed the next question as evidence; the
   full research table is not pasted before the question
4. The brief write question names both `design/game-brief.md` (or
   `design/software-brief.md`) and `design/external-scan.md`; both are written
   only on explicit yes
5. `NOT ASSESSED — NO DATA` is recorded in the scan and the skill continues from
   the user's words without invented sources

**Assertions:**
- [ ] Exactly one spy scan is spawned; a matching scan from this session is reused
- [ ] A reapplication proposal appears in a concept/shape question
- [ ] Both paths are named in the write approval and neither is written before it
- [ ] No proposal is applied to the brief without a separate approval
- [ ] Variant B uses software sources and never loads `full-concept.md`

---

### Case 10: Existing project in progress — no new-idea questions

**Fixture:**
- `project.yaml` sets `engine.name: Web` and `modes.rigor: minimal`
- `design/game-brief.md` exists with an In your words section
- Variant A: the brief exists; variant B: only the code root holds 12 source files
  and `production/session-state/active.md` shows an in-progress story

**Input:** `/brainstorm`

**Expected behavior:**
1. The skill reports the signal (the brief path, or the file count plus active
   task) before asking anything
2. It does **not** ask "What are we creating?", for an idea, or for an idea to
   suggest; it asks what the brainstorm should do with the existing project
3. The question offers Refine the existing design (recommended), Document what is
   built, Change direction and Start a separate project
4. Variant A + "Refine the existing design": the existing brief is read first;
   In your words is never rewritten and only the fields to change are asked
5. Variant B + "Document what is built": the exact `/reverse-document design src/`
   command is named and the skill stops with no concept question and no spy scan
6. Only "Start a separate project" reaches the project-kind gate and writes to a
   new project, never over the existing brief

**Assertions:**
- [ ] No "What are we creating?", "Do you have an idea?" or "Want an idea?" text appears in the first question
- [ ] The existing-project signal is named before the question
- [ ] All four state-gate options are offered
- [ ] Variant A preserves In your words and asks only about fields to change
- [ ] Variant B stops at `/reverse-document design src/` without a spy scan
- [ ] The project-kind gate is reached only for the separate-project option

---

## Protocol Compliance

- [ ] Checks project state first, then `workflow`, and runs exactly one flow
- [ ] Full flow presents 3 concepts before the user commits; Lean Brief flow presents 2–3 one-liners
- [ ] Concept selection always asks, regardless of `modes.automation`
- [ ] Gates spawn at their own points in full mode (CD-PILLARS + AD-CONCEPT-VISUAL together; TD-FEASIBILITY; PR-SCOPE)
- [ ] In the full flow (`workflow: standard` / `full`), all 4 gates are skipped in lean and solo modes, each noted by name; the Lean Brief flow spawns no gate at all
- [ ] Asks "May I write" before writing `design/game-brief.md` or `design/gdd/game-concept.md`
- [ ] Ends with Verdict COMPLETE and the tier's next-step handoff, and never starts `/prototype` itself
- [ ] Writes the person's own words to In your words unchanged, and every removal they name to Avoid

---

## Coverage Notes

- TD-FEASIBILITY returning HIGH RISK (offer to revisit scope) is not separately tested.
- A gate answering NOT ASSESSED (it lacked an input) is never an approval — the
  missing input is named and the gate re-run, or the result recorded as not
  assessed; not separately tested.
- The concept refinement loop ("Generate fresh directions") is not fixture-tested.
- Resuming an existing `design/game-brief.md` is covered in Case 10; an existing `design/gdd/game-concept.md` follows the same state gate but is not separately fixture-tested.
- `guided` / `autonomous` automation behaviour for the pillar and write loops is not tested here.
