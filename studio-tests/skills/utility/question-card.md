# Skill Test Spec: /question-card

## Skill Summary

`/question-card` is the default way to ask the user a question: it renders the
question through `oc-ui_show` (an OpenCode Mobile card) instead of the native
`question`/`AskUserQuestion` widget, which may freeze, interrupt, or fail to
render. Supports choice (2-6 options), form (free text or multiple fields) and
confirmation (two options) questions. Falls back to short numbered text when
`oc-ui_show` errors or is unavailable.

---

## Static Assertions (Structural)

Checked against the SKILL.md by `/skill-test spec` — no fixture needed.

- [ ] Frontmatter has all required fields (`name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`)
- [ ] Canonical `### Language Matching (non-negotiable)` clause is present
- [ ] `allowed-tools` includes `oc-ui_show` and no `Write` or `Edit`
- [ ] Contains `oc-ui_show` and `question-card` references
- [ ] Contains verdict keywords: DELETED, COMPLETE, REFUSED, NOT ASSESSED when applicable
- [ ] States that `oc-ui_show` is the default channel and the native widget is not used
- [ ] Describes the fallback to plain numbered text when the card fails
- [ ] States one question per card, no batching of unrelated decisions

---

## Director Gate Checks

None. This is a question-delivery utility skill; no director gate is invoked at
any `review_mode`.

---

## Fixture Defaults

Every case starts from `modes.rigor: minimal` and `modes.automation:
collaborative`, with no `project.local.yaml`.

---

## Test Cases

### Case 1: Choice question delivered via `oc-ui_show`

**Fixture:** The runtime supports `oc-ui_show`.

**Expected behavior:**
1. The skill calls `oc-ui_show` with `v: 1`, a unique `id`, `title`, `body`
   and `ask: { kind: 'choice', options: [...] }`
2. The card shows 2-4 short options with labels of 1-5 words
3. Context goes in option descriptions, not in a long preamble
4. The skill ends its turn immediately after the call
5. The user's answer arrives as `[oc-ui answer <id>]`

**Assertions:**
- [ ] No reasoning or draft text precedes the `oc-ui_show` call
- [ ] Exactly one card is sent per decision
- [ ] Option labels are 1-5 words

### Case 2: Native widget failure falls back to plain text

**Fixture:** `oc-ui_show` errors or is unavailable.

**Expected behavior:**
1. The skill restates the question as short numbered text
2. A free-text answer option is included
3. The skill waits for the answer before writing or committing anything
4. No `question`/`AskUserQuestion` tool is called

**Assertions:**
- [ ] The fallback is plain numbered text, not raw reasoning
- [ ] No native question tool call is made
- [ ] The question is restated verbatim

### Case 3: Confirmation question

**Fixture:** A yes/no decision is needed.

**Expected behavior:**
1. The card offers exactly two options (e.g. Sim / Não, or Confirm / Cancel)
2. The user's free-text answer is interpreted against the offered options

**Assertions:**
- [ ] Exactly two options are shown
- [ ] Free text is interpreted against options

---

## Protocol Compliance

- [ ] Questions go through `oc-ui_show`, with no raw reasoning before the call
- [ ] Plain text is only a fallback when `oc-ui_show` is unavailable
- [ ] A skipped or dismissed question is not an answer; re-ask once through the card
- [ ] The confirmation word or option is checked by the skill, not only by the runtime
- [ ] The skill writes no files and issues no deletion command of its own
