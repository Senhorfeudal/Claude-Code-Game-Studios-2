"""GDD → TR → ADR → story → test chain for /architecture-review.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_arch_chain.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/arch-chain.py"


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


class ArchChainTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        write(root, "design/gdd/combat.md", "# Combat\n\nTR-combat-001 hitbox\n\nTR-ui-001 menu\n")
        write(root, "docs/architecture/adr-0003-hitbox.md", "# ADR-0003\n\n## Status\nAccepted\n\nTR-combat-001\n")
        write(root, "docs/architecture/adr-0005-storage.md", "# ADR-0005\n\n## Status\nProposed\n\nTR-inventory-001\n")
        write(root, "tests/unit/combat/hitbox_test.gd", "extends Node\n")
        write(
            root,
            "production/epics/core/combat/story-001-hitbox.md",
            "# Story\n\n> **Status**: Ready\n\nTR-combat-001 TR-ghost-001\n\n"
            "## Test Evidence\n\n- tests/unit/combat/hitbox_test.gd\n"
            "- tests/unit/combat/missing_test.gd\n",
        )

    def test_chain_issues(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            _, data = run(root)
            checks = {issue["check"] for issue in data["issues"]}
            self.assertIn("orphan-tr", checks)
            self.assertIn("missing-test", checks)
            self.assertIn("no-adr", checks)
            self.assertIn("adr-not-accepted", checks)
            self.assertGreaterEqual(data["summary"]["orphan_tr"], 1)
            self.assertGreaterEqual(data["summary"]["missing_test"], 1)

    def test_complete_chain_is_counted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/combat.md", "# Combat\n\nTR-combat-001\n")
            write(root, "docs/architecture/adr-0003-hitbox.md", "# ADR-0003\n\n## Status\nAccepted\n\nTR-combat-001\n")
            write(root, "tests/unit/combat/hitbox_test.gd", "extends Node\n")
            write(
                root, "production/epics/story-001.md",
                "# Story\n\nTR-combat-001\n\n## Test Evidence\n\n- tests/unit/combat/hitbox_test.gd\n",
            )
            _, data = run(root)
            self.assertEqual(data["summary"]["complete"], 1)
            self.assertEqual(data["summary"]["percent"], 100.0)

    def test_impact_lists_downstream(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "impact", "ADR-0003", "--root", str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("TR-combat-001", result.stdout)
            self.assertIn("re-cover", result.stdout)


if __name__ == "__main__":
    unittest.main()
