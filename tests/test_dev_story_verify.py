"""Verification rows for /dev-story implementations.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_dev_story_verify.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/dev-story-verify.py"
STORY = "production/epics/core/story-001.md"


def write(root: Path, name: str, text: str = "") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_story(
    status="In Progress",
    story_type="Logic",
    files=("src/core/player.gd", "tests/unit/core/story-001_test.gd"),
    test_evidence=None,
) -> str:
    if test_evidence is None:
        test_evidence = "tests/unit/core/story-001_test.gd"
    return "\n".join(
        [
            "# Story 001: Jump",
            "",
            f"> **Status**: {status}",
            f"> **Type**: {story_type}",
            "",
            "## Acceptance Criteria",
            "",
            "- [ ] Jump works",
            "",
            "## Files",
            "",
            *(f"- {path}" for path in files),
            "",
            "## Test Evidence",
            "",
            f"**Story Type**: {story_type}",
            f"**Required evidence**: `{test_evidence}`",
            "**Status**: [ ] Not yet created",
            "",
        ]
    )


def run_verify(root: Path, story: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--story",
            str(story),
            "--root",
            str(root),
            "--json",
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )


def rows_of(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout)


def with_status(data: dict, status: str) -> list[dict]:
    return [row for row in data["rows"] if row["status"] == status]


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


def commit_all(root: Path) -> None:
    git(root, "add", "-A")
    git(
        root,
        "-c",
        "user.email=test@example.com",
        "-c",
        "user.name=Test",
        "commit",
        "-m",
        "fixture",
    )


class DevStoryVerifyTests(unittest.TestCase):
    def test_missing_file_is_error_when_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "src/core/player.gd")
            story = write(
                root,
                STORY,
                make_story(
                    status="Complete",
                    files=("src/core/player.gd", "src/core/missing.gd"),
                ),
            )
            result = run_verify(root, story, "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = rows_of(result)
            errors = [row for row in with_status(data, "error") if row["check"] == "files"]
            self.assertTrue(any("missing.gd" in row["message"] for row in errors))

    def test_missing_file_is_note_when_in_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "src/core/player.gd")
            story = write(
                root,
                STORY,
                make_story(
                    status="In Progress",
                    files=("src/core/player.gd", "src/core/missing.gd"),
                ),
            )
            result = run_verify(root, story, "--strict")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = rows_of(result)
            self.assertEqual(with_status(data, "error"), [])
            notes = [row for row in with_status(data, "note") if row["check"] == "files"]
            self.assertTrue(any("missing.gd" in row["message"] for row in notes))

    def test_test_path_required_by_qa_level(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "qa:\n  level: standard\n")
            write(root, "src/core/player.gd")
            story = write(root, STORY, make_story())
            result = run_verify(root, story, "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = rows_of(result)
            self.assertTrue(
                any(row["check"] == "test-evidence" for row in with_status(data, "error"))
            )

    def test_ui_evidence_image_is_error_and_stamp_is_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(
                root,
                STORY,
                make_story(story_type="UI", files=("src/ui/menu.gd",)),
            )
            write(root, "src/ui/menu.gd")
            result = run_verify(root, story, "--strict")
            self.assertEqual(result.returncode, 1, result.stderr)
            data = rows_of(result)
            self.assertTrue(
                any(row["check"] == "evidence" for row in with_status(data, "error"))
            )

            write(root, "production/qa/evidence/story-001/menu.png", "png")
            result = run_verify(root, story, "--strict")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = rows_of(result)
            self.assertEqual(with_status(data, "error"), [])
            self.assertTrue(
                any(row["check"] == "evidence" for row in with_status(data, "warning"))
            )

            write(root, "production/qa/evidence/story-001/stamp.txt", "stamp")
            result = run_verify(root, story, "--strict")
            data = rows_of(result)
            self.assertEqual(with_status(data, "warning"), [])

    def test_scope_rows_in_a_temporary_repo(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(git(root, "init").returncode, 0)
            write(root, "src/core/player.gd", "extends Node\n")
            write(root, "src/core/stable.gd", "extends Node\n")
            story = write(
                root,
                STORY,
                make_story(
                    status="In Progress",
                    files=("src/core/player.gd", "src/core/stable.gd"),
                ),
            )
            commit_all(root)

            write(root, "src/core/player.gd", "extends Node\n# changed\n")
            write(root, "src/other/rogue.gd", "extends Node\n")
            write(root, "production/qa/evidence/story-001/shot.png", "png")

            result = run_verify(root, story)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = rows_of(result)
            out_of_scope = [
                row["message"]
                for row in with_status(data, "warning")
                if row["check"] == "scope"
            ]
            self.assertTrue(any("OUT OF SCOPE" in row and "src/other" in row for row in out_of_scope))
            self.assertFalse(any("evidence" in row for row in out_of_scope))
            not_changed = [
                row["message"] for row in with_status(data, "info") if row["check"] == "scope"
            ]
            self.assertTrue(any("NOT CHANGED" in row and "stable.gd" in row for row in not_changed))

    def test_clean_tree_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(git(root, "init").returncode, 0)
            write(root, "src/core/player.gd", "extends Node\n")
            story = write(
                root,
                STORY,
                make_story(status="In Progress", files=("src/core/player.gd",)),
            )
            commit_all(root)
            result = run_verify(root, story)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = rows_of(result)
            self.assertTrue(
                any(
                    row["check"] == "scope" and "clean" in row["message"]
                    for row in with_status(data, "ok")
                )
            )


if __name__ == "__main__":
    unittest.main()
