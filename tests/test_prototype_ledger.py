"""Prototype run ledger for /prototype: record, show and diff.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_prototype_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/prototype-ledger.py"
SLUG = "pixel-heist"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class PrototypeLedgerTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def record(self, *args: str) -> subprocess.CompletedProcess:
        result = run(self.root, "record", "--slug", SLUG, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def ledger(self) -> dict:
        path = self.root / f"production/prototypes/{SLUG}.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def show(self) -> dict:
        result = run(self.root, "show", "--slug", SLUG, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def diff(self) -> dict:
        result = run(self.root, "diff", "--slug", SLUG, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_record_and_show(self):
        self.record(
            "--idea", "a heist roguelike",
            "--kind", "game",
            "--answer", "What genre?=roguelike",
            "--file", "prototypes/pixel-heist/index.html",
            "--evidence", "prototypes/pixel-heist/evidence/shot.png",
            "--verdict", "PROCEED",
            "--reason", "the loop is fun after one minute",
        )
        data = self.ledger()
        self.assertEqual(data["slug"], SLUG)
        self.assertEqual(data["idea"], "a heist roguelike")
        self.assertEqual(data["kind"], "game")
        self.assertEqual(
            data["questions"], [{"question": "What genre?", "answer": "roguelike"}]
        )
        self.assertEqual(data["files"], ["prototypes/pixel-heist/index.html"])
        self.assertEqual(data["evidence"][0]["kind"], "screenshot")
        self.assertEqual(data["verdict"], "PROCEED")
        self.assertEqual(data["verdict_reason"], "the loop is fun after one minute")
        self.assertEqual(len(data["iterations"]), 1)

        shown = self.show()
        self.assertEqual(shown["questions"], data["questions"])
        self.assertEqual(shown["verdict"], "PROCEED")

        text = run(self.root, "show", "--slug", SLUG)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("pixel-heist", text.stdout)
        self.assertIn("What genre? → roguelike", text.stdout)
        self.assertIn("Verdict: PROCEED", text.stdout)
        self.assertIn("shot.png (screenshot", text.stdout)

    def test_verdict_change_is_improved_or_regressed(self):
        self.record("--idea", "a heist roguelike")
        self.assertEqual(self.ledger()["verdict"], "NOT ASSESSED")

        self.record("--verdict", "PIVOT", "--reason", "the loop is unclear")
        change = self.diff()["changes"][0]
        self.assertEqual(change["field"], "verdict")
        self.assertEqual(change["before"], "NOT ASSESSED")
        self.assertEqual(change["after"], "PIVOT")
        self.assertEqual(change["direction"], "improved")

        self.record("--verdict", "PROCEED", "--reason", "the loop is fun")
        change = self.diff()["changes"][0]
        self.assertEqual(change["before"], "PIVOT")
        self.assertEqual(change["after"], "PROCEED")
        self.assertEqual(change["direction"], "improved")

        self.record("--verdict", "KILL", "--reason", "nobody retries")
        change = self.diff()["changes"][0]
        self.assertEqual(change["before"], "PROCEED")
        self.assertEqual(change["after"], "KILL")
        self.assertEqual(change["direction"], "regressed")

        text = run(self.root, "diff", "--slug", SLUG)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("verdict: PROCEED → KILL (regressed)", text.stdout)

    def test_file_and_evidence_changes(self):
        self.record(
            "--idea", "a heist roguelike",
            "--file", "prototypes/pixel-heist/index.html",
            "--file", "prototypes/pixel-heist/old.js",
            "--evidence", "prototypes/pixel-heist/evidence/shot.png",
        )
        self.record(
            "--file", "prototypes/pixel-heist/game.js",
            "--drop-file", "prototypes/pixel-heist/old.js",
            "--evidence", "prototypes/pixel-heist/evidence/run.log",
        )

        changes = self.diff()["changes"]
        files = {(change["before"], change["after"]) for change in changes if change["field"] == "file"}
        self.assertIn((None, "prototypes/pixel-heist/game.js"), files)
        self.assertIn(("prototypes/pixel-heist/old.js", None), files)
        evidence = [change["after"] for change in changes if change["field"] == "evidence"]
        self.assertEqual(evidence, ["prototypes/pixel-heist/evidence/run.log"])

        kinds = {item["path"]: item["kind"] for item in self.ledger()["evidence"]}
        self.assertEqual(kinds["prototypes/pixel-heist/evidence/run.log"], "run")

        text = run(self.root, "diff", "--slug", SLUG)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("file added: `prototypes/pixel-heist/game.js`", text.stdout)
        self.assertIn("file removed: `prototypes/pixel-heist/old.js`", text.stdout)
        self.assertIn("evidence added: `prototypes/pixel-heist/evidence/run.log`", text.stdout)

    def test_question_changed_and_added(self):
        self.record("--idea", "a heist roguelike", "--answer", "What is the loop?=steal")
        self.record(
            "--answer", "What is the loop?=steal and escape",
            "--answer", "Who is the rival?=a guard",
        )

        changes = self.diff()["changes"]
        changed = next(
            change for change in changes if change["field"] == "question" and change["before"] is not None
        )
        self.assertEqual(changed["question"], "What is the loop?")
        self.assertEqual(changed["before"], "steal")
        self.assertEqual(changed["after"], "steal and escape")
        added = next(
            change for change in changes if change["field"] == "question" and change["before"] is None
        )
        self.assertEqual(added["question"], "Who is the rival?")
        self.assertEqual(added["after"], "a guard")

        text = run(self.root, "diff", "--slug", SLUG)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn('question changed: "What is the loop?": steal → steal and escape', text.stdout)
        self.assertIn('question added: "Who is the rival?" → a guard', text.stdout)

    def test_record_requires_idea_to_create(self):
        result = run(self.root, "record", "--slug", SLUG, "--answer", "q=a")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--idea", result.stderr)

    def test_verdict_needs_reason(self):
        result = run(self.root, "record", "--slug", SLUG, "--idea", "x", "--verdict", "PROCEED")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--reason", result.stderr)

    def test_show_unknown_ledger_is_an_error(self):
        result = run(self.root, "show", "--slug", "missing")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no ledger", result.stderr)


if __name__ == "__main__":
    unittest.main()
