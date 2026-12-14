---
name: question-card
description: "Forma padrão de fazer qualquer pergunta ao usuário: use o widget nativo `question` com opções curtas e um fallback imediato em texto puro quando estiver indisponível."
argument-hint: "[question and options]"
user-invocable: true
allowed-tools: question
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
the widget can present them unchanged.

# Question delivery — the runtime question widget

This is the default way to ask the user anything: the question widget the
runtime provides. Prefer a repo-native tool such as `ask` when the project ships
one (the question-widget plugin); otherwise use the native `question` tool. One
call carries one question, with a header, options and an optional
multiple-choice flag.

## When to use

- Every user decision, confirmation and open question.
- A write approval ("May I write this to [path]?").
- A choice between designs, engines, names or next steps.

## How to ask

1. Decide the answer shape:
   - **Choice:** 2 to 4 short options with a one-sentence description each.
   - **Free text:** the native tool always offers a free-text answer; put the
     requested format in the question text.
   - **Confirmation:** two options, usually "Sim" and "Não".
2. Call `question` directly, with no reasoning or draft text before it:
   - `question`: the full question, in the user's language
   - `header`: a very short label (max 30 characters)
   - `options`: `{ label, description }` pairs; add "(Recommended)" to your pick
   - `multiple`: only when the user may pick more than one option
3. Wait for the answer before writing or committing anything.

## Fallback

If `question` errors, is interrupted, or renders no visible widget:

1. Restate the question as short numbered text in your visible reply.
2. Include a free-text answer option.
3. Wait for the answer before writing or committing anything.

## Widget-safe payload

The app widget is happiest with one small, plain question. Keep every call
inside these limits:

- **One question per call.** Ask the next question only after the answer.
- **2 to 4 options**, never more. If a decision needs more, split it.
- **No `multiple: true`.** Ask the choices one by one instead.
- **Plain text only**: no markdown tables, code blocks or JSON inside the
  question text, header or option labels.
- Header up to 30 characters, question up to two short sentences, labels 1-5
  words and one-sentence descriptions.

Long context belongs in your message before the question, not in the widget.

## Rules

- One decision per question. Do not batch unrelated decisions.
- Keep option labels to 1-5 words.
- Put context in the question text or option descriptions, not in a long
  preamble.
- Never treat a skipped or dismissed answer as an answer: re-ask or fall back to
  numbered text.
- Never print tool-call JSON or a raw payload as the question. If the widget does
  not render, rewrite it as formatted numbered text (the question, one line per
  option, a free-text line) and wait.
- Never write tool-call markup as text instead of calling the tool. SQML is
  not supported by OpenCode, so never emit SQML tool-call syntax (or XML/JSON
  tool-call markup). If the tool cannot be called, ask the question as plain
  numbered text.
- If the user answers in free text, interpret it against the offered options and
  confirm when needed.
- Do not repeat the same question through two channels in the same turn.

## Example

```text
question:
  questions:
    - question: "Qual engine usar neste projeto?"
      header: "Engine"
      options:
        - label: "Web (Recomendado)"
          description: "Browser/Android, sem instalação local"
        - label: "Godot 4"
          description: "GDScript/C#, 2D/3D"
```

Then wait for the user's answer before writing anything.

## Next Step

Hand the answer back to the skill that asked and continue its flow. When the
widget is unavailable, keep the numbered-text fallback above and wait for the
reply before writing or committing anything.
