---
name: cleartmp
description: "Limpa permanentemente todo o conteúdo do diretório scratch do OpenCode /tmp/opencode após duas confirmações explícitas. O diretório em si é mantido; nenhum caminho é aceito e nada fora desse diretório é tocado."
argument-hint: "(no arguments)"
user-invocable: true
allowed-tools: Read, Glob, AskUserQuestion, Bash(bash "*/.claude/scripts/cleartmp.sh" *)
model: haiku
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

# Clear tmp — scoped, irreversible scratch cleanup

This skill deletes **every item inside** the OpenCode scratch directory
`/tmp/opencode` (or its case variant `/tmp/OpenCode` when that is the directory
present on the device). The directory itself is kept so the next run can use it.
Deletion is permanent: no trash, no undo, no backup. It cannot be auto-run.

## Scope lock

- The only delete command is `bash .claude/scripts/cleartmp.sh delete --confirm CLEAR`.
  It accepts **no path, no glob and no target**. Never issue `rm`, `find -delete`
  or any other deletion command yourself.
- The helper resolves the scratch root itself and refuses anything that is not
  `/tmp/opencode` or `/tmp/OpenCode`, a symlink root, or a missing root. If it
  prints `REFUSED`, stop and report that line verbatim.
- Follow `.claude/docs/automation-modes.md` for question delivery: call the
  question tool directly, with no reasoning or draft text before the call, and
  put the context in the question and option descriptions. Both confirmations
  are mandatory in every `modes.automation` mode.
- A skipped or dismissed question is not an answer: re-ask once through the
  widget, then use the plain-text fallback in
  `.claude/docs/automation-modes.md`. Only a real answer proceeds.

## Phase 1 — Show what will be removed

Run:

```bash
bash .claude/scripts/cleartmp.sh list
```

Present the output as a short table: scratch root, total size, item count, then
each top-level item with its size, largest first. Do not reinterpret the
numbers. If `TMP_ITEMS` is `0`, stop with `COMPLETE — nothing deleted`.

## Phase 2 — First confirmation

Call the question tool immediately after the table:

- Question: "Permanently delete all N items in <TMP_ROOT>? This cannot be undone."
- Options: **Clear all** (description: remove every listed item and keep the
  empty directory) and **Cancel** (description: stop with no deletion)

`Cancel` ends the skill with `COMPLETE — nothing deleted`.

## Phase 3 — Type the confirmation word

Show the item count once more and one plain line: this is permanent and cannot
be undone. Call the question tool a second time:

- Question: "Type `CLEAR` exactly to confirm. Anything else cancels."
- Options: **Cancel** (description: keep every item), **Show the list again**
  (description: return to Phase 1)

The typed free-text answer must equal `CLEAR` exactly. A wrong or missing answer
cancels the deletion — do not re-ask it in a loop.

## Phase 4 — Delete

Run exactly one deletion:

```bash
bash .claude/scripts/cleartmp.sh delete --confirm CLEAR
```

Report the helper's line verbatim. Never claim a deletion unless the helper
printed `DELETED`. Never run a second deletion in the same invocation.

**Verdict:** `DELETED — N items removed permanently` after success,
`COMPLETE — nothing deleted` when the user cancels or the directory is empty, or
`REFUSED — <reason>` when the helper refuses. If the helper cannot run, report
`NOT ASSESSED` with the exact command to run.

---

## Next step

After the verdict, offer `/next-step` for what to do next.
