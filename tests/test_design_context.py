"""Context pack and risk routing for /design-review.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_design_context.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/design-context.py"


def run(doc: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(doc), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


class DesignContextTests(unittest.TestCase):
    def test_dependencies_registry_and_risk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd = root / "design/gdd"
            gdd.mkdir(parents=True)
            (gdd / "combat.md").write_text(
                "# Combat\n\n## Dependencies\n"
                "| System | Direction | Nature of Dependency |\n"
                "|---|---|---|\n"
                "| [Inventory] | This depends on Inventory | Item effects |\n"
                "| [Ghost] | This depends on Ghost | Missing |\n\n"
                "## Formulas\ndamage = attack * multiplier\nhealth = base + level * 10\n",
                encoding="utf-8",
            )
            (gdd / "inventory.md").write_text(
                "# Inventory\n\n## Summary\nItems.\n\n## Formulas\nweight = sum(item.weight)\n",
                encoding="utf-8",
            )
            registry = root / "design/registry/entities.yaml"
            registry.parent.mkdir(parents=True)
            registry.write_text(
                "entries:\n"
                "  - name: goblin_scout\n"
                "    value: 25\n"
                "    source: design/gdd/combat.md\n"
                "    referenced_by:\n"
                "      - design/gdd/inventory.md\n"
                "  - name: iron_sword\n"
                "    value: 40\n"
                "    source: design/gdd/inventory.md\n"
                "    referenced_by:\n"
                "      - design/gdd/combat.md\n",
                encoding="utf-8",
            )
            result, data = run(gdd / "combat.md", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            names = {item["name"] for item in data["dependencies"]}
            self.assertEqual(names, {"Inventory", "Ghost"})
            paths = {item["path"] for item in data["dependencies"]}
            self.assertIn("design/gdd/inventory.md", paths)
            self.assertIn(None, paths)
            self.assertEqual(len(data["registry"]["owned"]), 1)
            self.assertEqual(len(data["registry"]["referencing"]), 1)
            self.assertIn(data["recommended_mode"], {"solo", "lean", "full"})
            self.assertIn("qa-lead", data["specialists"])
            self.assertIn("game-designer", data["specialists"])
            related = {item["file"] for item in data["related"]}
            self.assertEqual(related, {"design/gdd/inventory.md"})


if __name__ == "__main__":
    unittest.main()
