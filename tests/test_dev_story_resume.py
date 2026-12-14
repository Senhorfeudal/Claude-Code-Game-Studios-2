"""Resume pack for a fresh /dev-story session.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_dev_story_resume.py -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/dev-story-resume.py"
STORY = "production/epics/core/story-001-jump.md"
SRC = "src/core/jump.gd"
TEST = "tests/unit/core/jump_test.gd"


def write(root: Path, name: str, text: str = "") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def set_mtime(path: Path, stamp: str) -> None:
    moment = datetime.strptime(stamp, "%Y-%m-%d").replace(hour=12).timestamp()
    os.utime(path, (moment, moment))


def story_text(
    status="In Progress",
    criteria=("- [x] jump starts", "- [x] gravity applies", "- [ ] lands on the platform"),
    files=(SRC, TEST),
    test_evidence=TEST,
) -> str:
    lines = [
        "# Story 001: Jump",
        "",
        f"> **Status**: {status}",
        "> **Type**: Logic",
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
    if test_evidence is not None:
        lines += ["## Test Evidence", "", f"- `{test_evidence}` \u2014 must exist", ""]
    return "\n".join(lines)


def checkpoint_text(
    updated="2026-12-14",
    story=STORY,
    blocked_on="nothing",
    run_result="NOT VERIFIED \u2014 engine binary not available",
) -> str:
    return "\n".join(
        [
            "# Active Session State",
            "",
            "<!-- CHECKPOINT -->",
            f"**Updated:** {updated}",
            "**Branch:** `main`",
            f"**Current task:** /dev-story \u2014 {story} (Jump)",
            "**Next step:** finish AC-3",
            f"**Blocked on:** {blocked_on}",
            "**Files in progress:** src/core/jump.gd",
            f"**Run result:** {run_result}",
            "**Open questions:** none",
            "<!-- /CHECKPOINT -->",
            "",
        ]
    )


def ledger(**overrides) -> str:
    data = {
        "story": STORY,
        "date": "2026-12-13",
        "status": "INCOMPLETE",
        "files": [SRC],
        "test_evidence": TEST,
        "run_result": {"kind": "NOT VERIFIED", "text": "engine binary not available"},
        "own_calls": [],
        "blockers": [],
    }
    data.update(overrides)
    return json.dumps(data, indent=2)


def run(root: Path, story: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--story", str(story), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def data_of(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout)


class DevStoryResumeTests(unittest.TestCase):
    def test_fresh_checkpoint_resumes_with_dev_story(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())
            set_mtime(story, "2026-12-10")
            write(root, TEST, "extends GdUnitTestSuite\n")
            write(root, "production/session-state/active.md", checkpoint_text(updated="2026-12-14"))

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertTrue(data["checkpoint"]["matched"])
            self.assertFalse(data["checkpoint"]["stale"])
            self.assertFalse(any("STALE CHECKPOINT" in warning for warning in data["warnings"]))
            self.assertEqual(data["done"]["criteria_marked"], 2)
            self.assertEqual(data["done"]["criteria_total"], 3)
            self.assertEqual(data["remaining"]["criteria_unmarked"], 1)
            self.assertEqual(data["remaining"]["missing_test_files"], [])
            self.assertEqual(data["next_command"], f"/dev-story {STORY}")

    def test_stale_checkpoint_is_warned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())
            set_mtime(story, "2026-12-14")
            write(root, "production/session-state/active.md", checkpoint_text(updated="2026-12-01"))

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertTrue(data["checkpoint"]["stale"])
            self.assertTrue(
                any(warning.startswith("STALE CHECKPOINT") for warning in data["warnings"])
            )
            self.assertIn("2026-12-01", data["warnings"][0])
            self.assertIn("2026-12-14", data["warnings"][0])

    def test_pending_own_calls_are_warned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())
            write(
                root,
                "production/dev-story/story-001-jump.json",
                ledger(
                    own_calls=[
                        {
                            "call": "jump height 320 px",
                            "decision": "pending",
                            "location": SRC,
                            "runs_open": 2,
                        },
                        {"call": "gravity scale 2.5", "decision": "kept", "location": SRC},
                    ]
                ),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertTrue(data["ledger"]["present"])
            self.assertEqual(len(data["ledger"]["own_calls_pending"]), 1)
            self.assertEqual(
                data["ledger"]["own_calls_pending"][0]["call"], "jump height 320 px"
            )
            self.assertTrue(
                any(warning.startswith("PENDING OWN CALL") for warning in data["warnings"])
            )
            self.assertFalse(
                any("gravity scale" in warning for warning in data["warnings"])
            )

    def test_story_without_ledger_still_builds(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertFalse(data["ledger"]["present"])
            self.assertEqual(data["ledger"]["path"], "production/dev-story/story-001-jump.json")
            self.assertEqual(data["done"]["files"], [SRC, TEST])
            self.assertIn(f"/dev-story {STORY}", data["next_command"])

    def test_checkpoint_for_another_story_is_ignored(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())
            write(
                root,
                "production/session-state/active.md",
                checkpoint_text(story="production/epics/core/story-002-menu.md"),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertFalse(data["checkpoint"]["matched"])
            self.assertEqual(data["checkpoint"]["current_task"], "")

    def test_blocked_story_names_the_unblocking_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(
                root,
                STORY,
                story_text(status="Blocked \u2014 BLOCKED: ADR-0003 is Proposed"),
            )
            write(
                root,
                "production/session-state/active.md",
                checkpoint_text(blocked_on="ADR-0003 is Proposed"),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertEqual(data["next_command"], "Unblock first: ADR-0003 is Proposed")
            self.assertEqual(data["resume_command"], f"/dev-story {STORY}")
            self.assertTrue(data["remaining"]["reason"].startswith("BLOCKED"))

    def test_ledger_story_status_mismatch_is_warned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text(status="Blocked \u2014 BLOCKED: waiting"))
            write(
                root,
                "production/dev-story/story-001-jump.json",
                ledger(status="Implemented"),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertTrue(
                any(warning.startswith("LEDGER/STORY MISMATCH") for warning in data["warnings"])
            )

    def test_out_is_limited_to_tmp_opencode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())

            refused = run(root, story, "--out", str(root / "resume.md"))
            self.assertEqual(refused.returncode, 1)
            self.assertIn("/tmp/opencode", refused.stderr)
            self.assertFalse((root / "resume.md").exists())

            with tempfile.TemporaryDirectory(dir="/tmp/opencode") as outdir:
                out = Path(outdir) / "resume.md"
                written = run(root, story, "--out", str(out))
                self.assertEqual(written.returncode, 0, written.stderr)
                self.assertIn("Resume pack:", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
