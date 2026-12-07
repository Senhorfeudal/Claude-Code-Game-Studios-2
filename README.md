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
> browser is installed. Current release: **v1.7.0** (2026-12-05).

---

## OpenCode V2 port

This repository is the OpenCode V2 port of Senhorfeudal Game Studios, tested
with OpenCode V2 (2.1.1).
`AGENTS.md` replaces the root instruction file; `.opencode/skills/` and
`.opencode/commands/` expose all 83 skills as skills and slash commands;
`.opencode/agents/` exposes all 91 agents as subagents (52 game + 38 software +
`president`). Three plugins load in the server: `.opencode/plugins/ccgs-bridge/`
bridges the bash validators, `plugins/question-watchdog/` republishes a question
as numbered text when its widget does not render, and `plugins/keyless-no-tools/`
adapts keyless providers that reject tools or rate-limit anonymous traffic.

The native `/etc/opencode/` layer has higher precedence outside this repo. After
editing agents, skills, commands or plugins, regenerate and mirror it with:

```bash
python3 .opencode/scripts/generate-opencode-layer.py
python3 .opencode/scripts/sync-system-layer.py
```

`sync-system-layer.py` mirrors the layer into the app config directory
(`$OPENCODE_RUNTIME_DIR`, then `$OPENCODE_CONFIG_DIR`, otherwise
`~/.config/opencode`) and, when present, the system layer `/etc/opencode`.
This prevents a session started from the app from seeing an older copy (for
example a stale copy with 80 skills/89 agents instead of the current 83/91). The app's own `opencode.json` —
MCP servers, permissions and providers — is never overwritten. Copies are
merge-based: a manifest records what the repository installed, so a user's own
agents or skills in the same directory are never deleted.

```bash
python3 .opencode/scripts/sync-system-layer.py              # install or update
python3 .opencode/scripts/sync-system-layer.py --dry-run    # preview only
python3 .opencode/scripts/sync-system-layer.py --uninstall  # remove what it installed
```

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
localizes its fallback text (pt/en/es/fr) when the widget is not shown.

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
- [Studio Mode](docs/studio-mode.md)
- [AI TEAM — user manual](docs/ai-team-manual.md)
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
  question-watchdog/                # Numbered-text fallback when the question widget fails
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

The full studio workflow - phases, gates, teams and how a project moves from
concept to release - is in [docs/studio-mode.md](docs/studio-mode.md).

## AI TEAM — user manual

The president-led AI team manual is in
[docs/ai-team-manual.md](docs/ai-team-manual.md).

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
