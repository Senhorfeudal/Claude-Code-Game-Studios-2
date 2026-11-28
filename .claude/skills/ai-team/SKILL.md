---
name: ai-team
description: "AI TEAM: split a project into real sector chats at any rigor, let team skills delegate specialist subagents, and consolidate their results through the president into the main chat. Use when the user asks for an AI team, sector chats or a president-led studio run."
argument-hint: "[game|software] [--sectors combat,narrative] [--brief 'text' or @path]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Edit, Bash, AskUserQuestion
model: sonnet
---

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys modes.rigor,modes.automation,engine.name,project.goal`

Resolved above; use as-is. No block → defaults in `.claude/docs/config-resolution.md`
(`modes.rigor: minimal`, `automation: collaborative`), and say the settings were
not read.

## 0. Runtime gate — always first

AI TEAM works at **every** `modes.rigor` value: `minimal`, `standard` and `full`.
Never block for rigor. Use the resolved config as-is; if the helper returned no
block, say once that defaults apply (`modes.rigor: minimal`,
`automation: collaborative`) and continue. Do not change the config yourself.

An empty workspace is valid: no `project.yaml`, no local
`.opencode/config/ai-team-sectors.json` and no design brief. In that case use the
packaged sector map and default settings, say what is missing, and continue with
the questions below. Never tell the user to set `modes.rigor=full` first.

The main chat is the first session opened in this project. Its id comes from
`OPENCODE_SESSION_ID` and is recorded in `production/ai-team/state.json`.
Sector chats are separate, real OpenCode sessions — never simulated conversations.

## 1. Choose the project kind

If the user typed `game` or `software` after the skill name, use it. Otherwise
ask with the question tool:

> Which AI TEAM should run?
> 1. **Game** — sector chats led by the nine `/team-*` skills.
> 2. **Software** — sector chats led by architecture, stories, implementation, quality and release skills.

The question is the last thing in the reply; wait for the answer. A skipped or
dismissed question is not an answer. If an existing `design/game-brief.md` or
`design/software-brief.md` makes the choice clear, name that evidence and still
offer the question so the user can override it.

## 2. Brief and sector list

Read `.opencode/config/ai-team-sectors.json` when it exists; if it does not, use
the packaged copy in the installed studio. It is the source of truth for sector
ids, lead skills, lead agents, keyword rules and the device cap. Use existing
`design/game-brief.md` / `design/software-brief.md` as the brief when present;
otherwise use the user's `--brief` text or ask for a one-line brief. In an empty
workspace, ask instead of assuming goals. Never invent goals the brief does not
contain.

Resolve the runner first: use `.opencode/scripts/ai-team.py` in the current
project when it exists; otherwise use the installed copy
`/etc/opencode/scripts/ai-team.py` (or the packaged studio copy). Call it
`$RUNNER` below. An empty workspace has no local script or sector map, and the
installed runner falls back to the packaged map automatically.

Run the planner (no API calls, no sessions yet). The default is `auto`: it
selects the always-required sector, the default core sector and sectors whose
keywords appear in the brief, then caps the list at **three** sessions. Skipped
sectors are recorded with a reason and are not run.

```bash
python3 $RUNNER plan --kind <game|software> \
  [--sectors auto|<ids>|all] [--max-sectors N] --brief <text or @path>
```

Show the printed sector → skill → lead agent table, the selection reason for
each, and the skipped-sector list. Then ask with the question tool:

> Which sector chats should run?
> 1. **Recommended N** — the sectors above (least load on this device).
> 2. **Choose sectors** — name the ids to include, still capped at N.
> 3. **Run all** — every sector; needs `--max-sectors 9` and uses more memory.

The question is the last thing in the reply; wait for the answer. If the user
picks a different set, re-run `plan` with `--sectors <ids>` before the write
approval. Then ask:

> "May I create these sector sessions and run them? This writes
> `production/ai-team/plan.json`, `state.json`, `brief.md` and one result file
> per selected sector."

Wait for explicit yes. Each selected sector is created with its lead agent,
loaded with the named skill, and told to delegate its specialist passes to
subagents. Sector sessions do not ask questions: they return decisions,
conflicts and open questions to the president. Skipped sectors stay out of the
president's report as out-of-scope, not as failures.

## 3. Run the sector chats

On approval, run:

```bash
python3 $RUNNER run [--pause-seconds 2]
```

The script creates only the planned sessions through `/api/session`, runs each
sector skill with `/api/session/{id}/command`, waits for the session to go idle,
and writes `production/ai-team/results/<sector>.md`. Sectors run sequentially
with a short pause between them to keep memory low on mobile. A failed sector is
recorded as `FAIL`; it does not stop the others.
`python3 $RUNNER status` shows the live table.

Do not claim a sector completed unless its result file exists. If the API is
unavailable, report `NOT ASSESSED` with the exact command; do not fake results.

## 4. President consolidation

Run:

```bash
python3 $RUNNER report
```

Then read `.claude/agents/president.md` in full and perform its pass **inline in
this main chat**. The president reads `plan.json`, `state.json` and every result
file, and returns the consolidated report with Run, Sector results, Decisions
needed, Conflicts, NOT ASSESSED, Next steps and Verdict. Present that report
here. Do not spawn the president as a subagent — it belongs in the chat with the
question widget.

Carry the president's pending questions to the user through the question tool,
with 2-4 options, one-sentence descriptions and `(Recommended)` on the pick.
This happens at **every** rigor mode, independent of `modes.automation`: the
president is the only role that asks the user during an AI TEAM run. After the
user answers, relay the answer back to the team skills already orchestrated —
name the target sector and the exact decision — and ask them to incorporate it.
Do not open a new sector session just to deliver the answer, and never cancel
the president's question because the tier is `minimal`.

Write `production/ai-team/consolidated.md` only after "May I write this to
`production/ai-team/consolidated.md`?" is answered yes.

## 5. Verdict

End with `Verdict: COMPLETE` only when every planned sector has a result and no
decision is open. Use `CONCERNS` when results exist but need user decisions, and
`NOT ASSESSED` when the API, a session or a result file is missing. Never start a
downstream skill from here without a separate approval.

Questions follow `.claude/docs/automation-modes.md`: collaborative asks always,
guided asks only for major decisions, autonomous logs and proceeds; the
always-ask categories always prompt. Without a widget, list the options numbered
and end the turn to wait. Plain text is a fallback, not a parallel announcement.
