"""Next-step ledger: run history for /next-step recommendations.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_next_step_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/next-step-ledger.py"


def write_run(root: Path, name: str, **fields) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fields), encoding="utf-8")
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def ledger(root: Path) -> dict:
    path = root / "production/session-state/next-step-ledger.json"
    return json.loads(path.read_text(encoding="utf-8"))


class NextStepLedgerTests(unittest.TestCase):
    def record(self, root: Path, name: str, **fields) -> subprocess.CompletedProcess:
        result = run(
            "record",
            "--json-file",
            str(write_run(root, name, **fields)),
            "--root",
            str(root),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_record_and_diff_stage_action_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(
                root,
                "run-1.json",
                date="2026-12-13",
                stage="Production",
                workflow="standard",
                step="implement",
                action="/dev-story story-002.md",
                crew=["gameplay-programmer", "qa-tester"],
                blocked="no",
                gate_warning="",
            )
            self.record(
                root,
                "run-2.json",
                date="2026-12-14",
                stage="Polish",
                workflow="standard",
                step="story-done",
                action="/story-done story-002.md",
                crew=["qa-lead", "qa-tester"],
                blocked="no",
                gate_warning="",
            )
            self.assertEqual(len(ledger(root)["runs"]), 2)
            result = run("diff", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Stage:   Production → Polish", result.stdout)
            self.assertIn(
                "Action:  /dev-story story-002.md → /story-done story-002.md",
                result.stdout,
            )
            self.assertIn("owner gameplay-programmer → qa-lead", result.stdout)
            self.assertIn("+qa-lead", result.stdout)
            self.assertIn("-gameplay-programmer", result.stdout)

    def test_diff_reports_newly_blocked_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(
                root, "run-1.json", date="2026-12-13", stage="Production",
                action="/dev-story story-002.md", blocked="no",
            )
            self.record(
                root, "run-2.json", date="2026-12-14", stage="Production",
                action="/dev-story story-002.md", blocked="yes",
            )
            result = run("diff", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Blocked: newly blocked (no → yes)", result.stdout)
            self.assertLess(
                result.stdout.index("Blocked: newly blocked"),
                result.stdout.index("Stage:"),
                "a newly blocked run must be reported first",
            )

    def test_diff_reports_unblocked(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(root, "run-1.json", date="2026-12-13", blocked="yes")
            self.record(root, "run-2.json", date="2026-12-14", blocked="no")
            result = run("diff", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Blocked: unblocked (yes → no)", result.stdout)
            self.assertNotIn("newly blocked", result.stdout)

    def test_diff_needs_two_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(root, "run-1.json", date="2026-12-14", action="/prototype")
            result = run("diff", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Nothing to diff yet", result.stdout)

    def test_status_counts_consecutive_same_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index in range(3):
                self.record(
                    root,
                    f"run-{index}.json",
                    date=f"2026-12-1{index}",
                    stage="Production",
                    workflow="minimal",
                    step="implement",
                    action="/dev-story story-002.md",
                    crew=["gameplay-programmer"],
                    blocked="no",
                )
            result = run("status", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Stage: Production", result.stdout)
            self.assertIn("Action: /dev-story story-002.md", result.stdout)
            self.assertIn("Same action 3 run(s) in a row", result.stdout)
            self.assertIn("may be stuck", result.stdout)

    def test_status_resets_when_action_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(root, "run-1.json", date="2026-12-13", action="/dev-story a.md")
            self.record(root, "run-2.json", date="2026-12-14", action="/story-done a.md")
            result = run("status", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Same action 1 run(s) in a row", result.stdout)
            self.assertNotIn("may be stuck", result.stdout)

    def test_record_fills_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(root, "run.json", action="/prototype")
            saved = ledger(root)["runs"][0]
            self.assertEqual(saved["blocked"], "no")
            self.assertEqual(saved["crew"], [])
            self.assertEqual(saved["stage"], "")
            self.assertRegex(saved["date"], r"^\d{4}-\d{2}-\d{2}$")

    def test_record_rejects_an_unknown_blocked_value(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(
                "record",
                "--json-file",
                str(write_run(root, "run.json", blocked="maybe")),
                "--root",
                str(root),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("blocked must be yes or no", result.stderr)

    def test_status_json_reports_the_streak(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.record(root, "run-1.json", date="2026-12-13", action="/dev-story a.md")
            self.record(root, "run-2.json", date="2026-12-14", action="/dev-story a.md")
            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["same_action_streak"], 2)
            self.assertEqual(data["latest"]["action"], "/dev-story a.md")


if __name__ == "__main__":
    unittest.main()
