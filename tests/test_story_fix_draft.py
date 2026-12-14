"""Patch drafts for /story-readiness gaps.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_fix_draft.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-fix-draft.py"
STORY = "production/epics/core/combat/story-001-hitbox.md"
ADR = "docs/architecture/adr-0003-hitbox.md"

STORY_TEXT = """# Story 001: Hitbox

> **Epic**: Combat
> **Status**: Ready
> **Layer**: Core
> **Type**: Logic
> **Estimate**: [S | M | L, or hours]

## Context

**GDD**: `design/gdd/combat.md`
**ADR Governing Implementation**: ADR-0003

## Acceptance Criteria

- [ ] Jump reaches 5 units within 0.3 seconds when held.
- [ ] The jump feels responsive.

## Files

- src/combat/hitbox.gd

## Dependencies
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def report(*gaps: str) -> str:
    body = "\n".join(gaps) if gaps else "none."
    return (
        "## Story Readiness: Hitbox\n"
        f"File: {STORY}\n"
        "Verdict: NEEDS WORK\n\n"
        "### Gaps\n"
        f"{body}\n"
    )


class StoryFixDraftTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        write(self.root, "project.yaml", "modes:\n  rigor: standard\n")
        write(self.root, STORY, STORY_TEXT)
        write(self.root, ADR, "# ADR-0003\n\n## Status\nProposed\n")

    def tearDown(self):
        self.temporary.cleanup()

    def run_draft(self, report_text: str, *args: str) -> subprocess.CompletedProcess:
        path = write(self.root, "report.md", report_text)
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--story",
                STORY,
                "--report",
                str(path),
                "--root",
                str(self.root),
                *args,
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def drafts(self, result: subprocess.CompletedProcess) -> list[dict]:
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["drafts"]

    def test_missing_test_evidence_drafts_the_skeleton(self):
        result = self.run_draft(
            report(
                "- Test evidence clear: no `## Test Evidence` section\n"
                "  Fix: add `## Test Evidence` with the evidence location for the story's type."
            ),
            "--json",
        )
        drafts = self.drafts(result)
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft["section"], "Test Evidence")
        self.assertIn("## Test Evidence", draft["after"])
        self.assertIn("**Story Type**: Logic", draft["after"])
        self.assertIn("tests/unit/combat/story-001-hitbox_test.gd", draft["after"])
        self.assertIn("qa.level standard", draft["why"])

    def test_bracketed_estimate_gets_a_size(self):
        result = self.run_draft(
            report(
                "- Estimate: still the template's bracket\n"
                "  Fix: replace it with S, M, L or hours."
            ),
            "--json",
        )
        drafts = self.drafts(result)
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft["section"], "Header")
        self.assertEqual(draft["after"], "> **Estimate**: S")
        self.assertIn("2 acceptance criteria", draft["why"])

    def test_vague_criterion_is_rewritten(self):
        result = self.run_draft(
            report(
                "- Testable: `The jump feels responsive.` names no observable result\n"
                "  Fix: rewrite it as Given/When/Then."
            ),
            "--json",
        )
        drafts = self.drafts(result)
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft["section"], "Acceptance Criteria")
        self.assertTrue(draft["after"].startswith("- [ ] Given "))
        self.assertIn(", when ", draft["after"])
        self.assertIn(", then ", draft["after"])
        self.assertIn("jump feels responsive", draft["after"])
        self.assertNotEqual(draft["before"], draft["after"])

    def test_proposed_adr_blocks_the_status_line(self):
        result = self.run_draft(
            report(
                "- ADR status: ADR-0003 is Proposed\n"
                "  Fix: accept it once the decision is settled."
            ),
            "--json",
        )
        drafts = self.drafts(result)
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft["section"], "Header")
        self.assertTrue(draft["after"].startswith("> **Status**: Blocked"))
        self.assertIn("/architecture-decision accept ADR-0003", draft["after"])

    def test_no_gaps_says_nothing_to_draft(self):
        result = self.run_draft(report())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "nothing to draft")

    def test_out_inside_project_is_refused(self):
        target = "production/epics/core/combat/draft.md"
        result = self.run_draft(
            report("- Estimate: still the template's bracket\n  Fix: replace it."),
            "--out",
            target,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("refusing --out inside the project", result.stderr)
        self.assertFalse((self.root / target).exists())

    @unittest.skipUnless(Path("/tmp/opencode").is_dir(), "no /tmp/opencode scratch dir")
    def test_out_scratch_file_is_written(self):
        target = Path("/tmp/opencode") / f"story-fix-draft-test-{self.root.name}.md"
        try:
            result = self.run_draft(
                report("- Estimate: still the template's bracket\n  Fix: replace it."),
                "--out",
                str(target),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("| Section | Line | Before | After | Why |", target.read_text())
        finally:
            target.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
