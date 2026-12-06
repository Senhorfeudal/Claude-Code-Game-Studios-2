# question-watchdog

OpenCode server plugin that keeps a runtime question deliverable when the
`oc-ui_show` card fails. It is part of the Senhorfeudal Game Studios
framework, not a game prototype.

## Problem

On OpenCode Mobile the `question` tool sometimes returns
`Tool execution interrupted` and no widget reaches the user. The `question-card`
skill routes through `oc-ui_show` instead, but when that card call errors, is
interrupted, or never renders, the question is left only in reasoning, and
nobody can answer it — which blocks any later question.

## What it does

1. Injects the delivery rule into every model request: call `oc-ui_show` first
   (via the `question-card` skill) with no reasoning before it; on an error,
   interruption or invisible card, immediately restate the question as numbered
   text and wait for the answer.
2. Arms a watchdog on every `oc-ui_show` tool call. If no delivery is confirmed
   within four seconds (default), it publishes the same question as a visible
   synthetic message in the session, with numbered options and a free-text
   answer line. It renders both payload shapes: the native `question` body
   (`questions`) and the `oc-ui_show` card (`title`, `body`, `ask`), so a failed
   card still shows its actual question instead of just a prefix.
3. Clears the watchdog when the tool completes, and publishes it immediately on
   a tool error. A call aborted before execution never reaches the tool hooks,
   so `session.idle` also scans the transcript for a failed `oc-ui_show` part
   and publishes the same fallback. Duplicate fallbacks for the same question
   are suppressed for 60 seconds.
4. Adds a runtime `question` deny to every agent whose instructions carry the
   `### Question Delivery (all runtimes)` clause, since `oc-ui_show` is now the
   default channel. Agent rules are appended after global rules, and the
   generated `opencode.jsonc` does not preserve this frontmatter, so the
   transform is reapplied whenever the plugin loads.
5. Injects the language-matching rule into every model request and localizes the
   fallback prefix and answer line (Portuguese, English, Spanish or French)
   from the question text, so a failed card stays in the user's language.

The plugin does not create or cancel forms and does not modify session state
beyond publishing the fallback. It only enforces delivery.

## Load

Add the directory to `plugins` in `opencode.jsonc`:

```jsonc
{
  "plugins": [
    "/root/projects/Home/Claude-Code-Game-Studios/plugins/question-watchdog"
  ]
}
```

Optional object form, with the same defaults:

```jsonc
{
  "plugins": [
    {
      "package": "/root/projects/Home/Claude-Code-Game-Studios/plugins/question-watchdog",
      "options": { "waitMs": 4000, "prefix": "Pergunta (card não exibido)" }
    }
  ]
}
```

Restart the OpenCode service after changing the plugin list.

## Verification

- `python3 -m unittest discover -s tests -p test_question_watchdog.py -v`
- Trigger an `oc-ui_show` call: the card should appear. To exercise the
  fallback, block the card delivery and confirm a numbered-text message reaches
  the session within `waitMs`.
- Interrupt the call before execution (`Tool execution interrupted`) and
  confirm the numbered text still appears at the next `session.idle`.
- Check `/api/agent`: every studio agent should carry a `question` deny rule.
- Check the server log for `[question-watchdog]` warnings; a warning means a
  hook could not arm or publish, not that the question was delivered.
