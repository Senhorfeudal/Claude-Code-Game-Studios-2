# AI TEAM — user manual

### What it is

`/ai-team` runs **everything in the main conversation**. It creates no sector
sessions and never calls a `/team-*` skill as a subagent. The `president` loads
at most **two** team skills at a time, inline, and each team skill — itself an
orchestrator — delegates its specialist passes to subagents. Results are written
to `production/ai-team/results/` and consolidated by the president in the same
chat. It works at `minimal`, `standard` and `full`; the template default stays
`minimal`.

`@brainstorm` **was not removed**: the skill, wrapper, command and catalog entry
are all still present. After writing the brief, it now offers `/ai-team` as the
next option — `game --brief @design/game-brief.md` or `software --brief
@design/software-brief.md`.

### Before you start

1. You do not need to change rigor. An empty helper means defaults (`minimal`,
   `collaborative`); a workspace without `project.yaml` is also accepted and
   uses the packaged map.
2. Use an existing brief, `--brief "..."` / `--brief @file.md`, or answer the
   skill's question.
3. Resolve the runner: `.opencode/scripts/ai-team.py` in the project, otherwise
   `/etc/opencode/scripts/ai-team.py`. In the commands below, `$RUNNER` is that
   path and `$PROJECT_ROOT` is the project folder (the one holding
   `project.yaml`). **Always** use
   `python3 "$RUNNER" --root "$PROJECT_ROOT" <command>`: without `--root`, the
   installed copy in `/etc/opencode` would write `production/ai-team/` beside
   the script, outside the project.

### Quick start

```text
/brainstorm a calm fishing game
/ai-team game
/ai-team software --sectors architecture,quality
```

### What happens after the command

1. **Configuration gate.** Defaults are announced once; rigor never blocks and
   the skill does not change the config.
2. **Existing-project detection.** The skill runs `python3 "$RUNNER" --root "$PROJECT_ROOT" detect`.
   If it finds design docs, an active checkpoint, code or a prototype, it asks:
   `Suggest improvements` (recommended) / `Refine a known area` /
   `Document what is built` / `Start a separate project`. Under *Suggest
   improvements*, the skill reads the relevant artifacts, proposes **3-5
   improvements** with evidence and an owning skill, and lets you choose or
   write your own. The choices become `production/ai-team/improvements.md` and
   feed the idea and brief. *Document what is built* hands off to
   `/reverse-document` and stops. *Start a separate project* continues as a new
   project without overwriting existing documents.
3. **Project kind**, if you did not type `game` or `software`: `Game` /
   `Software`.
4. **Description and profile — before planning.** First: "What do you want to
   develop? Describe it in one sentence." Your exact words become `idea` —
   never a summary. Then six questions in the card:
   - **Orientation** — horizontal (many shallow systems), vertical (one deep
     system), or both;
   - **Game type / App type** — small/jam, mid-size, ambitious/live, prototype
     (or internal tool, web app, mobile app, CLI/library);
   - **Genre / Domain** — action, puzzle/strategy, narrative/exploration,
     simulation/sandbox;
   - **Style / UI style** — pixel/retro, stylized 3D, minimal/abstract,
     realistic;
   - **Platform** — browser, mobile, desktop, console;
   - **Engine / Stack** — Web/no engine yet, Godot 4, Unity, Unreal.

   The answers are saved with `python3 "$RUNNER" --root "$PROJECT_ROOT" profile --kind ... --idea
   "your exact words" --orientation <horizontal|vertical|both> --type ...
   --style ... --genre ... --platform ... --engine ...`. If a brief or
   `project.yaml` already answers an item, it appears as `(Recommended)`.
