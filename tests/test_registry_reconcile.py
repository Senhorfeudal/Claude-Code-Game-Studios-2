"""Entity-registry reconciliation for /consistency-check Phase 6.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_registry_reconcile.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/registry-reconcile.py"
REGISTRY = "design/registry/entities.yaml"

REGISTRY_TEXT = """version: 1
last_updated: ""

entities:
  - name: goblin
    status: active
    source: design/gdd/combat.md
    referenced_by:
      - design/gdd/combat.md
      - design/gdd/economy.md
    health: 40  # base value
    added: 2026-03-26
    revised: ""

  - name: slime
    status: active
    source: design/gdd/combat.md
    referenced_by:
      - design/gdd/combat.md
    health: 10
    added: 2026-03-26
    revised: ""

items: []
"""


def setup(root: Path, registry: str = REGISTRY_TEXT) -> Path:
    path = root / REGISTRY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(registry, encoding="utf-8")
    return path


def write_gdd(root: Path, name: str, text: str) -> Path:
    path = root / "design/gdd" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(root: Path, *args: str) -> dict:
    result = run(root, "--json", *args)
    if result.returncode not in (0, 3):
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def rows(data: dict) -> dict[str, dict]:
    return {row["name"]: row for row in data["entries"]}


class RegistryReconcileTests(unittest.TestCase):
    def test_registry_stale_proposal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "goblin has 55 health\n")
            write_gdd(root, "economy.md", "goblin bounty: 55 gold\n")
            data = run_json(root)
            goblin = rows(data)["goblin"]
            self.assertEqual(goblin["status"], "registry-stale")
            self.assertEqual(goblin["attribute"], "health")
            self.assertEqual(goblin["registry_value"], 40)
            self.assertEqual(goblin["gdd_values"], [55])
            self.assertEqual(goblin["proposal"]["from"], "design/gdd/combat.md:1")
            diff = "\n".join(goblin["proposal"]["diff"])
            self.assertIn("-    health: 40  # base value", diff)
            self.assertIn("+    health: 55  # base value", diff)
            self.assertIn("+    # was 40 (from design/gdd/combat.md:1)", diff)
            self.assertIn(f"+    revised: {date.today().isoformat()}", diff)
            self.assertEqual(data["counts"]["registry-stale"], 1)

    def test_gdd_conflict_is_never_written(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = setup(root)
            before = path.read_bytes()
            write_gdd(root, "combat.md", "goblin has 55 health\n")
            write_gdd(root, "economy.md", "goblin has 60 health\n")
            data = run_json(root)
            goblin = rows(data)["goblin"]
            self.assertEqual(goblin["status"], "gdd-conflict")
            self.assertEqual(sorted(goblin["gdd_values"]), [55, 60])
            self.assertIsNone(goblin["proposal"])
            result = run(root, "--write", "--yes")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(path.read_bytes(), before)

    def test_no_gdd_mention(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "goblin has 40 health\n")
            data = run_json(root, "--entity", "slime")
            slime = rows(data)["slime"]
            self.assertEqual(slime["status"], "no-gdd-mention")
            self.assertEqual(slime["citations"], [])
            self.assertEqual(data["counts"]["no-gdd-mention"], 1)

    def test_write_without_yes_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = setup(root)
            before = path.read_bytes()
            write_gdd(root, "combat.md", "goblin has 55 health\n")
            result = run(root, "--write")
            self.assertEqual(result.returncode, 2)
            self.assertIn("needs --yes", result.stderr)
            self.assertEqual(path.read_bytes(), before)

    def test_write_yes_updates_value_revised_and_keeps_comments_and_endings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = setup(root, REGISTRY_TEXT.replace("\n", "\r\n"))
            gdd = write_gdd(root, "combat.md", "goblin has 55 health\n")
            gdd_before = gdd.read_bytes()
            result = run(root, "--write", "--yes")
            self.assertEqual(result.returncode, 0, result.stderr)
            content = path.read_bytes()
            self.assertNotIn(b"\n", content.replace(b"\r\n", b""))
            text = content.decode("utf-8")
            self.assertIn("health: 55  # base value", text)
            self.assertIn("# was 40 (from design/gdd/combat.md:1)", text)
            self.assertIn(f"revised: {date.today().isoformat()}", text)
            self.assertIn("health: 10", text)  # untouched entry
            self.assertLess(text.index("name: goblin"), text.index("name: slime"))
            self.assertEqual(gdd.read_bytes(), gdd_before)


if __name__ == "__main__":
    unittest.main()
