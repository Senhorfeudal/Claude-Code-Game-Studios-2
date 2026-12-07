# question-watchdog

OpenCode server plugin that keeps a runtime question deliverable when the
native `question` widget fails to render. It is part of the Senhorfeudal Game
Studios framework, not a game prototype.

## Problem

On OpenCode Mobile the `question` widget sometimes does not render, and the
question ends up visible only as raw tool JSON (or not at all). Nobody can
answer it, which blocks any later question.

## What it does

1. Injects the delivery rule into every model request: call `question` first
   (via the `question-card` skill) with no reasoning before it; on an error,
   interruption or invisible widget, immediately restate the question as
   numbered text and wait for the answer, and never print tool-call JSON.
2. Arms a watchdog on every `question` tool call. After ten seconds (default,
   `waitMs`) it re-reads the transcript and publishes the same question as a
   visible synthetic message with numbered options and a free-text answer line
   **only if the call is recorded as failed**. A slow widget or a user still
   thinking is never duplicated.
3. Clears the watchdog when the tool completes, and publishes it immediately on
   a tool error. A call aborted before execution never reaches the tool hooks,
   so `session.idle` also scans the transcript for a failed `question` part and
   publishes the same fallback. Duplicate fallbacks for the same question are
   suppressed for 60 seconds.
4. Reformats a leaked tool call: when the model writes its native tool-call
   markup as plain text instead of calling the tool, the question payload is
   extracted from the text and republished as formatted numbered text instead of
   raw JSON.
5. Injects the language-matching rule into every model request and localizes the
   fallback prefix and answer line (Portuguese, English, Spanish or French)
   from the question text, so a failed widget stays in the user's language.

The plugin does not create or cancel widgets and does not modify session state
beyond publishing the fallback. It only enforces delivery.

## Load

Add the directory to `plugins` in `opencode.jsonc`:

```jsonc
{
  "plugins": [
    "../plugins/question-watchdog"
  ]
}
```

Optional object form, with the same defaults:

```jsonc
{
  "plugins": [
    {
      "package": "../plugins/question-watchdog",
      "options": { "waitMs": 10000, "prefix": "Pergunta (widget não exibido)" }
    }
  ]
}
```

Restart the OpenCode service after changing the plugin list.

## Verification

- `python3 -m unittest discover -s tests -p test_question_watchdog.py -v`
- Trigger a `question` call: the widget should appear and no fallback text
  should follow, even if the answer takes longer than `waitMs`.
- To exercise the fallback, force the call to fail and confirm a numbered-text
  message reaches the session.
- Interrupt the call before execution (`Tool execution interrupted`) and
  confirm the numbered text still appears at the next `session.idle`.
- Check the server log for `[question-watchdog]` warnings; a warning means a
  hook could not arm or publish, not that the question was delivered.
