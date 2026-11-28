---
name: ai-team
description: "AI TEAM: split a full-rigor project into real sector chats, let team skills delegate specialist subagents, and consolidate their results through the president into the main chat. Use when the user asks for an AI team, sector chats or a president-led studio run."
argument-hint: "[game|software] [--sectors combat,narrative] [--brief 'text' or @path]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Edit, Bash, AskUserQuestion
model: sonnet
---

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys modes.rigor,modes.automation,engine.name,project.goal`

Resolved above; use as-is. No block → defaults in `.claude/docs/config-resolution.md`
(`modes.rigor: minimal`, `automation: collaborative`), and say the settings were
not read.

## 0. Full-rigor gate — always first

AI TEAM is available **only when `modes.rigor=full`**. Check the resolved
config before asking anything else. If `modes.rigor` is missing or not `full`, stop and
say: "AI TEAM requires `modes.rigor=full`. Run `/project-settings modes.rigor=full`
and invoke `/ai-team` again." Do not offer a lighter variant and do not change
the config yourself in this skill.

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

Read `.opencode/config/ai-team-sectors.json`. It is the source of truth for
sector ids, lead skills, lead agents, keyword rules and the device cap. Use
existing `design/game-brief.md` / `design/software-brief.md` as the brief when
present; otherwise use the user's `--brief` text or ask for a one-line brief.
Never invent goals the brief does not contain.

Run the planner (no API calls, no sessions yet). The default is `auto`: it
selects the always-required sector, the default core sector and sectors whose
keywords appear in the brief, then caps the list at **three** sessions. Skipped
sectors are recorded with a reason and are not run.

```bash
python3 .opencode/scripts/ai-team.py plan --kind <game|software> \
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
python3 .opencode/scripts/ai-team.py run [--pause-seconds 2]
```

The script creates only the planned sessions through `/api/session`, runs each
sector skill with `/api/session/{id}/command`, waits for the session to go idle,
and writes `production/ai-team/results/<sector>.md`. Sectors run sequentially
with a short pause between them to keep memory low on mobile. A failed sector is
recorded as `FAIL`; it does not stop the others.
`python3 .opencode/scripts/ai-team.py status` shows the live table.

Do not claim a sector completed unless its result file exists. If the API is
unavailable, report `NOT ASSESSED` with the exact command; do not fake results.

## 4. President consolidation

Run:

```bash
python3 .opencode/scripts/ai-team.py report
```

Then read `.claude/agents/president.md` in full and perform its pass **inline in
this main chat**. The president reads `plan.json`, `state.json` and every result
file, and returns the consolidated report with Run, Sector results, Decisions
needed, Conflicts, NOT ASSESSED, Next steps and Verdict. Present that report
here. Do not spawn the president as a subagent — it belongs in the chat with the
question widget.

Carry the president's pending questions to the user through the question tool,
with 2-4 options, one-sentence descriptions and `(Recommended)` on the pick.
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
