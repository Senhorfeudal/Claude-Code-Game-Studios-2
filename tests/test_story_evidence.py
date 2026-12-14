"""Evidence digest for the /story-done Phase 4 Test Evidence block.

Run from the repository root:
    python3 -m unittest tests.test_story_evidence -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-evidence.py"

STORY_LOGIC = """# Story 001: Hitbox

> **Epic**: Core
> **Status**: In Progress
> **Type**: Logic

## Context

**Requirement**: `TR-combat-001`

## Acceptance Criteria

- [ ] the hitbox registers a hit

## Files

- src/combat.gd

## Test Evidence

**Story Type**: Logic
- `tests/unit/combat/hitbox_test.gd`
"""

STORY_UI = """# Story 002: Menu

> **Status**: In Progress
> **Type**: UI

## Files

- src/menu.gd

## Test Evidence

**Story Type**: UI
- retained screenshot in production/qa/evidence/
"""

STORY_VISUAL = """# Story 003: Hit feel

> **Status**: In Progress
> **Type**: Visual/Feel

## Files

- src/combat.gd

## Test Evidence

**Story Type**: Visual/Feel
- retained screenshot + sign-off in production/qa/evidence/
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, story: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--story", str(story), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


def git(root: Path, *args: str, env: dict | None = None) -> None:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")


def touch(path: Path, when: datetime) -> None:
    epoch = when.timestamp()
    os.utime(path, (epoch, epoch))


class StoryEvidenceTests(unittest.TestCase):
    def test_logic_story_with_test_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "modes:\n  rigor: standard\n")
            write(root, "src/combat.gd", "extends Node\n")
            write(root, "tests/unit/combat/hitbox_test.gd", "extends Node\n")
            story = write(root, "production/epics/core/story-001-hitbox.md", STORY_LOGIC)
            result, data = run(root, story)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["type"], "Logic")
            self.assertEqual(data["qa_level"]["value"], "standard")
            self.assertTrue(data["block"]["found"].startswith("YES"), data["block"])
            self.assertIn("tests/unit/combat/hitbox_test.gd", data["block"]["found"])
            self.assertTrue(data["test_files"][0]["exists"])
            self.assertGreater(data["test_files"][0]["size"], 0)
            self.assertIn("mtime", data["test_files"][0])
            self.assertEqual([row for row in data["rows"] if row["kind"] == "MISSING"], [])

    def test_ui_story_screenshots_without_stamp(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "production/qa/evidence/story-002-menu/01-menu.png", "png")
            write(root, "production/qa/evidence/story-002-menu/02-hud.png", "png")
            story = write(root, "production/epics/core/story-002-menu.md", STORY_UI)
            result, data = run(root, story)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["type"], "UI")
            self.assertEqual(len(data["images"]), 2)
            self.assertFalse(data["stamp"]["exists"])
            self.assertTrue(data["block"]["found"].startswith("YES"), data["block"])
            self.assertTrue(any("no stamp" in row["message"] for row in data["rows"]))
            self.assertEqual([row for row in data["rows"] if row["kind"] == "MISSING"], [])

    def test_stale_screenshot_against_newer_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "modes:\n  rigor: standard\n")
            write(root, "src/menu.gd", "extends Node\n")
            story = write(root, "production/epics/core/story-002-menu.md", STORY_UI)
            old_image = write(root, "production/qa/evidence/story-002-menu/01-menu.png", "png")
            new_image = write(root, "production/qa/evidence/story-002-menu/02-hud.png", "png")
            touch(old_image, datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
            touch(new_image, datetime(2026, 1, 3, 12, 0, tzinfo=UTC))
            git(root, "init")
            git(root, "config", "user.email", "test@example.com")
            git(root, "config", "user.name", "Test")
            git(root, "add", ".")
            env = dict(os.environ)
            env.update(
                {
                    "GIT_AUTHOR_DATE": "2026-01-02T12:00:00+0000",
                    "GIT_COMMITTER_DATE": "2026-01-02T12:00:00+0000",
                }
            )
            git(root, "commit", "-m", "feat: menu", env=env)
            _, data = run(root, story)
            stale = [row for row in data["rows"] if row["kind"] == "STALE"]
            self.assertEqual(len(stale), 1, data["rows"])
            self.assertIn("01-menu.png", stale[0]["message"])
            self.assertNotIn("02-hud.png", stale[0]["message"])
            self.assertIsNotNone(data["commit"])
            self.assertEqual(data["counts"]["stale"], 1)

    def test_missing_evidence_doc(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "production/qa/evidence/story-003-hit-feel/01-impact.png", "png")
            story = write(root, "production/epics/core/story-003-hit-feel.md", STORY_VISUAL)
            _, data = run(root, story)
            self.assertEqual(data["type"], "Visual/Feel")
            self.assertEqual(data["gate"]["level"], "BLOCKING")
            missing = [row for row in data["rows"] if row["kind"] == "MISSING"]
            self.assertTrue(any(row["check"] == "signoff" for row in missing), missing)
            self.assertTrue(any("evidence.md" in row["message"] for row in missing), missing)
            self.assertTrue(data["block"]["found"].startswith("NO"), data["block"])
            self.assertEqual(data["counts"]["blocking"], 1)

    def test_logic_waived_at_minimal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, "production/epics/core/story-001-hitbox.md", STORY_LOGIC)
            _, data = run(root, story)
            self.assertEqual(data["qa_level"]["value"], "minimal")
            self.assertIn("waived", data["block"]["required"])
            self.assertEqual([row for row in data["rows"] if row["kind"] == "MISSING"], [])

    def test_out_outside_tmp_opencode_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, "production/epics/core/story-001-hitbox.md", STORY_LOGIC)
            target = root / "digest.md"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--story", str(story), "--root", str(root), "--out", str(target)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(target.exists())
            self.assertIn("/tmp/opencode", result.stderr)

    def test_out_under_tmp_opencode_writes_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, "production/epics/core/story-001-hitbox.md", STORY_LOGIC)
            target = Path("/tmp/opencode") / f"story-evidence-test-{os.getpid()}.md"
            try:
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), "--story", str(story), "--root", str(root), "--out", str(target)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                text = target.read_text(encoding="utf-8")
                self.assertIn("### Test Evidence", text)
                self.assertIn("**Required**:", text)
            finally:
                target.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
