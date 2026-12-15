"""Deterministic conflict mining for /consistency-check Phase 3.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_conflict_miner.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/conflict-miner.py"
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
    value: 40
    added: 2026-03-26
    revised: ""

  # a quoted name must parse too
  - name: "slime"
    status: active
    source: design/gdd/combat.md
    referenced_by:
      - design/gdd/combat.md
    value: 10
    added: 2026-03-26
    revised: ""

  - name: ghost
    status: active
    source: design/gdd/ui.md
    value: 5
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


class ConflictMinerTests(unittest.TestCase):
    def test_two_values_conflict_with_severity_and_authoritative_gdd(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "> **Status**: Approved\n\ngoblin has 40 health\n")
            write_gdd(root, "economy.md", "> **Status**: Approved\n\ngoblin bounty: 60 gold\n")
            data = run_json(root)
            goblin = rows(data)["goblin"]
            self.assertEqual(goblin["status"], "conflict")
            self.assertEqual(goblin["severity"], "blocking")
            self.assertEqual(goblin["registry_value"], 40)
            self.assertEqual(goblin["authoritative"], "design/gdd/combat.md")
            self.assertEqual(goblin["values"], [40, 60])
            citations = {(item["gdd"], item["line"], item["value"]) for item in goblin["citations"]}
            self.assertIn(("design/gdd/combat.md", 3, 40), citations)
            self.assertIn(("design/gdd/economy.md", 3, 60), citations)
            self.assertEqual(data["counts"]["conflicts"], 1)
            self.assertEqual(data["counts"]["blocking"], 1)
            self.assertEqual(data["counts"]["warning"], 0)

    def test_unapproved_source_makes_the_conflict_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "> **Status**: Approved\n\ngoblin has 40 health\n")
            write_gdd(root, "economy.md", "> **Status**: In Review\n\ngoblin bounty: 60 gold\n")
            data = run_json(root)
            goblin = rows(data)["goblin"]
            self.assertEqual(goblin["status"], "conflict")
            self.assertEqual(goblin["severity"], "warning")
            self.assertEqual(data["counts"]["warning"], 1)

    def test_consistent_entity_is_counted_not_listed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "slime has 10 health\n")
            data = run_json(root)
            slime = rows(data)["slime"]
            self.assertEqual(slime["status"], "consistent")
            self.assertEqual(slime["values"], [10])
            self.assertEqual(data["counts"]["consistent"], 1)
            self.assertEqual(data["counts"]["conflicts"], 0)
            self.assertEqual(data["conflicts"], [])

    def test_no_mention_is_counted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "slime has 10 health\n")
            data = run_json(root, "--entity", "ghost")
            ghost = rows(data)["ghost"]
            self.assertEqual(ghost["status"], "no-mention")
            self.assertEqual(ghost["citations"], [])
            self.assertEqual(data["counts"]["no_mention"], 1)

    def test_date_and_tr_id_are_not_read_as_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(
                root,
                "entities:\n"
                "  - name: imp\n"
                "    status: active\n"
                "    source: design/gdd/combat.md\n"
                "    value: 7\n",
            )
            write_gdd(root, "combat.md", "imp has 7 hp\n")
            write_gdd(root, "ui.md", "2026-03-26 imp TR-ui-002\n")
            data = run_json(root)
            imp = rows(data)["imp"]
            self.assertEqual(imp["status"], "consistent")
            self.assertEqual(imp["values"], [7])
            values = [item["value"] for item in imp["citations"] if item["value"] is not None]
            self.assertEqual(values, [7])

    def test_empty_registry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root, "entities: []\nitems: []\nformulas: []\nconstants: []\n")
            result = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("registry empty: nothing to mine", result.stdout)
            data = run_json(root)
            self.assertEqual(data["counts"]["entries"], 0)
            self.assertEqual(data["conflicts"], [])

    def test_entity_filter_narrows_and_unknown_name_exits_3(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(root)
            write_gdd(root, "combat.md", "goblin has 40 health\nslime has 10 health\n")
            data = run_json(root, "--entity", "slime")
            self.assertEqual(set(rows(data)), {"slime"})
            result = run(root, "--entity", "dragon")
            self.assertEqual(result.returncode, 3)
            self.assertIn("NOT_FOUND dragon", result.stdout)

    def test_miner_never_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry = setup(root)
            gdd = write_gdd(root, "combat.md", "goblin has 40 health\n")
            write_gdd(root, "economy.md", "goblin bounty: 60 gold\n")
            before = (registry.read_bytes(), gdd.read_bytes())
            run(root)
            self.assertEqual((registry.read_bytes(), gdd.read_bytes()), before)


if __name__ == "__main__":
    unittest.main()
