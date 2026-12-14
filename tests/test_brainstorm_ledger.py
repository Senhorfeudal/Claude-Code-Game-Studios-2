"""Concept record for /brainstorm: record, show and diff.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_brainstorm_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/brainstorm-ledger.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class BrainstormLedgerTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def record(self, *args: str) -> subprocess.CompletedProcess:
        result = run(self.root, "record", "--slug", "pixel-heist", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def show(self) -> dict:
        result = run(self.root, "show", "--slug", "pixel-heist", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def diff(self) -> dict:
        result = run(self.root, "diff", "--slug", "pixel-heist", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_record_and_show(self):
        self.record("--kind", "game", "--answer", "genre=roguelike", "--phase", "concept")
        record_path = self.root / "production/session-state/brainstorm-pixel-heist.json"
        self.assertTrue(record_path.is_file())
        data = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual(data["concept"], "pixel-heist")
        self.assertEqual(data["kind"], "game")
        self.assertEqual(
            data["answers"], [{"key": "genre", "value": "roguelike", "source": "user"}]
        )
        self.assertEqual(data["phases_done"], ["concept"])
        self.assertEqual(data["status"], "open")
        # The record never lives under design/, which other skills glob.
        self.assertFalse((self.root / "design/brainstorm-pixel-heist.json").exists())

        shown = self.show()
        self.assertEqual(shown["answers"], data["answers"])
        text = run(self.root, "show", "--slug", "pixel-heist")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("pixel-heist", text.stdout)
        self.assertIn("[user] genre: roguelike", text.stdout)
        self.assertIn("Phases: concept", text.stdout)

    def test_kind_change_is_a_diff_change(self):
        self.record("--kind", "game")
        self.record("--kind", "app/tool")
        data = self.diff()
        self.assertEqual(data["changes"][0]["field"], "kind")
        self.assertEqual(data["changes"][0]["before"], "game")
        self.assertEqual(data["changes"][0]["after"], "app/tool")
        text = run(self.root, "diff", "--slug", "pixel-heist")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("kind: game → app/tool", text.stdout)

    def test_answer_change_and_phase_addition(self):
        self.record("--kind", "game", "--answer", "genre=roguelike", "--phase", "concept")
        self.record("--answer", "genre=puzzle", "--phase", "shape")
        changes = {change["field"]: change for change in self.diff()["changes"]}
        self.assertEqual(changes["answer:genre"]["before"], "roguelike")
        self.assertEqual(changes["answer:genre"]["after"], "puzzle")
        self.assertEqual(changes["phase"]["after"], "shape")
        text = run(self.root, "diff", "--slug", "pixel-heist")
        self.assertIn("answer genre: roguelike → puzzle", text.stdout)
        self.assertIn("phase: + shape", text.stdout)

    def test_answer_added_removed_and_source_change(self):
        self.record("--kind", "game", "--answer", "genre=roguelike", "--answer", "engine=web")
        self.record("--answer", "engine=godot", "--source", "inferred")
        changes = {change["field"]: change for change in self.diff()["changes"]}
        self.assertEqual(changes["answer:engine"]["before_source"], "user")
        self.assertEqual(changes["answer:engine"]["source"], "inferred")

        self.record("--answer", "platform=mobile", "--drop-answer", "genre")
        changes = {change["field"]: change for change in self.diff()["changes"]}
        self.assertEqual(changes["answer:platform"]["after"], "mobile")
        self.assertEqual(changes["answer:genre"]["before"], "roguelike")
        self.assertIsNone(changes["answer:genre"]["after"])

    def test_record_requires_kind_to_create(self):
        result = run(self.root, "record", "--slug", "pixel-heist", "--answer", "genre=roguelike")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--kind", result.stderr)

    def test_show_unknown_record_is_an_error(self):
        result = run(self.root, "show", "--slug", "missing")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no record", result.stderr)


if __name__ == "__main__":
    unittest.main()
