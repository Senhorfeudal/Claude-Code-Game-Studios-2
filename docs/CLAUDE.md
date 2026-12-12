# Docs Directory

When authoring or editing files in this directory, follow these standards.

> **OpenCode sessions:** `.claude/...` paths resolve as-is in a project
> checkout; in a global install they live under `$OPENCODE_CONFIG_DIR`
> (`skills/`, `agents/`, `docs/`, `rules/`, `hooks/`). The full mapping is in
> `.opencode/OPENCODE-PORT.md` (global install:
> `$OPENCODE_CONFIG_DIR/instructions/OPENCODE-PORT.md`).

## Architecture Decision Records (`docs/architecture/`)

Use the ADR template: `.claude/docs/templates/architecture-decision-record.md`

**Required sections:** Title, Status, Context, Decision, Consequences,
ADR Dependencies, Engine Compatibility, GDD Requirements Addressed

**Status lifecycle:** `Proposed` → `Accepted` → `Superseded`
- Never skip `Accepted` — stories referencing a `Proposed` ADR are auto-blocked
- Use `/architecture-decision` to create ADRs through the guided flow

**TR Registry:** `docs/architecture/tr-registry.yaml`
- Stable requirement IDs (e.g. `TR-movement-001`) that link GDD requirements to stories
- Never renumber existing IDs — only append new ones
- Updated by `/architecture-review` Phase 8

**Control Manifest:** `docs/architecture/control-manifest.md`
- Flat programmer rules sheet: Required / Forbidden / Guardrails per layer
- Date-stamped `Manifest Version:` in header
- Stories embed this version; `/story-done` checks for staleness

**Validation:** Run `/architecture-review` after completing a set of ADRs.

## Engine Reference (`docs/engine-reference/`)

Version-pinned engine API snapshots. **Always check here before using any
engine API** — the LLM's training data predates the pinned engine version.

Current engine: see `docs/engine-reference/<engine>/VERSION.md` (`<engine>` is `godot`, `unity`, `unreal` or `web`, matching `engine.name` in `project.yaml`)
