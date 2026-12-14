"""Contract validation for a /story-readiness Phase 6 report.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_readiness_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-readiness-check.py"
STORY = "production/epics/core/combat/story-001-hitbox.md"

GROUPS = (
    "Design Completeness: Requirement traced\n"
    "Architecture Completeness: N/A at minimal (ADR status checked)\n"
    "Scope Clarity: Estimate\n"
    "Open Questions: none\n"
    "Asset References: no asset references\n"
    "Definition of Done: Type declared\n"
)

CLOSING = (
    "Review: QL-STORY-READY skipped — Solo mode\n"
    f"Next step: /dev-story {STORY}\n"
    "Files changed: none\n"
)


def block(verdict: str, gaps: str = "None.", groups: str = GROUPS) -> str:
    return (
        "## Story Readiness: Combat Hitbox\n"
        f"File: {STORY}\n"
        f"Verdict: {verdict}\n\n"
        "### Passing Checks (12/18)\n"
        f"{groups}\n"
        "### Gaps\n"
        f"{gaps}\n"
        "### Blockers (if BLOCKED)\n"
        "- none\n"
    )


class StoryReadinessCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        story = self.root / STORY
        story.parent.mkdir(parents=True)
        story.write_text("# Story\n", encoding="utf-8")

    def tearDown(self):
        self.temporary.cleanup()

    def run_report(self, report: str, *args: str) -> subprocess.CompletedProcess:
        path = self.root / "report.md"
        path.write_text(report, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--report", str(path), "--json", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def checks(self, result: subprocess.CompletedProcess) -> list[str]:
        return [item["check"] for item in json.loads(result.stdout)["problems"]]

    def test_ready_with_a_gap_is_an_error(self):
        result = self.run_report(
            block("READY", gaps="- Testable: vague\n  Fix: Name the input") + CLOSING
        )
        self.assertIn("verdict-gaps", self.checks(result))

    def test_needs_work_without_gaps_is_an_error(self):
        result = self.run_report(block("NEEDS WORK") + CLOSING)
        self.assertIn("verdict-gaps", self.checks(result))

    def test_summary_counts_must_match_the_blocks(self):
        summary = (
            "## Story Readiness Summary — sprint 3 — 2026-12-14\n"
            "Ready: 0 · Needs Work: 2 · Blocked: 0 · Not Assessed: 0\n\n"
        )
        result = self.run_report(
            summary + block("NEEDS WORK", gaps="- Estimate\n  Fix: Add one") + CLOSING
        )
        self.assertIn("summary", self.checks(result))

    def test_summary_without_blocks_is_an_error(self):
        summary = (
            "## Story Readiness Summary — sprint 3\n"
            "Ready: 0 · Needs Work: 0 · Blocked: 0 · Not Assessed: 0\n"
        )
        result = self.run_report(summary + CLOSING)
        self.assertIn("summary", self.checks(result))

    def test_missing_group_is_an_error(self):
        groups = GROUPS.replace("Open Questions: none\n", "")
        result = self.run_report(block("READY", groups=groups) + CLOSING)
        self.assertIn("group", self.checks(result))

    def test_empty_fix_is_an_error(self):
        result = self.run_report(
            block("NEEDS WORK", gaps="- Estimate: unfilled\n  Fix:") + CLOSING
        )
        self.assertIn("fix", self.checks(result))

    def test_clean_report_passes(self):
        result = self.run_report(block("READY") + CLOSING, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)["problems"], [])

    def test_clean_summary_with_ready_stories_passes(self):
        summary = (
            "## Story Readiness Summary — sprint 3 — 2026-12-14\n"
            "Ready: 2 · Needs Work: 1 · Blocked: 0 · Not Assessed: 0\n\n"
            f"Ready: Combat ({STORY}), Menu\n"
            "Needs Work: Dash: no estimate\n\n"
        )
        result = self.run_report(
            summary + block("NEEDS WORK", gaps="- Estimate\n  Fix: Add one") + CLOSING
        )
        self.assertEqual(json.loads(result.stdout)["problems"], [])

    def test_strict_fails_on_errors(self):
        report = block("NEEDS WORK") + CLOSING
        self.assertEqual(self.run_report(report, "--strict").returncode, 1)
        self.assertEqual(self.run_report(report).returncode, 0)

    def test_not_assessed_must_name_what_could_not_be_read(self):
        unnamed = self.run_report(block("NOT ASSESSED") + CLOSING)
        self.assertIn("not-assessed", self.checks(unnamed))
        named = self.run_report(
            block("NOT ASSESSED: design/gdd/combat.md unreadable") + CLOSING
        )
        self.assertNotIn("not-assessed", self.checks(named))

    def test_sprint_warning_must_name_a_story(self):
        warning = (
            "WARNING: 2 Must Have stories are not ready to implement: "
            "[each with its main gap]. Fix them before the sprint starts, "
            "or replan with /sprint-plan update.\n\n"
        )
        result = self.run_report(
            warning + block("NEEDS WORK", gaps="- Estimate\n  Fix: Add one") + CLOSING
        )
        self.assertIn("sprint-warning", self.checks(result))

    def test_missing_closing_lines_are_errors(self):
        result = self.run_report(block("READY"))
        self.assertIn("closing", self.checks(result))


if __name__ == "__main__":
    unittest.main()
