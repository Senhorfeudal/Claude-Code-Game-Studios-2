"""Structured change digest for /propagate-design-change.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_change_digest.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/change-digest.py"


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
    git(root, "config", "user.name", "Change Digest Test")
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


def digest(root: Path, *args: str) -> dict:
    result = run(root, "--gdd", "design/gdd/combat.md", "--json", *args)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class ChangeDigestTests(unittest.TestCase):
    def test_number_changed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage per hit is 10.\n")
            commit(root, "one")
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage per hit is 25.\n")
            commit(root, "two")
            data = digest(root)
            self.assertTrue(data["history"])
            self.assertEqual(data["range"], "HEAD~1..HEAD")
            self.assertEqual(data["changed_sections"], ["Damage"])
            self.assertEqual(len(data["entries"]), 1)
            entry = data["entries"][0]
            self.assertEqual(entry["section"], "Damage")
            self.assertEqual(entry["before"], "Damage per hit is 10.")
            self.assertEqual(entry["after"], "Damage per hit is 25.")
            self.assertEqual(entry["numbers"], [{"old": "10", "new": "25"}])
            self.assertIn("10 → 25", data["key_changes"][0])
            text = run(root, "--gdd", "design/gdd/combat.md").stdout
            self.assertIn("10 → 25", text)
            self.assertNotIn("unaffected", text.lower())

    def test_rule_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(
                root,
                "design/gdd/combat.md",
                "# Combat\n\n## Rules\n\n- Critical hits double damage.\n- Damage is 10.\n",
            )
            commit(root, "one")
            write(root, "design/gdd/combat.md", "# Combat\n\n## Rules\n\n- Damage is 10.\n")
            commit(root, "two")
            data = digest(root)
            self.assertEqual(len(data["entries"]), 1)
            entry = data["entries"][0]
            self.assertEqual(entry["section"], "Rules")
            self.assertEqual(entry["before"], "- Critical hits double damage.")
            self.assertEqual(entry["after"], "")
            text = run(root, "--gdd", "design/gdd/combat.md").stdout
            self.assertIn("rule removed", text)

    def test_backticked_identifier_changed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(
                root,
                "design/gdd/combat.md",
                "# Combat\n\n## Speed\n\nMovement uses `walk_speed` = 3.\n",
            )
            commit(root, "one")
            write(
                root,
                "design/gdd/combat.md",
                "# Combat\n\n## Speed\n\nMovement uses `run_speed` = 3.\n",
            )
            commit(root, "two")
            data = digest(root)
            self.assertEqual(len(data["entries"]), 1)
            entry = data["entries"][0]
            self.assertEqual(entry["section"], "Speed")
            self.assertIn("walk_speed", entry["identifiers"])
            self.assertIn("run_speed", entry["identifiers"])
            self.assertIn("walk_speed → run_speed", data["key_changes"][0])

    def test_registry_entry_touched_lists_referenced_by(self):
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
            data = digest(root)
            self.assertTrue(data["registry_populated"])
            self.assertEqual(len(data["registry_entries"]), 1)
            entry = data["registry_entries"][0]
            self.assertEqual(entry["name"], "slime")
            self.assertEqual(entry["referenced_by"], ["design/gdd/inventory.md"])
            self.assertIn("health=5", entry["matched"])

    def test_no_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_repo(root)
            write(root, "README.md", "# Project\n")
            commit(root, "one")
            write(root, "design/gdd/combat.md", "# Combat\n\n## Damage\n\nDamage is 10.\n")
            result = run(root, "--gdd", "design/gdd/combat.md", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertFalse(data["history"])
            self.assertEqual(data["entries"], [])
            self.assertTrue(any("no git history" in warning for warning in data["warnings"]))
            text = run(root, "--gdd", "design/gdd/combat.md").stdout
            self.assertIn("no git history", text)
            self.assertNotIn("unaffected", text.lower())


if __name__ == "__main__":
    unittest.main()
