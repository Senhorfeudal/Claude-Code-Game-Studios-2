# question-widget

Repo-native question tool for OpenCode V2. It registers an `ask` tool that
creates a **native OpenCode form** — the same widget the built-in `question`
tool renders — and waits for the user's answer. Load it per project or from the
global layer (`$OPENCODE_CONFIG_DIR/opencode.json`).

## Why forms

The server exposes forms as a first-class API
(`/api/session/{sessionID}/form`): `create`, `get`, `reply`, `cancel`. The
built-in question widget is a form with a choice field. Creating the same form
from a plugin tool gives the native, selectable widget without depending on the
app's custom card renderer.

## What it does

1. Registers the `ask` tool with the same `questions` input shape as the
   native tool: `header`, `question`, optional `options`, optional `multiple`.
   OpenCode 2.1.1 does not expose `session.form` to plugins, so the plugin
   calls the server's own HTTP form API with the credentials in its process
   environment (`OPENCODE_SERVER_USERNAME`, `OPENCODE_SERVER_PASSWORD`).
2. Builds form fields from the questions:
   - options → `string` field with `options` and `custom: true` (choice or typed
     answer);
   - `multiple: true` with options → `multiselect` field;
   - no options → plain `string` field.
3. Creates the form in the calling session, then polls it every second until it
   is `answered` or `cancelled`, returning the selected option **labels** to the
   model as readable text.
4. Waits for the answer with **no deadline** by default: the form is cancelled
   only on an error (or an interrupt). Set `timeoutMs` to opt into a limit.
5. Removes the native `question` tool while loaded and injects the rule: use
   only `ask`, never print tool-call JSON or markup as text (plain numbered
   text is the fallback if the widget cannot be used).

## Load

Project only (`.opencode/opencode.jsonc`):

```jsonc
{
  "plugins": [
    "../plugins/question-widget"
  ]
}
```

Optional object form:

```jsonc
{
  "plugins": [
    {
      "package": "../plugins/question-widget",
      "options": { "baseUrl": "http://127.0.0.1:4097" }  // add "timeoutMs" only to cap the wait
    }
  ]
}
```

## Verification

- `node --test plugins/question-widget/index.test.mjs` (payload builders)
- `python3 -m unittest discover -s tests -p test_question_widget.py -v`
- Live form API probe (creates its own session, replies, deletes it):

```sh
PW=$(cat /root/.oc-builtin/server.password)
B=http://127.0.0.1:4097
SID=$(curl -s -u opencode:$PW -X POST $B/api/session -H 'Content-Type: application/json' \
  -d '{"title":"form-probe","location":{"directory":"'"$PWD"'"}}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["data"]["id"])')
curl -s -u opencode:$PW -X POST $B/api/session/$SID/form -H 'Content-Type: application/json' \
  -d '{"title":"Probe","fields":[{"key":"answer","type":"string","options":[{"value":"a","label":"A"}],"custom":true}]}'
curl -s -u opencode:$PW -X DELETE $B/api/session/$SID
```

## Limits

- The app renders the form natively only when the form API is enabled in that
  app build; if it is not, the tool returns the cancel/timeout text.
- One form can be pending per session at a time; a conflict returns a message
  telling the model to restate the question as text.
- Polling runs in the server process with no deadline by default; it is bounded
  only when `timeoutMs` is set (0 or absent = wait indefinitely).
- `baseUrl` defaults to `http://127.0.0.1:4097`; set it when the app server uses
  another port.
