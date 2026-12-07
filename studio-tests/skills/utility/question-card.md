# Skill Test Spec: /question-card

## Skill Summary

`/question-card` is the default way to ask the user a question: it delivers the
question through the native `question` widget with short options and a
plain-text fallback when the widget is unavailable. Supports choice (2-6
options), free-text answers and confirmation (two options) questions. Falls
back to short numbered text when `question` errors or is unavailable.

---

## Static Assertions (Structural)

Checked against the SKILL.md by `/skill-test spec` — no fixture needed.

- [ ] Frontmatter has all required fields (`name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`)
- [ ] Canonical `### Language Matching (non-negotiable)` clause is present
- [ ] `allowed-tools` includes `question` and no `Write` or `Edit`
- [ ] Contains `question` and `question-card` references
- [ ] Contains verdict keywords: DELETED, COMPLETE, REFUSED, NOT ASSESSED when applicable
- [ ] States that the native `question` widget is the default channel
- [ ] Describes the fallback to plain numbered text when the widget fails
- [ ] States one decision per question, no batching of unrelated decisions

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

### Case 1: Choice question delivered via the `question` widget

**Fixture:** The runtime supports `question`.

**Expected behavior:**
1. The skill calls `question` with one question: full text, a short `header`,
   and 2-6 `options` of `{ label, description }`
2. The widget shows 2-4 short options with labels of 1-5 words
3. Context goes in option descriptions, not in a long preamble
4. The skill waits for the answer before continuing
5. The user's answer arrives as a normal user message

**Assertions:**
- [ ] No reasoning or draft text precedes the `question` call
- [ ] Exactly one decision is asked per call
- [ ] Option labels are 1-5 words

### Case 2: Widget failure falls back to plain text

**Fixture:** `question` errors or is unavailable.

**Expected behavior:**
1. The skill restates the question as short numbered text
2. A free-text answer option is included
3. The skill waits for the answer before writing or committing anything

**Assertions:**
- [ ] The fallback is plain numbered text, not raw reasoning
- [ ] The question is restated verbatim
- [ ] Nothing is written or committed before the answer

### Case 3: Confirmation question

**Fixture:** A yes/no decision is needed.

**Expected behavior:**
1. The widget offers exactly two options (e.g. Sim / Não, or Confirm / Cancel)
2. The user's free-text answer is interpreted against the offered options

**Assertions:**
- [ ] Exactly two options are shown
- [ ] Free text is interpreted against options

---

## Protocol Compliance

- [ ] Questions go through the native `question` widget, with no raw reasoning before the call
- [ ] Plain text is only a fallback when `question` is unavailable
- [ ] A skipped or dismissed question is not an answer; re-ask once through the widget
- [ ] The confirmation word or option is checked by the skill, not only by the runtime
- [ ] The skill writes no files and issues no deletion command of its own
