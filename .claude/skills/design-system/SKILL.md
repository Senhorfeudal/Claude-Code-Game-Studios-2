---
name: design-system
description: "Autoria de GDD seção por seção para um sistema — percorre cada seção obrigatória, cruza dependências."
argument-hint: "<system-name> [--review full|lean|solo]"
user-invocable: true
allowed-tools: Read, Glob, Grep, Write, Edit, AskUserQuestion, TaskCreate, TaskGet, TaskList, TaskUpdate, Bash(bash "*/.claude/skills/design-system/../../hooks/yaml-helper.sh" resolve_config *), Bash(bash .claude/scripts/registry.sh *), Bash(python3 .claude/scripts/design-system-state.py *), Bash(python3 .claude/scripts/registry-sync.py *)
model: sonnet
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

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys review_mode,automation,workflow,docs.density,system_overrides`

Resolved above — use as-is; `--review` overrides `review_mode`. No block →
defaults in `.claude/docs/config-resolution.md`.

# Design System

**This skill spawns no agents** — not for a section and not for the
CD-GDD-ALIGN sign-off, even when the person asks for a specialist's or "the
creative director's" view: what each specialist checked is in a lens file in
`references/`, and you apply it here. (The agent files exist for other skills.)

When this skill is invoked:

## 1. Parse Arguments & Validate

**Read `references/1-parse-arguments.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## 2. Gather Context (Read Phase)

**Read `references/2-gather-context.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## 3. Create File Skeleton

**Read `references/3-file-skeleton.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## 4. Section-by-Section Design

**Read `references/4-section-design.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

**Record the walk in the authoring state** (it never writes the GDD; it keeps
`production/session-state/design-system-[system-name].json`). Start it once,
with the sections §1 resolved for this system:

```
python3 .claude/scripts/design-system-state.py init --system [system-name] \
  --gdd design/gdd/[system-name].md --tier [resolved tier] \
  --sections "[required section names, comma-separated]"
```

After each section is drafted, and again after it is approved, record it:

```
python3 .claude/scripts/design-system-state.py mark --system [system-name] \
  --section "[Section Name]" --status drafted
python3 .claude/scripts/design-system-state.py mark --system [system-name] \
  --section "[Section Name]" --status approved \
  --decision "[the decision the user approved]" \
  --registry-entry "[a registry candidate the section names]"
```

`--decision`, `--registry-entry` and `--open-question` are optional; each one
appends to the section's list. Approving a section stores the GDD hash it was
approved against, so a later run can tell the file changed afterwards.

## 5. Post-Design Validation

**Read `references/5-post-design.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

**Run the mechanical check before presenting the GDD for approval:**

```
python3 .claude/scripts/gdd-section-check.py --gdd design/gdd/[system-name].md \
  --tier [resolved tier] --strict
```

Fix every ERROR it reports before §5c: re-ask the user when the fix is a design
choice (a missing value, an untestable criterion, a dependency that does not
exist), never invent the answer. Re-run until it is clean. `--json` is for
machine consumption; without `--strict` the checker reports without failing.

**Then sync the entity registry with the GDD:**

```
python3 .claude/scripts/registry-sync.py --gdd design/gdd/[system-name].md --strict
```

Resolve every ERROR before the GDD is approved: an orphan entry is removed or
re-owned, and a value mismatch is fixed in the GDD or in the registry. When the
fix is a cross-document conflict (another GDD disagrees), route it to
`/consistency-check` instead of deciding it here. Review WARNING and INFO rows;
they do not block.

## 6. Specialist Routing

The section steps look at the work through specialists' lenses
(`references/lens-creative-director.md`, `references/lens-systems-designer.md`,
`references/lens-qa-lead.md` and `references/lens-specialists.md`, each read when
its step says); this table picks which roles' lenses a system's Section C uses.
You run the flow and apply each lens yourself.

**Rows here are finer-grained than the nine `Category` values on purpose** — the
right specialist for combat is not the right specialist for pathfinding, and both
are `Gameplay`. Resolve in two steps: take the system's `Category` from
`systems-index.md`, then pick the row within it that matches what the system
actually does. Every category has at least one row, so nothing falls through.

| `Category` | Rows below to choose from |
|---|---|
| `Gameplay` | Combat/damage/health · AI/pathfinding/behavior · Animation/character movement · Character systems · Camera/input/controls |
| `Core` | Foundation/Infrastructure · Camera/input/controls |
| `Persistence` | Foundation/Infrastructure |
| `Economy` | Economy/loot/crafting |
| `Progression` | Progression/XP/skills |
| `UI` | UI systems · Visual effects (when the system is HUD-adjacent VFX) |
| `Audio` | Audio systems |
| `Narrative` | Dialogue/quests/lore |
| `Meta` | Foundation/Infrastructure (analytics, tutorial plumbing) · UI systems (accessibility options screens) |

If two rows fit, use the union of their Primary roles and say why.

