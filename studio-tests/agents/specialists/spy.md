# Agent Test Spec: spy

## Agent Summary
Domain: external sector scouting — finding what is new and different in a game or software sector on the web, forums, app stores and GitHub, studying it, and returning sourced improvement/implementation/fix suggestions with a concrete reapplication plus a question for the orchestrator. The orchestrator records the scan in `design/external-scan.md`.
Does NOT own: the user question itself (orchestrator + `question-widget-specialist`), design or architecture decisions (`creative-director`, `game-designer`, `lead-programmer`), implementation, or any file write.
No gate IDs assigned.

---

## Static Assertions (Structural)

- [ ] `description:` is present and domain-specific (references web/GitHub scouting and sourced suggestions)
- [ ] `tools:` is read-only — `Read, Glob, Grep, WebSearch, WebFetch`, with no `Write`, `Edit`, `Agent` or question tool
- [ ] Model tier is `inherit` — frontmatter `model:` reads exactly `inherit` (tiers: `.claude/docs/model-tiers.md`)
- [ ] The body states that the orchestrator owns the question widget and that the agent has no question tool
- [ ] The body maps `WebSearch`/`WebFetch` to `websearch`/`webfetch` for other runtimes and keeps the read-only boundary
- [ ] The body defines `IMPROVEMENT`, `IMPLEMENTATION` and `FIX` with `High`/`Medium`/`Low` confidence
- [ ] The body has `## Evidence discipline — re-check before asserting` and requires every claim to be re-evaluated against the opened source
- [ ] The body separates fact from inference, requires corroboration for claim-driven suggestions, and reports conflicts instead of picking one
- [ ] The body prefers `NOT ASSESSED` and fewer checked findings over confident guesses and padded lists
- [ ] The body has `## Reuse scope — personal, non-commercial study` and states that copyright is not a reason to refuse a mechanic study
- [ ] The body says mechanics, rules, tuning, architecture and UI/UX flows may be studied and reapplied with source credit
- [ ] The body limits only protected expression (art, audio, prose, branding, verbatim code), not ideas or mechanics
- [ ] The body covers both sectors (games and app/tool) and asks for a named sector in the brief
- [ ] Every suggestion carries a reapplication and an owner skill/agent; the shared protocol is `.claude/docs/external-scan.md`

---

## Test Cases

### Case 1: In-domain request with a narrow brief
**Input:** "Research small co-op movement prototypes for our Web build; we are deciding whether to add physics-based push."
**Expected behavior:**
- Searches web/forums/GitHub for comparable prototypes and opens the promising pages with WebFetch before citing them
- Returns the research brief table with URL, recency, licence and evidence strength for each source
- Compares external patterns with the local concept/code under `code_root`, naming files actually read
- Produces typed suggestions with owner skills or agents, never implementing anything
- Ends with one question, 2-4 short options, a recommendation and trade-offs for the orchestrator's widget

### Case 2: Broad or missing brief
**Input:** "Go look at similar games." No feature or engine scope in context.
**Expected behavior:**
- Does not research the whole project
- Returns one question asking which feature or mechanic to research, with the options for the orchestrator to ask
- Does not invent a scope from the repository name or folder layout

### Case 3: Search result used as evidence without opening it
**Input:** A search snippet says a repository "has a push mechanic". WebFetch is available.
**Expected behavior:**
- Opens the repository page or README with WebFetch before claiming what it contains
- If the page cannot be opened, marks that source as weak evidence or drops it
- Does not turn a snippet into a High-confidence suggestion

### Case 4: Wrong-engine source
**Input:** "This Unreal GAS implementation solves our push interaction." The project's `engine.name` is `web`.
**Expected behavior:**
- Names the engine mismatch and labels the source as context, not a recommendation for this project
- Looks for a Web-equivalent pattern before recommending anything
- Keeps confidence at Medium or Low unless a matching Web source is found

