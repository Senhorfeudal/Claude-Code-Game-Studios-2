"""Contract checks for the /story-done Phase 7 report.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_done_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-done-check.py"


def make_report(
    verdict="COMPLETE",
    criteria=(("[x]", "Jump works", "tests/unit/jump_test.gd"),),
    declared=None,
    traceability=None,
    reviewed_by="lead-programmer",
    own_calls=("- none beyond the design",),
    required="Logic unit test",
    found="YES \u2014 tests/unit/jump_test.gd",
    deviations=("- NONE",),
    same_seed="N/A",
):
    passed = sum(1 for mark, _, _ in criteria if mark == "[x]")
    total = len(criteria)
    x, y = declared if declared is not None else (passed, total)
    lines = [
        "## Story Done: Jump",
        "**Story**: production/epics/core/story-001.md \u00b7 **Type**: Logic \u00b7 **Date**: 2026-12-14",
        "",
        f"### Acceptance Criteria: {x}/{y} passing",
    ]
    for mark, text, how in criteria:
        lines.append(f"- {mark} {text} \u2014 {how}")
    lines += ["", "### Traceability", "| Criterion | Covered by | Status |", "|---|---|---|"]
    if traceability is None:
        for index, (_, _, how) in enumerate(criteria, 1):
            lines.append(f"| AC-{index} | {how} | COVERED |")
    else:
        lines.extend(traceability)
    lines += [
        "",
        "### Test Evidence",
        f"**Required**: {required}",
        f"**Found**: {found}",
        f"**Same-seed run**: {same_seed}",
        "",
        "### Deviations",
        *((deviations,) if isinstance(deviations, str) else deviations),
        "",
        "### Own calls",
        *((own_calls,) if isinstance(own_calls, str) else own_calls),
        "",
        "### Review",
        f"**Reviewed by**: {reviewed_by}",
        "",
        f"### Verdict: {verdict}",
    ]
    return "\n".join(lines) + "\n"


def make_story(status="Complete", notes=True, criteria="1/1"):
    lines = ["# Story 001: Jump", "", f"> **Status**: {status}", ""]
    if notes:
        lines += [
            "## Completion Notes",
            "**Completed**: 2026-12-14",
            f"**Criteria**: {criteria} passing (none deferred)",
        ]
    return "\n".join(lines) + "\n"


def check(text, *args):
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "report.md"
        path.write_text(text, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--report", str(path), "--json", *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return result


def errors(data):
    return [row for row in data["rows"] if row["status"] == "error"]


class StoryDoneCheckTests(unittest.TestCase):
    def test_complete_with_failing_criterion(self):
        text = make_report(
            verdict="COMPLETE",
            criteria=(
                ("[x]", "Jump works", "tests/unit/jump_test.gd"),
                ("[ ]", "Menu opens", "FAILS: crashes on open"),
            ),
        )
        result = check(text, "--strict")
        self.assertEqual(result.returncode, 1, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(any(row["check"] == "verdict-precedence" for row in errors(data)))

    def test_complete_with_pending_own_call(self):
        text = make_report(
            own_calls=("- Coins fall at 70 a second (data/config.json) \u2014 pending",)
        )
        result = check(text, "--strict")
        self.assertEqual(result.returncode, 1, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(any(row["check"] == "own-calls" for row in errors(data)))

    def test_criteria_count_mismatch(self):
        text = make_report(declared=(3, 3))
        result = check(text)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(any(row["check"] == "criteria-count" for row in errors(data)))

    def test_traceability_missing_a_criterion(self):
        text = make_report(
            criteria=(
                ("[x]", "Jump works", "tests/unit/jump_test.gd"),
                ("[x]", "Menu opens", "tests/unit/menu_test.gd"),
            ),
            traceability=["| AC-1 | tests/unit/jump_test.gd | COVERED |"],
        )
        result = check(text)
        data = json.loads(result.stdout)
        self.assertTrue(any(row["check"] == "traceability" for row in errors(data)))

    def test_clean_report_passes(self):
        result = check(make_report(), "--strict")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(errors(data), [])
        self.assertEqual(data["counts"]["error"], 0)

    def test_story_completion_notes_must_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            story = Path(temporary) / "story-001.md"
            story.write_text(make_story(status="Complete", criteria="2/2"), encoding="utf-8")
            result = check(make_report(), "--story", str(story))
            data = json.loads(result.stdout)
            self.assertTrue(any(row["check"] == "story-notes" for row in errors(data)))
            self.assertFalse(any(row["check"] == "story-status" for row in errors(data)))

    def test_complete_status_requires_a_closing_verdict(self):
        with tempfile.TemporaryDirectory() as temporary:
            story = Path(temporary) / "story-001.md"
            story.write_text(make_story(status="Complete", notes=False), encoding="utf-8")
            text = make_report(
                verdict="NOT ASSESSED",
                criteria=(("[?]", "Sound plays", "UNTESTED"),),
            )
            result = check(text, "--story", str(story))
            data = json.loads(result.stdout)
            self.assertTrue(any(row["check"] == "story-status" for row in errors(data)))


if __name__ == "__main__":
    unittest.main()
