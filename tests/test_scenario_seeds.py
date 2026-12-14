"""Scenario seeds for /review-all-gdds Phase 4.

Run from the repository root:
    python3 -m unittest tests.test_scenario_seeds -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/scenario-seeds.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def gdd(root: Path, name: str, text: str) -> Path:
    return write(root, f"design/gdd/{name}", text)


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


class ScenarioSeedTests(unittest.TestCase):
    def test_two_gdds_sharing_a_knob(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("combat.md", "inventory.md"):
                gdd(
                    root,
                    name,
                    f"# {name[:-3].title()}\n\n## Tuning Knobs\n"
                    "| Parameter | Current Value | Safe Range |\n"
                    "|---|---|---|\n"
                    "| `damage_multiplier` | 1.5 | 1-3 |\n",
                )
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["scenarios"]), 1)
            scenario = data["scenarios"][0]
            self.assertEqual(len(scenario["systems"]), 2)
            modes = [failure["mode"] for failure in scenario["failure_modes"]]
            self.assertIn("compounding difficulty", modes)
            self.assertIn("damage_multiplier", scenario["why_risky"][0])

    def test_dependency_chain_of_three_is_ordered(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd(
                root,
                "combat.md",
                "# Combat\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n"
                "| [Inventory] | This depends on Inventory | Item effects |\n",
            )
            gdd(
                root,
                "inventory.md",
                "# Inventory\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n"
                "| [Economy] | This depends on Economy | Prices |\n",
            )
            gdd(root, "economy.md", "# Economy\n\n## Summary\nGold.\n")
            _, data = run(root)
            self.assertEqual(len(data["scenarios"]), 1)
            self.assertEqual(
                data["scenarios"][0]["chain"],
                [
                    "design/gdd/economy.md",
                    "design/gdd/inventory.md",
                    "design/gdd/combat.md",
                ],
            )

    def test_registry_entity_referenced_twice(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd(root, "combat.md", "# Combat\n\nThe goblin deals damage.\n")
            gdd(root, "inventory.md", "# Inventory\n\nThe goblin drops an arm.\n")
            write(
                root,
                "design/registry/entities.yaml",
                "version: 1\n\nentities:\n"
                "  - name: goblin\n"
                "    status: active\n"
                "    source: design/gdd/combat.md\n"
                "    referenced_by:\n"
                "      - design/gdd/combat.md\n"
                "      - design/gdd/inventory.md\n"
                "    added: 2026-03-26\n",
            )
            _, data = run(root)
            self.assertEqual(len(data["scenarios"]), 1)
            scenario = data["scenarios"][0]
            modes = [failure["mode"] for failure in scenario["failure_modes"]]
            self.assertIn("race", modes)
            self.assertIn("entity", [signal["kind"] for signal in scenario["signals"]])

    def test_single_gdd_is_not_a_cross_system_scenario(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd(
                root,
                "combat.md",
                "# Combat\n\n## Tuning Knobs\n"
                "| Parameter | Current Value |\n|---|---|\n| `damage` | 10 |\n",
            )
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["scenarios"], [])
            self.assertEqual(data["message"], "no multi-system signals found")
            text = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertIn("no multi-system signals found", text.stdout)

    def test_out_writes_the_seed_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd(
                root,
                "combat.md",
                "# Combat\n\n## Tuning Knobs\n| Parameter |\n|---|\n| `damage` |\n",
            )
            gdd(
                root,
                "inventory.md",
                "# Inventory\n\n## Tuning Knobs\n| Parameter |\n|---|\n| `damage` |\n",
            )
            out = root / "seed.md"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--out", str(out)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("damage", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
