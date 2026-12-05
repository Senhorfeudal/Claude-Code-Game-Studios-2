<p align="center">
  <h1 align="center">Senhorfeudal Game Studios</h1>
  <p align="center"><strong>Port para OpenCode V2</strong></p>
  <p align="center">
    Describe a game — or an app/tool. OpenCode asks which one first, writes a
    one-page brief, and routes to the right agents and skills.
    <br />
    Then you change it, grow it and finish it, one step at a time.
    <br />
    <small>The original Claude Code template is kept for compatibility in <code>.claude/</code>.</small>
  </p>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
  <a href="https://opencode.ai/docs"><img src="https://img.shields.io/badge/port-OpenCode%20V2-7C3AED" alt="Port for OpenCode V2"></a>
  <a href="https://code.claude.com/docs"><img src="https://img.shields.io/badge/built%20for-Claude%20Code-f5f5f5?logo=anthropic" alt="Original template: Claude Code"></a>
</p>

> **Current state — 2026-11-29:** 91 agents (90 specialists + `president`), 83 skills
> and 83 commands. All agents carry the same anti-error contract. Only keyless
> providers are configured, so no API key, signup or card is needed. Verification:
> **181 Python tests OK** (skips depend on the device) and `verify-port.py` **4 PASS / 0 FAIL** without a server (API checks are `NOT ASSESSED`).
> The Web/Android smoke check is **`NOT ASSESSED`** on this device because no
> browser is installed. Current release: **v1.6.0** (2026-11-29).

---

## OpenCode V2 port

This repository is the OpenCode V2 port of Senhorfeudal Game Studios.
`AGENTS.md` replaces the root instruction file; `.opencode/skills/` and
`.opencode/commands/` expose all 83 skills as skills and slash commands;
`.opencode/agents/` exposes all 91 agents as subagents (52 game + 38 software +
`president`). Three plugins load in the server: `.opencode/plugins/ccgs-bridge/`
bridges the bash validators, `plugins/question-watchdog/` keeps questions
deliverable on mobile, and `plugins/keyless-no-tools/` adapts keyless providers
that reject tools or rate-limit anonymous traffic.

The native `/etc/opencode/` layer has higher precedence outside this repo. After
editing agents, skills, commands or plugins, regenerate and mirror it with:

```bash
python3 .opencode/scripts/generate-opencode-layer.py
python3 .opencode/scripts/sync-system-layer.py
```

`sync-system-layer.py` mirrors the layer into **two** destinations:
`/etc/opencode` and the app's native config
(`/root/.oc-opencode2/config/opencode`, configurable with `OPENCODE_RUNTIME_DIR`).
This prevents a session started from the app from seeing an older copy (for
example a stale copy with 80 skills/89 agents instead of the current 83/91). The app's own `opencode.json` —
MCP servers, permissions and providers — is never overwritten.

See `.opencode/OPENCODE-PORT.md` for the tool-name mapping, keyless lanes and
known gaps, and [docs/OPENCODE-PORT-REPORT.md](docs/OPENCODE-PORT-REPORT.md)
for the full change list and test evidence. The same layer is also installed in
`$OPENCODE_CONFIG_DIR`, so it works in every project. The original Claude Code
template files remain in `.claude/` and `CLAUDE.md` for compatibility.

### User language

Every agent and skill detects the language of the user's current message and
uses it for **all** replies, explanations, reports, questions, options, option
descriptions and approval asks ("May I write to [path]?"). Code, commands,
paths, agent/skill IDs, engine/API names and verdict keywords (`PROCEED`,
`PIVOT`, `KILL`, `COMPLETE`, `NOT ASSESSED`) stay unchanged — only the
surrounding prose is translated. In mixed-language messages, the language used
for requests and decisions wins; with no signal, the default is Portuguese.
The language is kept for the run and switched when the user switches. This adds
to the question-card rule and never weakens it. `question-watchdog` also
localizes its fallback text (pt/en/es/fr) when the card is not shown.

---

## Games and software in one studio

`/brainstorm` now begins by asking whether the project is a **game** or an
**app/tool**. Games keep 52 specialists (including
`web-android-specialist` for browser/Android targets) and the game
design/prototype skills. The software branch selects one of 38 original `sw-*`
roles and routes to generic skills such as `create-stories`,
`create-architecture`, `code-review`, `test-setup`, `security-audit` and
`release-checklist`. For browser or Android work, `web-android-specialist`
owns the runtime/platform decision; `engine-programmer` keeps engine-agnostic
core systems.

