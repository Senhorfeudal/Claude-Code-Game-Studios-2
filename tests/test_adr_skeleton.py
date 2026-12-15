"""ADR skeleton generator for /architecture-decision Step 5.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_skeleton.py -v
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-skeleton.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class AdrSkeletonTests(unittest.TestCase):
    def test_next_number_after_existing_adr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "docs/architecture/adr-0007-event-bus.md", "# ADR-0007: Event bus\n")
            result = run(root, "--title", "Combat hitbox")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.startswith("# ADR-0008: Combat hitbox"), result.stdout)
            self.assertIn("## Status\n\nProposed", result.stdout)

    def test_engine_filled_from_project_yaml(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", 'engine:\n  name: Godot\n  version: "4.4"\n')
            result = run(root, "--title", "Physics")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("| **Engine** | Godot 4.4 |", result.stdout)
            self.assertIn("| **Domain** | [Physics / Rendering", result.stdout)

    def test_system_tr_rows_included(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "design/gdd/systems-index.md",
                "# Systems Index: Test\n\n"
                "## Recommended Design Order\n\n"
                "| Order | System | Priority | Layer | Agent(s) | Est. Effort |\n"
                "|-------|--------|----------|-------|----------|-------------|\n"
                "| 1 | Combat | MVP | Foundation | game-designer | S |\n",
            )
            write(
                root,
                "docs/architecture/tr-registry.yaml",
                "version: 1\n"
                'last_updated: ""\n\n'
                "requirements:\n"
                "  - id: TR-combat-001\n"
                "    system: combat\n"
                "    gdd: design/gdd/combat.md\n"
                "    requirement: |\n"
                "      Player takes damage from enemies based on attack power\n"
                "      minus defence\n"
                "    created: 2026-03-10\n"
                '    revised: ""\n'
                "    status: active\n\n"
                "  - id: TR-combat-002\n"
                "    system: combat\n"
                "    gdd: design/gdd/combat.md\n"
                '    requirement: "Combo window timing is 0.4 seconds between hits"\n'
                "    created: 2026-03-10\n"
                '    revised: ""\n'
                "    status: deprecated\n\n"
                "  - id: TR-ui-001\n"
                "    system: ui\n"
                "    gdd: design/gdd/ui.md\n"
                '    requirement: "Menu opens with the pause button"\n'
                "    created: 2026-03-10\n"
                '    revised: ""\n'
                "    status: active\n",
            )
            result = run(root, "--title", "Combat hitbox", "--system", "combat")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("| **Layer** | Foundation |", result.stdout)
            self.assertIn("TR-combat-001: Player takes damage", result.stdout)
            self.assertIn("| design/gdd/combat.md |", result.stdout)
            self.assertNotIn("TR-combat-002", result.stdout)
            self.assertNotIn("TR-ui-001", result.stdout)

    def test_refuses_to_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            out = write(root, "draft/adr.md", "existing\n")
            refused = run(root, "--title", "Combat hitbox", "--out", str(out))
            self.assertEqual(refused.returncode, 1, refused.stdout)
            self.assertIn("--force", refused.stderr)
            self.assertEqual(out.read_text(encoding="utf-8"), "existing\n")
            forced = run(root, "--title", "Combat hitbox", "--out", str(out), "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertIn("# ADR-0001: Combat hitbox", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
