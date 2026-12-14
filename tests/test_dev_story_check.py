"""Contract checks for the /dev-story Phase 7 reply.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_dev_story_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/dev-story-check.py"
STORY = "production/epics/core/story-001.md"
CODE = "src/core/player.gd"
TEST = "tests/unit/core/story-001_test.gd"


def make_story(
    story_type="Logic",
    criteria=("- [ ] Jump works", "- [ ] Menu opens"),
    files=(CODE, TEST),
) -> str:
    return "\n".join(
        [
            "# Story 001: Jump",
            "",
            "> **Status**: In Progress",
            f"> **Type**: {story_type}",
            "",
            "## Acceptance Criteria",
            "",
            *criteria,
            "",
            "## Files",
            "",
            *(f"- {path}" for path in files),
            "",
        ]
    )


def make_report(
    complete_claim=True,
    criteria=(
        ("[x]", "Jump works", TEST),
        ("[x]", "Menu opens", "OBSERVED in production/qa/evidence/story-001/menu.png"),
    ),
    files=(CODE, TEST),
    run_result="OBSERVED \u2014 the menu rendered",
    story_status="Implemented",
    next_step=f"/code-review {CODE}, then /story-done {STORY}",
    omit_checkpoint=(),
) -> str:
    fields = {
        "Updated": "2026-12-14",
        "Branch": "`main`",
        "Current task": f"/dev-story \u2014 {STORY} (Jump)",
        "Next step": next_step,
        "Blocked on": "nothing",
        "Files in progress": ", ".join(files),
        "Run result": run_result,
        "Same-seed run": "not a grown game",
        "Own calls": "none",
        "Open questions": "none",
    }
    lines = ["## Implementation Complete: Jump", ""] if complete_claim else ["## Implementation: Jump", ""]
    lines += ["**Files changed**:"]
    lines += [f"- `{path}` \u2014 created" for path in files]
    lines += [
        f"**Test evidence**: {TEST}",
        "**Verification**: smoke \u2014 exit 0",
        "",
        "**Acceptance criteria**:",
    ]
    lines += [f"- {mark} {text} \u2014 {how}" for mark, text, how in criteria]
    lines += [
        "**Deviations**: None",
        "**Engine risks**: None",
        "**Blockers**: None",
        "**Own calls**: None",
        "",
    ]
    for label, value in fields.items():
        if label in omit_checkpoint:
            continue
        lines.append(f"**{label}:** {value}")
    lines += [
        "",
        f"Story: {STORY} \u2014 {story_status}",
        f"Run result: {run_result}",
        f"Next step: {next_step}",
        "",
    ]
    return "\n".join(lines)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def scaffold(root: Path, story_type="Logic") -> Path:
    write(root, CODE, "extends Node\n")
    write(root, TEST, "extends Node\n")
    return write(root, STORY, make_story(story_type=story_type))


def check(root: Path, text: str, *args: str) -> subprocess.CompletedProcess:
    report = write(root, "report.md", text)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(root),
    )


def errors(data: dict) -> list[dict]:
    return [row for row in data["rows"] if row["status"] == "error"]


class DevStoryCheckTests(unittest.TestCase):
    def test_incomplete_claimed_as_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = scaffold(root)
            text = make_report(
                complete_claim=True,
                story_status="INCOMPLETE \u2014 the test file is missing",
                next_step=f"/dev-story {STORY} to resume",
            )
            result = check(root, text, "--story", str(story), "--tier", "standard", "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(any(row["check"] == "complete-claim" for row in errors(data)))

    def test_missing_checkpoint_field(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = scaffold(root)
            text = make_report(omit_checkpoint=("Blocked on",))
            result = check(root, text, "--story", str(story), "--tier", "standard", "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(
                any(
                    row["check"] == "checkpoint" and "Blocked on" in row["message"]
                    for row in errors(data)
                )
            )

    def test_wrong_next_step_for_the_tier(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = scaffold(root)
            text = make_report(next_step=f"/code-review {CODE}, then /story-done {STORY}")
            result = check(root, text, "--story", str(story), "--tier", "minimal", "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(any(row["check"] == "next-step" for row in errors(data)))

    def test_run_result_na_for_ui_story(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = scaffold(root, story_type="UI")
            text = make_report(run_result="N/A \u2014 it's a Logic story")
            result = check(root, text, "--story", str(story), "--tier", "standard", "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(any(row["check"] == "run-result" for row in errors(data)))

    def test_clean_report_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = scaffold(root)
            text = make_report()
            result = check(root, text, "--story", str(story), "--tier", "standard", "--strict")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(errors(data), [])
            self.assertEqual(data["counts"]["error"], 0)


if __name__ == "__main__":
    unittest.main()
