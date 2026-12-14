"""Evidence verification for a /vertical-slice ledger.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_vertical_slice_evidence.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/vertical-slice-evidence.py"


def make_run(**fields) -> dict:
    run = {
        "slice": "combat-loop",
        "date": "2026-12-14",
        "validation_question": "Does a player experience the core fantasy in 5 minutes?",
        "scope_items": ["combat", "enemy ai"],
        "built_items": ["combat", "enemy ai"],
        "playtests": [
            {
                "date": "2026-12-13",
                "findings": "one tester cleared the loop",
                "evidence": "production/qa/evidence/combat-loop/playtest.png",
            }
        ],
        "verdict": "PROCEED",
        "mode": "full",
    }
    run.update(fields)
    return run


def write_ledger(root: Path, run: dict, name: str = "combat-loop") -> Path:
    path = root / "production/vertical-slices" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"slice": name, "runs": [run]}), encoding="utf-8")
    return path


def write_file(root: Path, relative: str, text: str = "evidence") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, slice_name: str = "combat-loop", *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--slice", slice_name, "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def data(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout or "{}")


def checks(result: subprocess.CompletedProcess) -> list[str]:
    return [row["check"] for row in data(result)["rows"] if row["status"] == "error"]


class VerticalSliceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        write_file(self.root, "production/qa/evidence/combat-loop/playtest.png")

    def tearDown(self):
        self.temporary.cleanup()

    def test_playtest_without_evidence_file_is_an_error(self):
        write_ledger(
            self.root,
            make_run(
                playtests=[
                    {
                        "date": "2026-12-13",
                        "findings": "cleared the loop",
                        "evidence": "production/qa/evidence/combat-loop/missing.png",
                    }
                ]
            ),
        )
        result = run(self.root)
        self.assertIn("playtest", checks(result))
        self.assertIn("evidence path does not exist", result.stdout)

    def test_proceed_with_unbuilt_scope_item_is_an_error(self):
        write_ledger(self.root, make_run(built_items=["combat"]))
        result = run(self.root)
        self.assertIn("verdict", checks(result))
        self.assertIn("PROCEED with scope item(s) not built and not cut", result.stdout)

    def test_same_seed_not_accepted_is_an_error(self):
        write_file(self.root, "production/qa/evidence/grow-combat/replay.args", "stop\t200\n")
        write_ledger(self.root, make_run(same_seed="CHANGED, not accepted"))
        result = run(self.root)
        self.assertIn("grow", checks(result))
        self.assertIn("CHANGED, not accepted", result.stdout)

    def test_kill_without_reason_is_an_error(self):
        write_ledger(self.root, make_run(verdict="KILL"))
        result = run(self.root)
        self.assertIn("verdict", checks(result))
        self.assertIn("KILL without a reason", result.stdout)

    def test_clean_slice_passes_strict(self):
        write_ledger(self.root, make_run())
        result = run(self.root, "combat-loop", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(data(result)["counts"]["error"], 0)
        self.assertEqual(data(result)["playtests"][0]["images"], 1)

    def test_same_seed_accepted_and_reasoned_pivot_are_clean(self):
        write_file(self.root, "production/qa/evidence/grow-combat/replay.args", "stop\t200\n")
        write_ledger(
            self.root,
            make_run(
                verdict="PIVOT",
                reason="the boss fight is not readable at this camera distance",
                same_seed="SAME",
            ),
        )
        result = run(self.root, "combat-loop", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(data(result)["counts"]["error"], 0)


if __name__ == "__main__":
    unittest.main()