The 38 roles are original prompts derived from the curated table in
`flatlogic/awesome-ai-software-development-agents`. That repository contains no
executable agents; its three source files are preserved verbatim under
`docs/third-party/flatlogic-awesome-ai-software-development-agents/` and the
catalog is in `docs/software-agents.md` / `docs/software-agents.json`. To
regenerate both this repository and the mobile app's embedded agents, run
`python3 tools/import_flatlogic_agents.py`.

---

## Make me a game

Open OpenCode in a copy of this repository and say what you want (Claude Code
users can run the same command — see `CLAUDE.md`):

```
/prototype a fishing game where the rare fish only bite at dusk
```

1. **A few questions.** One round, picked from the genre: the choices that
   shape the game, how it should feel, how it looks, how hard it is, the goal.
   Each has a usual answer, so "you pick" works. A vague idea ("a racing game")
   gets two or three one-line pitches to choose from first.
2. **A one-page brief.** `design/game-brief.md`: your words kept as you typed
   them, the look, the first minute, the challenge, the features and what is
   left for later. You read it and say Build it, or change something first.
3. **A first build.** A browser game in `prototypes/<name>/` that opens with a
   double-click: every figure drawn, no emoji art, no copy of another game, and
   not trivially easy. Your session builds it at its own effort ("build it at
   medium" is cheaper and thinner).
4. **Checked before you get it.** A few scripted key presses in a headless
   browser show it opens with no errors and responds; text that is too small,
   overlapping or off screen and screens that freeze are fixed in one round; and
   every line of the brief is marked built, missing or broken from the
   screenshots and the code, or not assessed when it could not be checked. Your
   play is the real test: the handover card says what passed, what is still broken
   and what was guessed, and ends "Not yet played by a person". On this port,
   `.opencode/scripts/smoke-web-android.py` performs a lighter headless
   capability check and reports `NOT ASSESSED` when no browser is installed.

Then it is yours to play. After that:

- **Change it by asking.** Each change is checked against what you said to
  keep and to avoid, and each one you accept is a checkpoint you can go back
  to. Ask to tune it and it gains a tweak panel with a slider for every value.
- **Share it.** A clean copy without the panel and the working files, ready
  for itch.io or a link.
- **Grow it.** When you like it, it becomes a real web project (Vite and
  TypeScript, its values in data files, tests and a build), and you add to it
  one feature a sitting: say the next feature, and it is built, checked and
  committed. After every feature the same seeded run is played again and any
  change is shown to you. Stories (`/create-stories`, `/dev-story`,
  `/story-done`) only when you ask for them.
- **Finish it.** `/cut` proposes what to cut and a polish list, and a date
  when the game is to sell.

Already have a browser game? `/prototype --from <path>` brings a copy in as it
is, so it can be changed and grown the same way.

## What it has been shown to do

- **The first build.** In a blind comparison on three game ideas, the brief
  made from its questions was picked over a hand-written brief all three
  times. All six games built from the two kinds of brief were ones the tester
  said they would build on, so on the games themselves the two kinds of brief
  tied.
- **Growing.** One game was grown from its first build through six stories
  into a game the tester would keep building. That is one game, not yet a
  pattern.
- **Not yet shown:** the engine route (Godot, Unity, Unreal) and deepening one
  system with a design document. Both are built and pass the framework's own
  checks, but neither has had a test like the two above.

The games themselves are deliberately **not** shipped here: this is a template
you clone to start your own project, and somebody else's game in your repo is
clutter, not evidence.

---

## Table of Contents

- [Getting Started](#getting-started)
- [Engines](#engines)
- [Configuration](#configuration)
- [Upgrading](#upgrading)
- [Verifying and publishing](#verifying-and-publishing)
- [Project Structure](#project-structure)
- [Hooks, Permissions and Rules](#hooks-permissions-and-rules)
- [Studio Mode](#studio-mode)
- [AI TEAM — user manual](#ai-team--user-manual)
- [Design Philosophy](#design-philosophy)
- [Customization](#customization)
- [Platform Support](#platform-support)
- [Community](#community)
- [Credits](#credits)
- [License](#license)

---

## Getting Started

### Prerequisites

- [Git](https://git-scm.com/)
- [OpenCode](https://opencode.ai/docs/) — primary runtime for this port (`opencode`; some installs use `opencode2`). This installation uses only keyless lanes, so no API key is required.
- [Claude Code](https://code.claude.com/docs/en/setup) — optional, for the original template flow (`npm install -g @anthropic-ai/claude-code` on Node.js 22+)
- [Python 3](https://www.python.org/) — reads `project.yaml` for every skill and hook; without it every setting silently falls back to its default
- Bash — runs every hook; built into macOS and Linux, and on Windows it comes with [Git for Windows](https://git-scm.com/downloads/win). Without it on Windows the hooks skip themselves, and session start says their checks are off
- **Chrome, Edge or Chromium** — `/prototype` plays and screenshots each game in it; without one, those checks say they were not assessed. The same is true for `smoke-web-android.py`.
- **Recommended**: [Node.js](https://nodejs.org/) (to grow a game into a web project, for a 3D game's three.js, and for the web engine's build and tests), [jq](https://jqlang.github.io/jq/) (for hook validation) and [GitHub CLI](https://cli.github.com/) (`gh auth login`, then `gh auth setup-git`) for authentication without pasting tokens in chat.

Hooks fail gracefully if optional tools are missing — you just lose validation — with one deliberate exception: a commit that stages data JSON is blocked when there is no Python to validate it.

### Setup

1. **Clone or use as template**:
   ```bash
   git clone https://github.com/Senhorfeudal/Claude-Code-Game-Studios-2.git my-game
   cd my-game
   ```

2. **Open OpenCode in the project's root folder** (the one holding `AGENTS.md`,
   `CLAUDE.md` and `project.yaml`) and start a session:
   ```bash
   opencode
   ```
   Claude Code users can keep using `claude`; both runtimes are supported.
   Starting in a subfolder such as `src/` skips the project's hooks, deny rules
   and ask-first permission mode. On a device with a native OpenCode layer in
   `/etc/opencode`, those files win outside this repo; keep them in sync with
   `python3 .opencode/scripts/sync-system-layer.py`.

3. **Type `/prototype` and your idea**, or **run `/start`**, which asks where
   you are (make me a game, an idea or none yet, clear design, existing work)
   and guides you to the right workflow. No assumptions.

   Other ways in:
   - `/next-step` — names the one next step wherever you are
   - `/brainstorm` — explore game ideas from scratch
   - `/setup-engine godot 4.7` — configure an engine if you already know you want one
   - `/project-stage-detect` — analyze an existing project

## Engines

| Engine | `engine.name` | Code root | Notes |
|--------|---------------|-----------|-------|
| **Web** | `Web` | `src/` | The default for a new project. A one-shot needs no engine at all; a grown game is a web project. `/setup-engine web` offers a starter: nothing extra, three.js, Phaser or PixiJS |
| **Godot 4** | `Godot` | `src/` | GDScript, C# or GDExtension |
| **Unity** | `Unity` | `Assets/` | Unity compiles only `Assets/` and `Packages/` |
| **Unreal Engine 5** | `Unreal` | `Source/<Module>/` | C++ and Blueprints |

`/setup-engine` pins the engine version and writes its reference docs
(`docs/engine-reference/<engine>/`). With no engine set, `/prototype` builds
in the browser first; you pick an engine after you have played the game. Each
engine's folders and default commands come from one table,
`.claude/engines/engines.tsv`. If your code or tests live somewhere else, set
`engine.code_root` or `engine.test_root` in `project.yaml`.

## Configuration

`project.yaml` at the repo root is the single source of truth for how the
studio behaves on your project — engine, naming conventions, and a `modes`
block that controls how much process every skill enforces. `/start` writes it
for you; you rarely need to hand-edit it.

The one question that matters most is **`modes.rigor`** — `minimal`, `standard`,
or `full`. It's a single front door over six separate knobs (`workflow` —
which GDD sections are required, `docs.density`, `qa.level`,
`story_granularity`, `review_mode` — how many director agents review your work,
and `team.size`), so `/start` asks it once instead of six times:

- **`minimal`** (default) — the light path. No GDDs required, terse docs, minimal QA evidence, solo review. `/prototype` (questions, a brief, a first build) → play and change it → grow it on PROCEED → one feature a sitting: name it, and it is built, checked and committed. Stories (`/create-stories` → `/dev-story` ↔ `/story-done`) only when you ask.
- **`standard`** — 5 required GDD sections, balanced doc depth, standard QA evidence, lean review.
- **`full`** — all 8 GDD sections, thorough docs, full QA evidence on every story type, full director review.

`minimal` is the default because the heavier tier costs more to reach working
code without producing a better result, and gives nothing back when someone new
picks the project up. Raise it in one `/project-settings` call when your project grows
— `/next-step` and `/gate-check` will suggest it when they see the signs.

Two escape hatches keep one setting from being a blunt instrument.
**`system_overrides`** holds a single system to a higher standard than the rest
of the project — your combat system gets the full treatment while everything
else stays light. **`testing.strict`** sets, per test type (logic, integration,
visual, UI, config), whether missing evidence blocks a story or merely warns.

Any of the six underlying knobs can still be set individually if you want a mix
(e.g. `workflow: full` with `docs.density: terse` — comprehensive but compact).
Two of them — `review_mode` (`full` / `lean` / `solo`) and `team.size` — are
also **personal**: rigor sets the team-wide default, but you can override them
per-developer in a gitignored `project.local.yaml` without touching the shared
config. `modes.automation` (how often the AI pauses to ask before it acts) sits
outside rigor and is likewise personally overridable. `project.goal` (a jam
game, a hobby, a game to sell, and so on) is what you want from the game;
`/start` guesses it, and `/cut` reads it.

View or change any setting with the `/project-settings` skill:

```
/project-settings                              # view effective config
/project-settings modes.review_mode            # view one setting
/project-settings modes.rigor=full             # write to project.yaml (team-wide)
/project-settings --local modes.review_mode=solo   # write to project.local.yaml (just you)
```

Full schema and per-setting behavior: `.claude/docs/effects-map.md`.

## Upgrading

Already using an older version of this template? See [UPGRADING.md](UPGRADING.md)
for step-by-step migration instructions, a breakdown of what changed between
versions, and which files are safe to overwrite vs. which need a manual merge.

## Verifying and publishing

```bash
# Regenerate the project layer and mirror it into the native system layer
python3 .opencode/scripts/generate-opencode-layer.py
python3 .opencode/scripts/sync-system-layer.py

# Files + discovery API + skill activation
python3 .opencode/scripts/verify-port.py

# Headless WebGL/WebGPU/touch smoke (NOT ASSESSED without a browser)
python3 .opencode/scripts/smoke-web-android.py

# Python suite (paths are overridable with OPENCODE_* variables)
python3 -m unittest discover -s tests -p 'test_*.py'
```

The API check needs the running service: set `OPENCODE_BASE_URL`,
`OPENCODE_SERVER_USERNAME` and `OPENCODE_SERVER_PASSWORD`. Tests accept
`OPENCODE_RUNTIME_CONFIG`, `OPENCODE_SYSTEM_DIR` and `OPENCODE_SYSTEM_CONFIG`.

Publish with the GitHub CLI — `gh auth login` and `gh auth setup-git`, then a
normal `git push`. In headless use, `GITHUB_TOKEN=<token>
.opencode/scripts/git-push-with-token.sh main` avoids storing the token in git
config. Never paste tokens into chat, issues or repository files.

## Project Structure

```
CLAUDE.md                           # Master configuration
project.yaml                        # Project settings: engine, modes, goal
.claude/
  settings.json                     # Hooks, permissions, safety rules
  agents/                           # 91 agent definitions (90 specialists + president)
  skills/                           # 83 SKILL.md files: 80 current skills + 3 legacy aliases
                                    #   (changelog, help, settings)
  hooks/                            # 18 scripts (bash) — 15 hook commands across 8 events, two
                                    #   helpers they source (yaml-helper.sh, update-check.sh),
                                    #   and one opt-in diagnostic you wire yourself
  scripts/                          # Helper scripts the skills and hooks run; each .sh has --help
  rules/                            # 14 path-scoped coding standards
  genres/                           # Genre sheets and look guidance /prototype asks and
                                    #   builds from
  engines/                          # The engine table (engines.tsv) and the web starter
  statusline.sh                     # Status line script (context%, model, stage, epic breadcrumb)
  docs/
    workflow-catalog.yaml           # 7-phase pipeline definition (read by /next-step)
    templates/                      # 63 top-level document templates; 75 files in total
                                    #   (8 per-section guides + 4 scaffold/config files)
prototypes/                         # One-shots, one folder each (isolated from src/)
references/                         # Optional: images and sounds you like, for /prototype
src/                                # Game source code (Godot, Web). The code root is
                                    #   ENGINE-SPECIFIC: Unity compiles only
                                    #   Assets/, Unreal builds from Source/<Module>/
assets/                             # Art, audio, VFX, shaders, data files
design/                             # The game brief, GDDs, narrative docs, level designs
docs/                               # Technical documentation, ADRs, engine references
tests/                              # Test suites (unit, integration, performance, playtest)
tools/                              # Build and pipeline tools
production/                         # Sprint plans, milestones, release tracking
studio-tests/                       # QA for the skills and agents themselves — see below
```

OpenCode-specific files:

```text
AGENTS.md                           # Root instructions for OpenCode
.opencode/
  OPENCODE-PORT.md                  # Mapping, keyless lanes, verification and gaps
  skills/ commands/ agents/         # 81 / 81 / 91 generated wrappers and subagents
  plugins/ccgs-bridge/              # Forwards bash validators to tool hooks
  scripts/
    generate-opencode-layer.py      # Regenerates the project layer
    sync-system-layer.py            # Mirrors the repo into /etc/opencode
    verify-port.py                  # Files + API + skill-activation checks
    smoke-web-android.py            # Headless browser capability check
    git-push-with-token.sh          # Headless push using GITHUB_TOKEN
  templates/error-prevention.md     # Canonical anti-error contract
plugins/
  question-watchdog/                # Question fallback when `oc-ui_show` fails
  keyless-no-tools/                 # Keyless provider adaptation
tests/test_error_prevention.py      # Guardrails across all layers
tests/test_keyless_providers.py     # Provider/plugin credential hygiene
```

### Testing your customizations

Senhorfeudal Game Studios is a template you are meant to edit. `studio-tests/` is how
you check that an edited or newly written skill still holds up — a catalog of all
83 skills and 91 agents, per-category quality rubrics, behavioral specs, and
templates for writing specs of your own.

```
/skill-test static [name]     # structural linter — 7 compliance checks
/skill-test category [name]   # category-specific quality rubric
/skill-test spec [name]       # behavioral spec assertions
/skill-test audit             # coverage report across skills and agents
/skill-improve [name]         # test-fix-retest loop; keeps or reverts on score change
```

It tests the *framework*, never your game — game tests live in `tests/`.

## Hooks, Permissions and Rules

**Hooks** run automatically on every session:

| Hook | Trigger | What It Does |
|------|---------|--------------|
| `validate-commit.sh` | PreToolUse (Bash, PowerShell) | Checks for hardcoded values, TODO format, JSON validity, design doc sections — exits early if the command is not `git commit` |
| `validate-push.sh` | PreToolUse (Bash, PowerShell) | Warns on pushes to protected branches, and on `git tag`, `git merge`, `gh release`, `butler push` and `steamcmd +run_app_build` — exits early for any other command |
| `validate-read.sh` | PreToolUse (Read) | Refuses a whole-file read of a design doc over 40 KB and answers with its headings, so the retry reads one section (`features.read_guard`) |
| `validate-write.sh` | PreToolUse (Write/Edit) | Warns, never blocks, when a write would break a rule the skills state: a file they never overwrite, the config guard, the prototype boundary, a localization freeze |
| `validate-registry.sh` | PreToolUse (Write/Edit) | Warns when a write to the entity or TR-ID registry would delete or renumber an entry, or set a status its header does not list |
| `validate-assets.sh` | PostToolUse (Write/Edit) | Checks data-file JSON under `assets/`, `Assets/` or `Content/`, and asset naming in Godot's `assets/` only — exits early if the file is under none of them |
| `session-start.sh` | Session open | Shows current branch and recent commits for orientation |
| `detect-gaps.sh` | Session open | Detects fresh projects (suggests `/start`) and missing design docs when code or prototypes exist |
| `pre-compact.sh` | Before compaction | Logs the compaction (its output does not reach Claude — `session-start.sh` restores context afterwards) |
| `notify.sh` | Permission prompt, or idle about a minute | Shows Windows toast notification via PowerShell |
| `session-stop.sh` | Every response end, in the background | Archives `active.md` to session log and records git activity |
| `log-agent.sh` | Agent spawned | Audit trail start — logs subagent invocation |
| `log-agent-stop.sh` | Agent stops | Audit trail stop — completes subagent record |
| `validate-agent-artifact.sh` | Agent stops | Warns when a subagent stops without writing the file its brief named |
| `validate-skill-change.sh` | PostToolUse (Write/Edit) | Advises running `/skill-test` after any `.claude/skills/` change |

> **Note**: `validate-commit.sh`, `validate-push.sh`, `validate-read.sh`, `validate-write.sh`, `validate-registry.sh`, `validate-assets.sh` and `validate-skill-change.sh` fire on every Bash, PowerShell, Read, Write or Edit tool call and exit immediately (exit 0) when the command or file path is not relevant. This is normal hook behavior — not a performance concern.

**Permission rules** in `settings.json` auto-allow test runs and the framework's read-only helper scripts, and block dangerous operations (force push, `rm -rf`, reading `.env` files) in both the Bash and PowerShell tools. Read-only commands such as `git status`, `git log` and `ls` need no rule: Claude Code runs them without asking. The `git` rules match anywhere after `git`, so a git command whose text only mentions `push` followed later by ` +` or ` -f`, `clean` followed by ` -f`, or `reset` followed by `--hard` — a commit message such as `git commit -m "push + pull"` included — is denied too: reword the message.

### Path-Scoped Rules

Coding standards are automatically enforced based on file location. The paths
below are Godot's. Each rule also matches the Unity and Unreal layouts: the code
rules match C# under `Assets/**/Gameplay/` and C++ under `Source/**/Gameplay/` (and `Core`,
`AI`, `Networking`, `UI`), data matches JSON under `Assets/**/Data/` and
`Content/**/Data/`, shaders match by file type, and tests match
C# under `Assets/Tests/` and C++ under `Source/**/Tests/`.

| Path | Enforces |
|------|----------|
| `src/gameplay/**` | Data-driven values, delta time usage, no UI references |
| `src/core/**` | Zero allocations in hot paths, thread safety, API stability |
| `src/ai/**` | Performance budgets, debuggability, data-driven parameters |
| `src/networking/**` | Server-authoritative, versioned messages, security |
| `src/ui/**` | No game state ownership, localization-ready, accessibility |
| `design/gdd/**` | Required sections per `modes.workflow`, formula format, edge cases |
| `design/narrative/**` | Lore consistency, character voice, canon levels |
| `assets/data/**/*.json` | JSON validity, naming conventions, schema rules |
| `assets/shaders/**` | Naming conventions, performance targets, cross-platform rules |
| `**/*.tscn`, `**/*.tres` | Scene and resource files changed in the editor where possible; safe hand-edit rules |
| `tests/**` | Test naming, coverage requirements, fixture patterns |
| `prototypes/**` | A one-shot's tuning values in `config.js` and seeded randomness; relaxed standards for engine and paper prototypes |

## Studio Mode

Everything above is the light path: one brief, a game you play, one feature a
sitting as it grows. For a team, a long project, or a person who wants the paperwork, the
same project also has **studio mode**: 90 specialized agents (52 game + 38 software) plus a `president`
hierarchy, a design document per system, architecture decisions, epics and
sprints, phase gates, and `team-*` pipelines that perform specialist roles
inline in your current chat — no subagent hand-off and no lost question delivery.
`/next-step` suggests it once when a grown game gets big (about nine stories or
features).

### What's Included

| Category | Count | Description |
|----------|-------|-------------|
| **Agents** | 91 | 90 specialists across game/software domains plus the `president` AI TEAM orchestrator |
| **Skills** | 80 | Current skills (83 SKILL.md files including 3 legacy aliases), covering every workflow phase (`/prototype`, `/start`, `/design-system`, `/create-epics`, `/create-stories`, `/dev-story`, `/story-done`, `/filesdelete`, `/cleartmp`, `/spy`, etc.) |
| **Hooks** | 15 | Automated validation on commits, pushes, asset changes, design-doc reads, writes and registries, session lifecycle, agent audit trail, and gap detection |
| **Rules** | 14 | Path-scoped coding standards enforced when editing gameplay, engine, AI, UI, network code, scene and asset files, and more |
| **Templates** | 63 | Document templates for GDDs, software briefs, UX specs, ADRs, sprint plans, HUD design, accessibility, and more |
| **Agent cards** | 91 | One-page summary card for every agent, generated by `.claude/scripts/generate-agent-cards.py`, in `.claude/agent-cards/` |

### Studio Hierarchy

Agents are organized into three tiers, matching how real studios operate:

```
Tier 1 — Directors
  creative-director    technical-director    producer

Tier 2 — Department Leads
  game-designer        lead-programmer       art-director
  audio-director       narrative-director    qa-lead
  release-manager      localization-lead

Tier 3 — Specialists
  gameplay-programmer  engine-programmer     ai-programmer
  network-programmer   tools-programmer      ui-programmer
  systems-designer     level-designer        economy-designer
  technical-artist     sound-designer        writer
  world-builder        ux-designer           prototyper
  performance-analyst  devops-engineer       analytics-engineer
  security-engineer    qa-tester             accessibility-specialist
  live-ops-designer    community-manager    question-widget-specialist
  spy                  web-android-specialist
```

In the Claude Code source, agents declare `opus`, `sonnet` or `haiku` in their
frontmatter. In this OpenCode port those tiers are flattened to the session
model and kept as notes in each agent body; the installed lanes are keyless
(`kilo-free`, `ovh`, `vlm`, `pollinations`). Treat the tiers as seniority of
role, not as separate accounts or a billing plan.

### Agent cards

Every one of the 91 agents has a one-page summary card in
`.claude/agent-cards/<name>.md`, with an index at
`.claude/agent-cards/AGENT-CARDS.md`. Cards are generated by
`.claude/scripts/generate-agent-cards.py` and show, at a glance:

- **Description** — what the agent does
- **Domain** — its area of ownership
- **Tools** — which runtime tools it may use
- **Model tier** — opus/sonnet/haiku inheritance
- **Delegates / escalates** — which other agents it hands to
- **Question delivery** — whether it uses `oc-ui_show` (`question-card`)

Cards are regenerated whenever an agent changes, via `sync-system-layer.py`,
and are mirrored to both native OpenCode layers (`/etc/opencode` and the app
runtime config).

### Engine Specialists

The template includes agent sets for the three major engines plus a browser/Android
runtime specialist. Use the set that matches your project. For Web/Android,
`web-android-specialist` owns runtime and platform adapters while the general
programmers keep engine-agnostic core systems.

| Engine / platform | Lead Agent | Sub-Specialists |
|-------------------|-----------|-----------------|
| **Web / Android** | `web-android-specialist` | WebGL/WebGPU, three.js/Phaser/PixiJS, Capacitor/WebView, touch, mobile performance |
| **Godot 4** | `godot-specialist` | GDScript, Shaders, GDExtension |
| **Unity** | `unity-specialist` | DOTS/ECS, Shaders/VFX, Addressables, UI Toolkit |
| **Unreal Engine 5** | `unreal-specialist` | GAS, Blueprints, Replication, UMG/CommonUI |

### Slash Commands

Type `/` in OpenCode (or Claude Code) to access all 83 skills (80 current plus three old names that point to their new ones):

**Make a Game**
`/prototype` `/cut`

**Onboarding & Navigation**
`/start` `/next-step` `/project-stage-detect` `/setup-engine` `/adopt` `/project-settings`

**Game Design**
`/brainstorm` `/map-systems` `/design-system` `/quick-design` `/review-all-gdds` `/propagate-design-change`

**Art & Assets**
`/art-bible` `/asset-spec` `/asset-audit`

**UX & Interface Design**
`/ux-design` `/ux-review`

**Architecture**
`/create-architecture` `/architecture-decision` `/architecture-review` `/create-control-manifest`

**Stories & Sprints**
`/create-epics` `/create-stories` `/dev-story` `/sprint-plan` `/sprint-status` `/story-readiness` `/story-done` `/estimate`

**Reviews & Analysis**
`/design-review` `/code-review` `/balance-check` `/content-audit` `/scope-check` `/perf-profile` `/tech-debt` `/gate-check` `/consistency-check` `/security-audit`

**QA & Testing**
`/qa-plan` `/smoke-check` `/soak-test` `/regression-suite` `/test-setup` `/test-helpers` `/test-evidence-review` `/test-flakiness` `/skill-test` `/skill-improve`

**Production**
`/milestone-review` `/retrospective` `/bug-report` `/bug-triage` `/reverse-document` `/playtest-report`

**Release**
`/release-checklist` `/launch-checklist` `/write-changelog` `/patch-notes` `/hotfix` `/day-one-patch`

**Utilities**
`/filesdelete` (delete one item inside this project) `/cleartmp` (clear everything inside `/tmp/opencode`)

**Creative & Content**
`/vertical-slice` `/onboard` `/localize` `/spy` `/opencode`

**Team Orchestration** (roles performed inline in this chat on a single feature)
`/ai-team` `/team-combat` `/team-narrative` `/team-ui` `/team-release` `/team-polish` `/team-audio` `/team-level` `/team-live-ops` `/team-qa`

### Does studio mode produce games, or documents?

A fair question, and the answer is a measurement. Games were built from one
brief at different `modes.rigor` levels, and the documents each wrote
**before its first line of game code** were counted. The lightest and the
heaviest:

| `modes.rigor` | Docs before first line of game code | Time |
|---|---:|---:|
| `minimal` | **1** (the one-page brief) | 0 min |
| `standard` | 30 | 58 min |

All of them produced a running, tested game. Two blind reviewers and a human
playtest then ranked the `standard` build **last** — the extra 29 documents
bought traceability, not a better game. That is why the light path is the
default.

### It runs the game and looks at it

A passing test says nothing about a menu drawn off-screen, so a story that
changes anything the player sees is not closed until the game has been
launched, observed, and a screenshot retained in `production/qa/evidence/`. A
parse check is not a run. This holds at every rigor level, including
`minimal`, where automated tests are waived but the look is not.

### Agent Coordination

Agents follow a structured delegation model:

1. **Vertical delegation** — directors delegate to leads, leads delegate to specialists
2. **Horizontal consultation** — same-tier agents can consult each other but can't make binding cross-domain decisions
3. **Conflict resolution** — disagreements escalate up to the shared parent (`creative-director` for design, `technical-director` for technical)
4. **Change propagation** — cross-department changes are coordinated by `producer`
5. **Domain boundaries** — agents don't modify files outside their domain without explicit delegation

### Collaborative, Not Autonomous

This is **not** an auto-pilot system. Every agent follows a strict collaboration protocol:

1. **Ask** — agents ask questions before proposing solutions
2. **Present options** — agents show 2-4 options with pros/cons
3. **You decide** — the user always makes the call
4. **Draft** — agents show work before finalizing
5. **Approve** — nothing gets written without your sign-off

You stay in control. The agents provide structure and expertise, not autonomy.

That is how a terminal session started at the project root behaves out of the
box. The `guided` and `autonomous` automation settings, and Claude Code's own
auto mode, trade some of these prompts for speed; see
[setup-requirements.md](.claude/docs/setup-requirements.md) for the routes into
auto mode.

## AI TEAM — user manual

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

   After the user has played it, ask with `oc-ui_show`:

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

## Design Philosophy

This template is grounded in professional game development practices:

- **Playable first** — a game you can play before documents about it
- **MDA Framework** — Mechanics, Dynamics, Aesthetics analysis for game design
- **Self-Determination Theory** — Autonomy, Competence, Relatedness for player motivation
- **Flow State Design** — Challenge-skill balance for player engagement
- **Bartle Player Types** — Audience targeting and validation
- **Verification-Driven Development** — Tests first, then implementation

## Customization

This is a **template**, not a locked framework. Everything is meant to be customized:

- **Add/remove agents** — delete agent files you don't need, add new ones for your domains
- **Edit agent prompts** — tune agent behavior, add project-specific knowledge
- **Modify skills** — adjust workflows to match your team's process
- **Add rules** — create new path-scoped rules for your project's directory structure
- **Tune hooks** — adjust validation strictness, add new checks
- **Pick your engine** — web, Godot, Unity or Unreal (see [Engines](#engines)); use the matching agent set, or none
- **Tune process weight** — `modes.rigor` and its underlying knobs in `project.yaml` (see [Configuration](#configuration)). Override per-run with `--review solo` on any skill that runs a review gate.

## Platform Support

Primary development on **Windows 10** with Git Bash. The hooks and scripts are also tested on **macOS** — its stock bash 3.2 and BSD tools, with and without `jq` — and on **Linux**. The same native layer runs under **OpenCode Mobile on Android**; on this device the keyless lanes are used and publication goes through the GitHub CLI. Browser-dependent checks report `NOT ASSESSED` until a browser is installed. All hooks use POSIX-compatible patterns (`grep -E`, not `grep -P`) and include fallbacks for missing tools. The `notify.sh` hook uses PowerShell for Windows toast notifications and is a no-op elsewhere — desktop notifications on macOS/Linux are not yet wired. Please file issues for any platform-specific breakage.

## Community

- **Discussions** — [GitHub Discussions](https://github.com/Senhorfeudal/Claude-Code-Game-Studios-2/discussions) for questions, ideas, and showcasing what you've built
- **Issues** — [Bug reports and feature requests](https://github.com/Senhorfeudal/Claude-Code-Game-Studios-2/issues)

---

## Credits

This repository began as a rebranded fork of [Claude Code Game Studios](https://github.com/Donchitos/Claude-Code-Game-Studios), created by Donchitos and contributors. The original MIT copyright notice is preserved in [LICENSE](LICENSE), with modifications by Senhorfeudal. Links in `CHANGELOG.md` intentionally point to the upstream issues they describe.

---

*OpenCode V2 port of the Claude Code template. Maintained and extended — contributions welcome via [GitHub Discussions](https://github.com/Senhorfeudal/Claude-Code-Game-Studios-2/discussions).*

## License

MIT License. See [LICENSE](LICENSE) for details.
