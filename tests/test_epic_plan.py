"""Epic drafting from the systems index, architecture, TR registry and ADRs.

Run from the repository root:
    python3 -m unittest tests.test_epic_plan -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/epic-plan.py"

SYSTEMS_INDEX = """# Systems Index: Fixture

> **Status**: Approved
> **Created**: 2026-01-01
> **Last Updated**: 2026-01-02
> **Source Concept**: design/gdd/game-concept.md

## Systems Enumeration

| # | System Name | Category | Priority | Status | Design Doc | Depends On |
|---|-------------|----------|----------|--------|------------|------------|
| 1 | Menu | UI | MVP | Approved | design/gdd/menu.md | — |
| 2 | Combat System | Gameplay | MVP | Approved | design/gdd/combat-system.md | Player Controller |

## Dependency Map

### Foundation Layer (no dependencies)

1. Combat System — damage, hitboxes

### Presentation Layer (depends on features)

1. Menu — screens

## Recommended Design Order

| Order | System | Priority | Layer | Agent(s) | Est. Effort |
|-------|--------|----------|-------|----------|-------------|
| 1 | Combat System | MVP | Foundation | game-designer | S |
| 2 | Menu | MVP | Presentation | game-designer | S |
"""

ARCHITECTURE = """# Fixture Architecture

## Module Ownership

### Foundation Layer

| Module | Owns | Exposes |
|--------|------|---------|
| Combat Module | combat state, hitboxes | damage events |

### Presentation Layer

| Module | Owns | Exposes |
|--------|------|---------|
| Menu Module | menu screens | navigation |
"""

REGISTRY = """version: 1
last_updated: ""

requirements:
  - id: TR-combat-001
    system: combat
    gdd: design/gdd/combat-system.md
    requirement: "Damage applies on hit"
    status: active
  - id: TR-combat-002
    system: combat
    gdd: design/gdd/combat-system.md
    requirement: "Combo window is 0.4 seconds"
    status: active
  - id: TR-menu-001
    system: menu
    gdd: design/gdd/menu.md
    requirement: "Pause menu opens on Escape"
    status: active
"""

ADR_ACCEPTED = """# ADR-0003: Damage

## Status

Accepted

## Engine Compatibility

| Field | Value |
|-------|-------|
| **Engine** | Godot 4.7 |
| **Knowledge Risk** | HIGH |

## GDD Requirements Addressed

| GDD System | Requirement | How This ADR Addresses It |
|------------|-------------|--------------------------|
| combat-system.md | TR-combat-001 | damage on hit |
"""

ADR_PROPOSED = """# ADR-0009: Combo

## Status

Proposed

## Engine Compatibility

| Field | Value |
|-------|-------|
| **Knowledge Risk** | MEDIUM |

## GDD Requirements Addressed

| GDD System | Requirement | How This ADR Addresses It |
|------------|-------------|--------------------------|
| combat-system.md | TR-combat-002 | combo window |
"""

VERSION = """# Godot Engine — Version Reference

| Field | Value |
|-------|-------|
| **Engine Version** | Godot 4.7 |

## Post-Cutoff Version Timeline

| Version | Release | Risk Level | Key Theme |
|---------|---------|------------|-----------|
| 4.7 | Jun 2026 | HIGH | HDR output |
"""

PROJECT = """engine:
  name: Godot
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


def run_text(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class EpicPlanTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        write(root, "design/gdd/systems-index.md", SYSTEMS_INDEX)
        write(root, "design/gdd/combat-system.md", "# Combat System\n")
        write(root, "design/gdd/menu.md", "# Menu\n")
        write(root, "docs/architecture/architecture.md", ARCHITECTURE)
        write(root, "docs/architecture/tr-registry.yaml", REGISTRY)
        write(root, "docs/architecture/adr-0003-damage.md", ADR_ACCEPTED)
        write(root, "docs/architecture/adr-0009-combo.md", ADR_PROPOSED)
        write(root, "docs/engine-reference/godot/VERSION.md", VERSION)
        write(root, "project.yaml", PROJECT)

    def test_systems_ordered_by_layer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([epic["system"] for epic in data["epics"]], ["Combat System", "Menu"])
            self.assertEqual([epic["layer"] for epic in data["epics"]], ["Foundation", "Presentation"])
            self.assertEqual([epic["module"] for epic in data["epics"]], ["Combat Module", "Menu Module"])
            self.assertEqual([epic["slug"] for epic in data["epics"]], ["combat-system", "menu"])
            self.assertEqual(data["issues"], [])

    def test_untraced_requirement_with_proposed_adr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            _, data = run(root)
            combat = next(epic for epic in data["epics"] if epic["system"] == "Combat System")
            self.assertEqual(combat["requirements"], {"assessed": True, "covered": 1, "total": 2})
            self.assertEqual([entry["tr"] for entry in combat["untraced"]], ["TR-combat-002"])
            self.assertEqual(combat["untraced"][0]["why"], "ADR-0009 Proposed")
            self.assertEqual([adr["adr"] for adr in combat["governing_adrs"]], ["ADR-0003"])
            self.assertEqual(combat["engine_risk"], "HIGH")
            self.assertEqual(combat["engine_risk_source"], "governing ADRs")

    def test_engine_risk_falls_back_to_version_reference(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            _, data = run(root)
            menu = next(epic for epic in data["epics"] if epic["system"] == "Menu")
            self.assertEqual(menu["governing_adrs"], [])
            self.assertEqual(menu["engine_risk"], "HIGH")
            self.assertEqual(menu["engine_risk_source"], "VERSION.md")

    def test_scope_filter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            _, data = run(root, "--scope", "layer:foundation")
            self.assertEqual([epic["system"] for epic in data["epics"]], ["Combat System"])
            _, data = run(root, "--scope", "menu")
            self.assertEqual([epic["system"] for epic in data["epics"]], ["Menu"])
            _, data = run(root, "--scope", "layer:feature")
            self.assertEqual(data["epics"], [])
            self.assertIn("no systems in scope for layer Feature", data["message"])

    def test_no_systems(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["epics"], [])
            self.assertIn("not found", data["message"])
            write(
                root,
                "design/gdd/systems-index.md",
                "# Systems Index: Empty\n\n## Systems Enumeration\n\n"
                "| # | System Name | Category | Priority | Status | Design Doc | Depends On |\n"
                "|---|---|---|---|---|---|---|\n",
            )
            _, data = run(root)
            self.assertEqual(data["epics"], [])
            self.assertIn("no systems", data["message"])

    def test_text_block_follows_phase_3_format(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = run_text(root, "--scope", "combat")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("## Epic: Combat System", result.stdout)
            self.assertIn("**Layer**: Foundation", result.stdout)
            self.assertIn("**GDD**: design/gdd/combat-system.md", result.stdout)
            self.assertIn("**Architecture Module**: Combat Module", result.stdout)
            self.assertIn("**Governing ADRs**: ADR-0003", result.stdout)
            self.assertIn("**Engine Risk**: HIGH", result.stdout)
            self.assertIn("**Requirements covered by Accepted ADRs**: 1 / 2", result.stdout)
            self.assertIn("**Untraced Requirements**: TR-combat-002 (ADR-0009 Proposed)", result.stdout)
            self.assertIn("**Suggested Epic Slug**: combat-system", result.stdout)


if __name__ == "__main__":
    unittest.main()
