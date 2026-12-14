"""Deterministic impact scan for /propagate-design-change.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_impact_scan.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/impact-scan.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def init_repo(root: Path) -> None:
    git(root, "init")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "Impact Scan Test")
    git(root, "config", "commit.gpgsign", "false")


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-m", message)


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
    )


class ImpactScanTests(unittest.TestCase):
    def test_changed_token_found_in_adr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage per hit is `walk_speed` = 3.\n")
            write(
                root,
                "docs/architecture/adr-0001-hitbox.md",
                "# ADR-0001\n\n## Context\n\nThe hitbox uses `walk_speed` from combat.md.\n",
            )
            commit(root, "one")
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage per hit is `run_speed` = 6.\n")
            commit(root, "two")
            result = run(root, "--gdd", "design/gdd/combat.md")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Damage", result.stdout)
            self.assertIn("walk_speed", result.stdout)
            self.assertIn("ADR-0001", result.stdout)
            self.assertIn("suggested M", result.stdout)
            data = json.loads(run(root, "--gdd", "design/gdd/combat.md", "--json").stdout)
            self.assertEqual(data["suggested_m"], 1)
            matches = [item["match"] for item in data["adrs"][0]["evidence"]]
            self.assertIn("walk_speed", matches)
            self.assertIn("combat.md", matches)

    def test_changed_registry_value_lists_downstream_gdd(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(root, "design/gdd/combat.md", "# Combat\n\n## Slime\n\nSlime health is 5.\n")
            write(root, "design/gdd/inventory.md", "# Inventory\n")
            write(
                root,
                "design/registry/entities.yaml",
                "entities:\n"
                "  - name: slime\n"
                "    status: active\n"
                "    source: design/gdd/combat.md\n"
                "    referenced_by:\n"
                "      - design/gdd/inventory.md\n"
                "    health: 5\n",
            )
            commit(root, "one")
            write(root, "design/gdd/combat.md", "# Combat\n\n## Slime\n\nSlime health is 7.\n")
            commit(root, "two")
            result = run(root, "--gdd", "design/gdd/combat.md", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(
                [(item["gdd"], item["entity"]) for item in data["downstream"]],
                [("design/gdd/inventory.md", "slime")],
            )

    def test_no_history_is_an_empty_scan(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(root, "design/gdd/combat.md", "# Combat\n")
            result = run(root, "--gdd", "design/gdd/combat.md", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertFalse(data["history"])
            self.assertEqual(data["suggested_m"], 0)
            self.assertEqual(data["adrs"], [])
            self.assertEqual(data["downstream"], [])
            self.assertTrue(any("no git history" in warning for warning in data["warnings"]))

    def test_no_evidence_never_says_unaffected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage is 3.\n")
            commit(root, "one")
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage is 4.\n")
            commit(root, "two")
            result = run(root, "--gdd", "design/gdd/combat.md")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("no evidence found", result.stdout)
            self.assertNotIn("unaffected", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