| System type | Primary role | Supporting role(s) |
|----------------|---------------|---------------------|
| **Foundation/Infrastructure** (event bus, save/load, scene mgmt, service locator) | `systems-designer` | `gameplay-programmer` (feasibility), `engine-programmer` (engine integration) |
| Combat, damage, health | `game-designer` | `systems-designer` (formulas), `ai-programmer` (enemy AI), `art-director` (hit feedback visual direction, VFX intent) |
| Economy, loot, crafting | `economy-designer` | `systems-designer` (curves), `game-designer` (loops) |
| Progression, XP, skills | `game-designer` | `systems-designer` (curves), `economy-designer` (sinks) |
| Dialogue, quests, lore | `game-designer` | `narrative-director` (story), `writer` (content), `art-director` (character visual profiles, cinematic tone) |
| UI systems (HUD, menus) | `game-designer` | `ux-designer` (flows), `ui-programmer` (feasibility), `art-director` (visual style direction), `technical-artist` (render/shader constraints) |
| Audio systems | `game-designer` | `audio-director` (direction), `sound-designer` (specs) |
| AI, pathfinding, behavior | `game-designer` | `ai-programmer` (implementation), `systems-designer` (scoring) |
| Level/world systems | `game-designer` | `level-designer` (spatial), `world-builder` (lore) |
| Camera, input, controls | `game-designer` | `ux-designer` (feel), `gameplay-programmer` (feasibility) |
| Animation, character movement | `game-designer` | `art-director` (animation style, pose language), `technical-artist` (rig/blend constraints), `gameplay-programmer` (feel) |
| Visual effects, particles, shaders | `game-designer` | `art-director` (VFX visual direction), `technical-artist` (performance budget, shader complexity), `systems-designer` (trigger/state integration) |
| Character systems (stats, archetypes) | `game-designer` | `art-director` (character visual archetype), `narrative-director` (character arc alignment), `systems-designer` (stat formulas) |

**When applying a lens**:
- Look at the system name, concept summary, dependency GDD excerpts and the section
  in hand through that role, and write its view as its own block named by role
- Present the views, and any conflict between them, to the user via `AskUserQuestion`
- The user decides; you write to file

---

## 7. Recovery & Resume

If the session is interrupted (compaction, crash, new session):

**Read the authoring state first.**
`production/session-state/design-system-[system-name].json`, or
`python3 .claude/scripts/design-system-state.py status --system [system-name]`,
records every section's status and the resume point. Then:

1. Read `production/session-state/active.md` — it records the current system and
   which sections are complete
2. Read `design/gdd/[system-name].md` — sections with real content are done;
   sections with `[To be designed]` still need work. Read it by section: find the
   headings with the Grep tool (pattern `^#`, content mode) and Read those
   ranges with offset and limit.
3. Resume from the next incomplete section — no need to re-discuss completed ones

Resume at the state's `current_section`. If `status` reports a **STALE**
approval (the GDD hash changed after that section was approved), say so and
re-review that section before trusting its content.

This is why incremental writing matters: every approved section survives any
disruption, and the state file keeps the GDD hash each approval was made
against.

---

## Collaborative Protocol

**In `collaborative` mode (the default).** For `guided` and `autonomous`
modes, see the per-mode rules in `.claude/docs/automation-modes.md` — the
"Never" lines below describe what collaborative mode requires, not what
applies universally.

This skill follows the collaborative design principle at every step:

1. **Question -> Options -> Decision -> Draft -> Approval** for every section
2. **AskUserQuestion** at every decision point (Explain -> Capture pattern):
   - Phase 2: "Ready to start, or need more context?"
   - Phase 3: "May I create the skeleton?"
   - Phase 4 (each section): Design questions, approach options, draft approval
   - Phase 5: "May I update the entity registry? May I update the systems
     index? What's next?" and "May I delegate `/design-review` to a subagent?":
     §5c never runs `/design-review` inline in the authoring session, because
     the reviewing agent must not inherit this session's design history. It
     offers the subagent delegation instead (fresh context window, same chat) —
     see `.claude/docs/subagent-handoffs.md`.
3. **"May I write to [filepath]?"** before the skeleton and before each section write
4. **Incremental writing**: Each section is written to file immediately after approval
5. **Session state updates**: After every section write
6. **Cross-referencing**: Every section checks existing GDDs for conflicts
7. **Specialist routing**: Complex sections get expert agent input, presented to
   the user for decision — never written silently

**Never** auto-generate the full GDD and present it as a fait accompli.
**Never** write a section without user approval.
**Never** contradict an existing approved GDD without flagging the conflict.
**Always** show where decisions come from (dependency GDDs, pillars, user choices).

## Context Window Awareness

This is a long-running skill. After writing each section, check if the status line
shows context at or above 70%. If so, append this notice to the response:

> **Context is approaching the limit (≥70%).** Your progress is saved — all approved
> sections are written to `design/gdd/[system-name].md`. When you're ready to continue,
> open a fresh Claude Code session and run `/design-system [system-name]` — it will
> detect which sections are complete and resume from the next one.

---

## Recommended Next Steps

- Delegate `/design-review design/gdd/[system-name].md` to a **subagent** (fresh context, same session) to validate the completed GDD independently
- Run `/consistency-check` to verify this GDD's values don't conflict with other GDDs
- Run `/map-systems next` to move to the next highest-priority undesigned system
- Run `/gate-check technical-setup` when all MVP GDDs are authored and reviewed
