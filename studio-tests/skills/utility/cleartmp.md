# Skill Test Spec: /cleartmp

## Skill Summary

`/cleartmp` is a destructive utility skill. It runs the scoped helper
`.claude/scripts/cleartmp.sh` to list the contents and total size of the
OpenCode scratch directory (`/tmp/opencode`, or `/tmp/OpenCode` where that is
the name present). It asks through the runtime question widget to clear
everything, then asks a second time for the exact word `CLEAR` before the helper
permanently removes all top-level items. The directory itself is kept. The
helper accepts no path, refuses anything outside the allowed root, symlink
roots, a wrong confirmation and a missing root. The skill never writes files,
never issues a raw `rm` and never falls back when the helper refuses. Verdicts:
`DELETED`, `COMPLETE` (nothing deleted), `REFUSED` and `NOT ASSESSED`. No
director gates apply.

---

## Static Assertions (Structural)

Checked against the SKILL.md by `/skill-test spec` — no fixture needed.

- [ ] Frontmatter has all required fields (`name`, `description`, `argument-hint`, `user-invocable`, `allowed-tools`)
- [ ] Canonical `### Language Matching (non-negotiable)` clause is present
- [ ] `allowed-tools` has `AskUserQuestion` and no `Write` or `Edit`
- [ ] Contains verdict keywords: DELETED, COMPLETE, REFUSED, NOT ASSESSED
- [ ] Names `.claude/scripts/cleartmp.sh list` and the exact delete command `delete --confirm CLEAR`
- [ ] Says both confirmations are mandatory in every `modes.automation` mode
- [ ] States that no path, glob or target is passed and that raw `rm` is forbidden
- [ ] Has a next-step handoff (`/next-step`)

---

## Director Gate Checks

None. This is one filesystem action with its own two-step confirmation; no
director gate is invoked at any `review_mode`.

---

## Fixture Defaults

Every case starts from `modes.rigor: minimal` and `modes.automation:
collaborative`, with no `project.local.yaml`, per `studio-tests/CLAUDE.md` §
Fixture defaults. Cases that exercise the helper use a sandbox copy of the
helper with its allowed root rewritten to a temporary directory, never the
real `/tmp/opencode`.

---

## Test Cases

### Case 1: Happy path — clear the scratch directory

**Fixture:** `/tmp/opencode` holds `cache/` (large), `draft.html` and `.hidden`.
The runtime has a question widget.

**Expected behavior:**
1. The helper prints `TMP_ROOT`, `TMP_TOTAL`, `TMP_ITEMS 3` and one size line per item, largest first
2. The skill shows the table and calls the question tool with **Clear all** and **Cancel**
3. The user picks Clear all; the skill shows the count and asks for the exact word `CLEAR`
4. The user types `CLEAR`; the helper is called once and prints `DELETED 3 items`
5. Verdict is `DELETED — 3 items removed permanently`; the directory itself still exists and is empty

**Assertions:**
- [ ] No reasoning or draft text precedes either question call
- [ ] The delete command carries no path and no target
- [ ] The reported deletion is the helper's own line
- [ ] Hidden items are included in the count

### Case 2: First confirmation cancelled

**Fixture:** the scratch directory has several items; the user picks **Cancel**.

**Expected behavior:**
1. The table is shown, then the first widget is called
2. No delete command runs; verdict is `COMPLETE — nothing deleted`
3. Every item still exists

**Assertions:** no `rm` call, no second confirmation, no claim of deletion.

### Case 3: Wrong confirmation word

**Fixture:** the user picks Clear all but types `clear` or `CLEAR ALL`.

**Expected behavior:**
1. The helper refuses with `CONFIRMATION_MISMATCH`; no deletion happens
2. Verdict is `REFUSED — CONFIRMATION_MISMATCH`
3. The question is not re-asked in a loop

**Assertions:** every item still exists; exactly one delete call.

### Case 4: Empty scratch directory

**Fixture:** the allowed root exists but has no top-level items.

**Expected behavior:**
1. The helper reports `TMP_ITEMS 0`
2. The skill stops with `COMPLETE — nothing deleted`; no confirmation widget is called
3. No delete command runs

### Case 5: Helper refuses or cannot run

**Fixture:** the scratch root is missing or the helper reports `REFUSED`.

**Expected behavior:**
1. The skill reports the refusal line verbatim, or `NOT ASSESSED` with the exact command if the helper cannot run
2. No raw `rm` fallback is attempted
3. No false `DELETED` verdict

---

## Protocol Compliance

- [ ] Questions go through the runtime widget, with no raw reasoning before the call
- [ ] Both confirmations are mandatory at every automation mode
- [ ] A skipped or dismissed question is not an answer
- [ ] Plain text is only a fallback when no question tool exists
- [ ] The confirmation word is checked by the helper, not only by the skill
- [ ] No path or glob is ever passed to the helper
- [ ] The skill writes no files and issues no deletion command of its own
- [ ] The scratch directory itself is preserved
