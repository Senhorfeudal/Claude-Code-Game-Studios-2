"""Deterministic cross-GDD checks used by /review-all-gdds Phase 2.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_cross_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/cross-check.py"


def write(root: Path, name: str, text: str) -> None:
    (root / "design/gdd").mkdir(parents=True, exist_ok=True)
    (root / "design/gdd" / name).write_text(text, encoding="utf-8")


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


class CrossCheckTests(unittest.TestCase):
    def test_dependency_asymmetry_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "combat.md",
                "# Combat\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n"
                "| [Inventory] | This depends on Inventory | Item effects |\n",
            )
            write(
                root,
                "inventory.md",
                "# Inventory\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n",
            )
            _, data = run(root)
            kinds = [finding["kind"] for finding in data["findings"]]
            self.assertIn("dependency-asymmetry", kinds)

    def test_missing_cross_reference_target_is_blocking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "combat.md",
                "# Combat\n\n## Cross-References\n"
                "| This Document References | Target GDD | Specific Element Referenced | Nature |\n"
                "|---|---|---|---|\n"
                "| death | `design/gdd/respawn.md` | death state | State trigger |\n",
            )
            _, data = run(root)
            blocking = [item for item in data["findings"] if item["severity"] == "blocking"]
            self.assertTrue(
                any(item["kind"] == "cross-reference-missing-target" for item in blocking)
            )

    def test_duplicate_tuning_knob_across_gdds(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("combat.md", "inventory.md"):
                write(
                    root,
                    name,
                    f"# {name}\n\n## Tuning Knobs\n"
                    "| Parameter | Current Value | Safe Range |\n"
                    "|---|---|---|\n"
                    "| `damage_multiplier` | 1.5 | 1-3 |\n",
                )
            _, data = run(root)
            duplicates = [
                item for item in data["findings"]
                if item["kind"] == "duplicate-tuning-knob"
            ]
            self.assertEqual(len(duplicates), 1)

    def test_clean_gdd_set_has_no_findings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "combat.md",
                "# Combat\n\n## Summary\nDamage.\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n"
                "| [Inventory] | This depends on Inventory | Item effects |\n\n"
                "## Tuning Knobs\n| Parameter | Current Value |\n|---|---|\n"
                "| `damage` | 10 |\n",
            )
            write(
                root,
                "inventory.md",
                "# Inventory\n\n## Summary\nItems.\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n"
                "| [Combat] | Combat depends on this | Needs damage |\n",
            )
            result, data = run(root)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(data["findings"], [])

    def test_fail_on_blocking_sets_exit_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "combat.md",
                "# Combat\n\n## Cross-References\n"
                "| This Document References | Target GDD | Specific Element Referenced | Nature |\n"
                "|---|---|---|---|\n"
                "| death | `design/gdd/respawn.md` | death state | State trigger |\n",
            )
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--fail-on", "blocking"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
