---
name: question-card
description: "Default way to ask the user any question: render it as an OpenCode Mobile card with oc-ui_show instead of the native question widget, which may freeze, interrupt, or fail to render."
argument-hint: "[question and options]"
user-invocable: true
allowed-tools: oc-ui_show
model: inherit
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
the card can present them unchanged.

# Question card — the default question channel

This is the default way to ask the user anything. It asks through `oc-ui_show`,
so it does not depend on the native `question` widget, which may freeze,
interrupt, or fail to render — especially on OpenCode Mobile.

## When to use

- Every user decision, confirmation and open question.
- The user explicitly asks for the card/question widget.
- The native `question` tool errors, is interrupted, or produces no visible
  widget.
- A previous question was left unanswered because the widget froze.
- You are in a lane where the native widget is unreliable.

Do **not** call the native `question` tool in the same turn after starting a
card question.

## How to ask

1. Decide the answer shape:
   - **Choice:** 2 to 6 short options. Use `ask: { "kind": "choice", "options": [...] }`.
   - **Form:** free text, multiple fields, or structured input. Use
     `ask: { "kind": "form", "fields": [...], "submitLabel": "..." }`.
   - **Confirmation:** two options, usually "Sim" and "Não".
2. Build a unique card id, for example `question-card-<topic>-<n>`.
3. Call `oc-ui_show` directly, with no reasoning or draft text before it:
   - `v`: `1`
   - `id`: the unique id
   - `title`: short title
   - `body`: one or more text elements containing the question and any needed
     context
   - `ask`: the choice or form
   
   Always repeat the question and the numbered options inside `body` as text,
   even when `ask` is present: a renderer may show the card without its `ask`,
   or show the options but not accept a tap. The body copy keeps the question
   answerable by number or free text.
4. End your turn immediately after the call. The user's answer arrives as a
   later message tagged `[oc-ui answer <id>]`.
5. Parse that answer and continue. If the answer is missing or ambiguous, ask
   again with a clearer card or use the numbered-text fallback below.

## Fallback

If `oc-ui_show` errors, is unavailable, or the user cannot answer the card:

1. Restate the question as short numbered text in your visible reply.
2. Include a free-text answer option.
3. Wait for the answer before writing or committing anything.

Never paste the tool call, its JSON payload or a shell-style command as the
question. If the card cannot be shown, the numbered prose *is* the question.

## Limits

`oc-ui_show` rejects a card that breaks these limits, so stay within them:

- `id`: lowercase letters, digits and `-`, at most 48 characters, unique per question.
- `title`: 1-120 characters.
- `body`: at most 40 elements; the whole card stays under 32 KB of JSON.
- `ask.choice`: 2-8 options; `ask.form`: at most 12 fields.
- One question per card; split unrelated decisions into separate cards.

If a card is rejected, do not retry the same payload: fix the limit, or use the
numbered-text fallback.

## Rules

- One question per card. Do not batch unrelated decisions.
- Keep option labels to 1-5 words.
- Put context in option descriptions, not in a long preamble.
- Do not use the native `question` tool while this card question is pending.
- If the user answers in free text, interpret it against the offered options and
  confirm when needed. A numbered or free-text reply is as valid as a widget
  selection.
- Never treat a skipped or dismissed answer as an answer: re-ask or fall back to
  numbered text.

## Example

```text
oc-ui_show:
  v: 1
  id: question-card-engine-1
  title: Escolha do engine
  body: [{ "type": "text", "text": "Qual engine usar neste projeto?" }]
  ask:
    kind: choice
    options:
      - id: web
        label: Web
        detail: Browser/Android, sem instalação local
      - id: godot
        label: Godot 4
        detail: GDScript/C#, 2D/3D
```

Then wait for `[oc-ui answer question-card-engine-1]`.
