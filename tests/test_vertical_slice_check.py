"""Report contract for /vertical-slice Phase 6.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_vertical_slice_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/vertical-slice-check.py"

BASE = """# Vertical Slice Report: Combat Loop

## Validation Question
Does a player, starting from nothing, experience the core fantasy in 5 minutes?

Answer: yes — the tester reached the boss in 4 minutes without guidance.

## Scope Built
**Systems included:**
- combat: built
- enemy ai: built
- hud: cut — not needed for the loop

## Build Velocity Log
| Day | Completed |
|-----|-----------|
| Day 1 | combat |
| Day 2 | enemy ai |

## Playtest Results
- 2026-12-13: one tester cleared the loop and found the dodge on their own

## Observations
The dodge read well; the boss telegraph was missed twice.

## Recommendation: PROCEED
The player experienced the core fantasy in 4 minutes and the team built the loop in 6 days.

## Lessons Learned
- The HUD was not needed before the loop was fun.
"""


def run(root: Path, report: str, *args: str) -> subprocess.CompletedProcess:
    path = root / "report.md"
    path.write_text(report, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(path), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def data(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout or "{}")


def checks(result: subprocess.CompletedProcess) -> list[str]:
    return [problem["check"] for problem in data(result)["problems"]]


class VerticalSliceCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_proceed_without_playtest_is_an_error(self):
        report = BASE.replace(
            "- 2026-12-13: one tester cleared the loop and found the dodge on their own\n", ""
        )
        result = run(self.root, report)
        self.assertIn("verdict-playtest", checks(result))

    def test_kill_without_reason_is_an_error(self):
        report = BASE.replace("## Recommendation: PROCEED", "## Recommendation: KILL")
        result = run(self.root, report)
        self.assertIn("verdict-kill", checks(result))

    def test_scope_item_without_status_is_an_error(self):
        report = BASE.replace("- combat: built", "- combat")
        result = run(self.root, report)
        problems = data(result)["problems"]
        self.assertIn("scope-item", [problem["check"] for problem in problems])
        scope = next(problem for problem in problems if problem["check"] == "scope-item")
        self.assertGreater(scope["line"], 0)

    def test_unanswered_question_is_an_error(self):
        report = BASE.replace(
            "Answer: yes — the tester reached the boss in 4 minutes without guidance.\n", ""
        )
        result = run(self.root, report)
        self.assertIn("question-answer", checks(result))

    def test_clean_report_passes_strict(self):
        result = run(self.root, BASE, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(data(result)["counts"]["error"], 0)
        self.assertEqual(data(result)["verdict"], "PROCEED")

    def test_json_problems_carry_line_numbers(self):
        report = BASE.replace("- combat: built", "- combat")
        result = run(self.root, report)
        problems = data(result)["problems"]
        self.assertTrue(problems)
        self.assertTrue(all("line" in problem for problem in problems), problems)


if __name__ == "__main__":
    unittest.main()
