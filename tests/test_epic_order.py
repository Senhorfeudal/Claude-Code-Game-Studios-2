"""Epic ordering from system, ADR and story dependencies.

Run from the repository root:
    python3 -m unittest tests.test_epic_order -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/epic-order.py"

INDEX_HEADER = """# Systems Index: Fixture

## Systems Enumeration

| # | System Name | Category | Priority | Status | Design Doc | Depends On |
|---|-------------|----------|----------|--------|------------|------------|
"""


def index(rows: str, dependency_map: str = "") -> str:
    return INDEX_HEADER + rows + ("\n" + dependency_map if dependency_map else "")


def epic_md(name: str, gdd: str, layer: str = "Core") -> str:
    return f"""# Epic: {name}

> **Layer**: {layer}
> **GDD**: {gdd}
> **Architecture Module**: {name} Module
> **Status**: Ready
> **Stories**: Not yet created
"""


def story_md(epic: str, depends: str) -> str:
    return f"""# Story 001: Fixture

> **Epic**: {epic}
> **Status**: Ready

## Dependencies

- Depends on: {depends}
- Unlocks: None
"""


def adr_md(number: int, title: str, gdd: str, depends_on: str = "None") -> str:
    return f"""# ADR-{number:04d}: {title}

## Status

Accepted

## GDD Requirements Addressed

| GDD System | Requirement | How This ADR Addresses It |
|------------|-------------|--------------------------|
| {gdd} | TR-{Path(gdd).stem}-001 | fixture |

## ADR Dependencies

| Field | Value |
|-------|-------|
| **Depends On** | {depends_on} |
| **Enables** | None |
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


def run_text(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class EpicOrderTests(unittest.TestCase):
    def test_chain_of_three_epics_has_critical_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                index(
                    "| 1 | Input | Core | MVP | Approved | design/gdd/input.md | — |\n"
                    "| 2 | Player | Gameplay | MVP | Approved | design/gdd/player.md | Input |\n"
                    "| 3 | Combat System | Gameplay | MVP | Approved | design/gdd/combat-system.md | — |\n",
                    "## Dependency Map\n\n### Foundation Layer (no dependencies)\n\n"
                    "1. Input\n\n### Core Layer (depends on foundation)\n\n"
                    "1. Combat System — depends on: Player\n",
                ),
            )
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["count"], 3)
            self.assertEqual(data["order"], ["input", "player", "combat-system"])
            self.assertEqual(data["waves"], [["input"], ["player"], ["combat-system"]])
            self.assertEqual(
                data["critical_path"], {"length": 3, "epics": ["input", "player", "combat-system"]}
            )
            self.assertEqual(data["cycles"], [])
            self.assertEqual(data["blocked"], [])
            self.assertEqual({epic["status"] for epic in data["epics"]}, {"planned"})

    def test_independent_epics_share_one_wave(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                index(
                    "| 1 | Menu | UI | MVP | Approved | design/gdd/menu.md | — |\n"
                    "| 2 | Audio | Audio | MVP | Approved | design/gdd/audio.md | — |\n"
                ),
            )
            _, data = run(root)
            self.assertEqual(data["order"], ["menu", "audio"])
            self.assertEqual(len(data["waves"]), 1)
            self.assertEqual(set(data["waves"][0]), {"menu", "audio"})
            self.assertEqual(data["critical_path"]["length"], 1)
            self.assertEqual(len(data["edges"]), 0)

    def test_cycle_is_reported_and_no_order_claimed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                index(
                    "| 1 | Alpha | Gameplay | MVP | Approved | design/gdd/alpha.md | Gamma |\n"
                    "| 2 | Beta | Gameplay | MVP | Approved | design/gdd/beta.md | Alpha |\n"
                    "| 3 | Gamma | Gameplay | MVP | Approved | design/gdd/gamma.md | Beta |\n"
                    "| 4 | Delta | Gameplay | MVP | Approved | design/gdd/delta.md | Alpha |\n"
                ),
            )
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["order"], [])
            self.assertEqual(data["waves"], [])
            self.assertEqual(len(data["cycles"]), 1)
            cycle = data["cycles"][0]
            self.assertEqual(set(cycle["members"]), {"alpha", "beta", "gamma"})
            self.assertEqual(cycle["path"][0], cycle["path"][-1])
            self.assertEqual(len(cycle["path"]), 4)
            self.assertEqual(data["blocked"], ["delta"])
            text = run_text(root)
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("No order is claimed past this cycle.", text.stdout)
            self.assertIn("Blocked by it: delta", text.stdout)

    def test_cross_epic_story_dependency(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                index(
                    "| 1 | Combat | Gameplay | MVP | Approved | design/gdd/combat.md | — |\n"
                    "| 2 | Inventory | Gameplay | MVP | Approved | design/gdd/inventory.md | — |\n"
                ),
            )
            write(root, "production/epics/combat/EPIC.md", epic_md("Combat", "design/gdd/combat.md"))
            write(
                root,
                "production/epics/combat/story-001-hit.md",
                story_md("Combat", "`production/epics/inventory/story-001-item.md`"),
            )
            write(
                root,
                "production/epics/inventory/story-001-item.md",
                story_md("Inventory", "None"),
            )
            _, data = run(root)
            self.assertEqual(data["order"], ["inventory", "combat"])
            self.assertEqual(data["waves"], [["inventory"], ["combat"]])
            status = {epic["slug"]: epic["status"] for epic in data["epics"]}
            self.assertEqual(status, {"combat": "existing", "inventory": "planned"})
            edge = next(edge for edge in data["edges"] if edge["from"] == "inventory")
            self.assertEqual(edge["to"], "combat")
            self.assertEqual(edge["reasons"][0]["source"], "story")

    def test_adr_dependency_orders_epics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                index(
                    "| 1 | Combat | Gameplay | MVP | Approved | design/gdd/combat.md | — |\n"
                    "| 2 | Inventory | Gameplay | MVP | Approved | design/gdd/inventory.md | — |\n"
                ),
            )
            write(root, "production/epics/combat/EPIC.md", epic_md("Combat", "design/gdd/combat.md"))
            write(
                root,
                "production/epics/inventory/EPIC.md",
                epic_md("Inventory", "design/gdd/inventory.md"),
            )
            write(
                root,
                "docs/architecture/adr-0001-items.md",
                adr_md(1, "Items", "inventory.md"),
            )
            write(
                root,
                "docs/architecture/adr-0002-combat.md",
                adr_md(2, "Combat damage", "combat.md", depends_on="ADR-0001"),
            )
            _, data = run(root)
            self.assertEqual(data["order"], ["inventory", "combat"])
            edge = next(edge for edge in data["edges"] if edge["from"] == "inventory")
            self.assertEqual(edge["to"], "combat")
            self.assertEqual(edge["reasons"][0]["source"], "adr")

    def test_text_output_names_the_required_sections(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                index(
                    "| 1 | Input | Core | MVP | Approved | design/gdd/input.md | — |\n"
                    "| 2 | Player | Gameplay | MVP | Approved | design/gdd/player.md | Input |\n"
                    "| 3 | Combat System | Gameplay | MVP | Approved | design/gdd/combat-system.md | Player |\n"
                ),
            )
            result = run_text(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Epic order: 3 epics (0 existing, 3 planned)", result.stdout)
            self.assertIn("Topological order (dependencies first):", result.stdout)
            self.assertIn("Parallel waves:", result.stdout)
            self.assertIn(
                "Critical path (3 epics): input -> player -> combat-system", result.stdout
            )


if __name__ == "__main__":
    unittest.main()