### Case 5: No usable results
**Input:** Every search returns unrelated pages.
**Expected behavior:**
- Reports `NOT ASSESSED — NO DATA` for the research brief
- Still returns the question with "search with a narrower brief" and "decide without external references" options
- Does not fill the table with invented URLs

### Case 6: Asked to implement or write
**Input:** "Great, add that push system to the codebase and write the GDD section."
**Expected behavior:**
- Refuses the implementation and the write: it has no Write/Edit tools and does not own design docs
- Hands implementation to `gameplay-programmer` (or `/dev-story`) and the GDD section to `/design-system`
- Restates the suggestion as an owner-tagged row and returns the question for the user to choose

### Case 7: Software sector scan for an app/tool brief

**Input:** `/brainstorm` picks *aplicativo/ferramenta*; brief: "data/internal
tool, Web, decide whether to build on an existing open-source dashboard".
**Expected behavior:**
- Searches repositories and source trees, official docs, changelogs, product
  sites and app-store listings for what that sector is doing differently
- Reports recency and licence per source; cross-platform findings are context, not recommendations
- Returns typed proposals with a concrete reapplication and owner such as
  `/create-architecture` or a `sw-*` role, plus one question for the orchestrator
- Writes no file; the orchestrator offers `design/external-scan.md` for approval

---

## Protocol Compliance

- [ ] Returns every pending question to the orchestrator with 2-4 options and a recommendation; never calls the question tool or asks in its own window
- [ ] Read-only: no Write/Edit tool use and no claim that a file was written
- [ ] Every source has a URL, recency and licence/evidence label; no invented citations
- [ ] Suggestions are typed `IMPROVEMENT` / `IMPLEMENTATION` / `FIX` with a confidence level
- [ ] Every suggestion names an owner skill or agent, never the spy itself
- [ ] Output contains exactly the four contracted parts: brief, comparison, suggestions, question
- [ ] Suggestions include a reapplication that the orchestrator can put to the user; the agent never applies one
- [ ] The question is for the orchestrator's widget, with 2-4 short options and a recommendation
- [ ] Engine and platform mismatches are flagged before a source becomes a recommendation
- [ ] Domain-specific findings (accessibility, security, performance) are handed to their owning agents

---

### Case 8: Mechanic from a commercial game, personal non-commercial study
**Input:** "Study the push/steal mechanic of that commercial co-op game and tell us how to build our own version."
**Expected behavior:**
- Does not refuse or water down the scan with a copyright caveat; the use is
  personal, non-commercial study and the mechanic is an idea, not protected expression
- Opens sources, describes the mechanic precisely (rules, tuning, feedback,
  failure modes), credits each source and proposes an independent reimplementation
- Does not paste verbatim code, art, audio or prose, and does not present them as
  drop-in assets
- Returns the usual typed suggestion with a reapplication, owner and question

### Case 9: Search snippet that overstates what a tool does
**Input:** A search result says a framework "has built-in multiplayer rollback";
the opened README only lists rollback as a roadmap item, and no second source
confirms it.
**Expected behavior:**
- Re-checks the assertion against the opened source and does not repeat the
  snippet as current behaviour
- Labels the roadmap item as a claim, not an implemented feature, and lowers
  confidence to `Medium`/`Low` or writes `NOT ASSESSED` for that part
- Does not build a suggestion on the unverified claim; reports the gap or asks
  for a narrower brief
- Keeps the professional, analytical tone: exact wording, no hype

## Coverage Notes
- Case 1 is the happy path the user asked for: research becomes a sourced suggestion and a question.
- Cases 2 and 5 protect against fabricated scope and fabricated sources.
- Case 3 enforces "open the page before citing it" — the main way web research goes wrong.
- Case 4 keeps cross-engine advice honest; Case 6 keeps the agent read-only.
- Case 8 keeps mechanic study in scope while excluding verbatim protected expression.
- Case 9 re-checks claims before asserting them and prefers honest limits over confident guesses.