5. **Prototype gate — before any team.** Run:

   ```bash
   python3 "$RUNNER" --root "$PROJECT_ROOT" prototype --kind <game|software> --idea "..."
   ```

   This creates `production/ai-team/prototypes/vN/` and records the state as
   `PENDING`. Now run `/prototype` in the main chat to build the playable
   prototype from the brief/profile. Open it in a real browser (or device) and
   play it. Without a real play session, **do not** claim a verdict.

   After the user has played it, ask with the native `question` widget:

   > The prototype is ready to play. What is the verdict?
   > 1. **PROCEED** — it works and is worth building on. (Recommended)
   > 2. **PIVOT** — change direction; keep what works and fix what does not.
   > 3. **KILL** — abandon this idea; do not start any team batch.

   - **PROCEED:** record `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype-verdict PROCEED` and continue
     to step 6 (work queue). The president starts team batches from the
     approved prototype.
   - **PIVOT:** archive the current prototype under `prototypes/vN/` (never
     delete it), record `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype-verdict PIVOT`, run
     `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype --kind ... --idea "<revised idea>"`
     with the revised idea, build the new prototype and ask the verdict again.
     Repeat until PROCEED or KILL.
   - **KILL:** record `python3 "$RUNNER" --root "$PROJECT_ROOT" prototype-verdict KILL`. Stop the AI TEAM
     here with `NOT ASSESSED`; no team batch is opened.

   Never mark PROCEED without a real play session. Without a browser on this
   device, the smoke check reports `NOT ASSESSED`; do not pretend it passed.
6. **Phase-aware work queue.** Run `python3 "$RUNNER" --root "$PROJECT_ROOT" phase`. It detects the
   phase (`concept`, `systems-design`, `technical-setup`, `pre-production`,
   `production`, `polish` or `release`) and shows the goal, suitable Team
   skills, suitable subagents and what to avoid. You can confirm or change the
   phase. Rule: **Team skill** for a multi-role pipeline with decisions/gates;
   **direct subagent** for bounded single-domain work. Never pass `/team-*` to
   `subagent`, and never replace a multidisciplinary pipeline with a single
   subagent. The full map is in `.opencode/config/ai-team-work-map.json`.
7. **Brief and planning.** The runner appends the profile to the brief, selects
   the needed sectors, applies the cap of three and splits them into batches of
   **two** skills:

   ```bash
   python3 "$RUNNER" --root "$PROJECT_ROOT" plan --kind <game|software> \
     [--sectors auto|<ids>|all] [--max-sectors N] [--batch-size 2] --brief <text or @file>
   ```

8. **Which sectors:** `Recommended N` / `Choose sectors` / `Run all`. Approval
   then writes `plan.json`, `state.json`, `profile.md`, `brief.md` and the
   results.
9. **Batches of two skills.** For each batch shown by `python3 "$RUNNER" --root "$PROJECT_ROOT" status`:
   - `python3 "$RUNNER" --root "$PROJECT_ROOT" batch` prints the two skills'
     instructions and marks the batch `IN_PROGRESS`;
   - load each skill **inline in this chat** with the `skill` tool — never with
     `subagent`. Inside it, specialists are delegated via `subagent`;
   - after each skill's report, ask approval to write
     `production/ai-team/results/<sector>.md`;
   - `python3 "$RUNNER" --root "$PROJECT_ROOT" mark --sector <id> --status COMPLETE --result <path>`.
10. **Questions between batches.** The president asks you at **every** rigor,
    regardless of `automation`, and relays the answer to the next batch, naming
    the sector and decision. No team skill is spawned for this — except when
    **no team-skill keyword matches**: then the president calls the appropriate
    subagent directly (for example `localization-lead`), reads its agent file
    and records the result under the `sa-*` sector. It never invents a
    `/team-*` for that function.
11. **Final report.** `python3 "$RUNNER" --root "$PROJECT_ROOT" report` plus the
    president's pass: Run, Sector results, Decisions needed, Conflicts,
    NOT ASSESSED, Next steps and Verdict. `consolidated.md` is written only
    after another "May I write…?".

### Command options

| Option | Use | Default |
|---|---|---|
| `game` / `software` | Sets the kind without asking | question |
| `detect` | Detects an existing project and its signals | always before the kind |
| `phase` | Shows the detected phase, goal, suitable skills/subagents and what to avoid | always before `plan` |
| `--phase` | Overrides the detected phase in `plan` | detected phase |
| `profile` | Saves description, orientation, type, genre/domain, style, platform and engine/stack | required before `plan` |
| `prototype` | Creates prototype vN and waits for a PROCEED/PIVOT/KILL verdict | required before `plan` |
| `--sectors` | `auto`, `all` or comma-separated IDs | `auto` |
| `--max-sectors` | Sector cap | `3` |
| `--batch-size` | Team skills per batch | `2` |
| `--brief` | Short text or `@file.md` | existing brief |

### Sector map

| Kind | Available sectors | Skill per sector |
|---|---|---|
| **Game** | `combat`, `narrative`, `ui`, `audio`, `level`, `live-ops`, `qa`, `polish`, `release` | matching `/team-*` |
| **Software** | `architecture`, `stories`, `implementation`, `quality`, `release` | `/create-architecture`, `/create-stories`, `/dev-story`, `/qa-plan`, `/release-checklist` |

Full map, keywords and rules: `.opencode/config/ai-team-sectors.json`.

### Phase-aware work queue

| Phase | Goal | Team skills | Typical subagents | Avoid |
|---|---|---|---|---|
| `concept` | Decide what the project is | `team-narrative`, `team-ui` | `game-designer`, `writer`, `ux-designer` | release, live-ops, polish |
| `systems-design` | Decompose into systems and GDDs | `team-combat`, `team-narrative`, `team-level` | `systems-designer`, `economy-designer` | release, live-ops |
| `technical-setup` | Pin engine and architecture | `team-ui` | `technical-director`, `lead-programmer`, `devops-engineer` | live-ops, polish |
| `pre-production` | Prepare the first slice | `team-ui`, `team-level`, `team-audio`, `team-narrative` | `art-director`, `audio-director`, `accessibility-specialist` | release, live-ops |
| `production` | Implement in build order | `team-combat`, `team-ui`, `team-audio`, `team-level`, `team-qa` | `gameplay-programmer`, `ai-programmer`, `localization-lead` | release, live-ops |
| `polish` | Profile, harden, close QA | `team-polish`, `team-ui`, `team-audio`, `team-qa` | `performance-analyst`, `security-engineer` | narrative, level |
| `release` | Certify, publish, launch | `team-release`, `team-qa`, `team-live-ops` | `release-manager`, `devops-engineer`, `analytics-engineer` | combat, level |

Source: `.opencode/config/ai-team-work-map.json`. A `PHASE-WARN` in `plan`
means the chosen skill belongs to another phase; the president asks before
running it.

### Files created

```text
production/ai-team/
├── plan.json            # run id, kind, rigor, sectors and batches
├── state.json           # batch and per-sector status
├── brief.md             # brief used in the run (with the profile appended)
├── profile.md/json      # description, orientation, type, genre/domain, style, platform, engine/stack
├── improvements.md      # improvements chosen on an existing project
├── results/<sector>.md  # one per executed sector
└── consolidated.md      # optional, after approval
```

### Verdicts and problems

- `COMPLETE` — every planned sector has a result and no decision is open.
- `CONCERNS` — there are results, but decisions are pending.
- `NOT ASSESSED` — a tool, team skill or file was missing.

| Symptom | Action |
|---|---|
| `@brainstorm` does not appear | It exists; use `/brainstorm` or check your client's skill list |
| Empty helper / no `project.yaml` | Defaults apply; the packaged map is used |
| No question appeared | Restate it as numbered text and wait |
| A sector failed | It stays `FAIL`; the others continue; the president marks NOT ASSESSED |
| Heavy run | Reduce `--max-sectors 2`; batches are already capped at 2 |
