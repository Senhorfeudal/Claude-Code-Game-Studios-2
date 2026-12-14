"""Test-file scaffold for /dev-story.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_dev_story_scaffold.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/dev-story-scaffold.py"
STORY = "production/epics/core/story-001-jump.md"
GODOT_TEST = "tests/unit/movement/jump_test.gd"

ENGINES_TSV = "engine\tcode_root\ttest_root\nGodot\tsrc\ttests\nWeb\tsrc\ttests\n"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def story_text(
    story_type="Logic",
    criteria=("jump reaches apex", "lands on platform", "double jump ignored"),
    test_evidence="`tests/unit/movement/jump_test.gd`",
    tr="TR-movement-001",
) -> str:
    lines = [
        "# Story 001: Jump",
        "",
        "> **Status**: Ready",
        f"> **Type**: {story_type}",
        "",
        "## Context",
        "",
        f"**Requirement**: `{tr}`",
        "",
        "## Acceptance Criteria",
        "",
        *(f"- [ ] {criterion}" for criterion in criteria),
        "",
    ]
    if test_evidence is not None:
        lines += [
            "## Test Evidence",
            "",
            f"- {test_evidence}",
            "",
            "**Status**: [ ] Not yet created",
            "",
        ]
    return "\n".join(lines)


def run(root: Path, story: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--story", str(story), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def data_of(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout)


class DevStoryScaffoldTests(unittest.TestCase):
    def test_godot_story_gets_one_failing_stub_per_criterion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n")
            write(root, ".claude/engines/engines.tsv", ENGINES_TSV)
            story = write(root, STORY, story_text())

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertEqual(data["engine"], "Godot")
            self.assertEqual(data["test_root"], "tests")
            self.assertEqual(data["test_path"], GODOT_TEST)
            self.assertFalse(data["exists"])
            self.assertFalse(data["written"])
            diff = data["diff"]
            self.assertIn("--- /dev/null", diff)
            self.assertIn("extends GdUnitTestSuite", diff)
            self.assertIn("TR-movement-001", diff)
            self.assertIn(STORY, diff)
            self.assertEqual(diff.count("func test_"), 3)
            self.assertEqual(diff.count('assert(false, "TODO: AC-'), 3)
            self.assertIn('# AC-1: jump reaches apex', diff)
            self.assertEqual(
                [row["id"] for row in data["criteria"]], ["AC-1", "AC-2", "AC-3"]
            )

    def test_web_story_uses_vitest_style(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Web\n  test_root: tests\n")
            story = write(
                root,
                STORY,
                story_text(
                    criteria=("score rises on a hit", "score never goes negative"),
                    test_evidence="`tests/unit/rules/score.test.ts`",
                ),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertEqual(data["engine"], "Web")
            self.assertEqual(data["test_path"], "tests/unit/rules/score.test.ts")
            diff = data["diff"]
            self.assertIn("import { describe, expect, it } from 'vitest';", diff)
            self.assertEqual(diff.count("  it('"), 2)
            self.assertEqual(diff.count("expect(false).toBe(true)"), 2)

    def test_playwright_spec_uses_test_style(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Web\n  test_root: tests\n")
            story = write(
                root,
                STORY,
                story_text(
                    criteria=("the menu opens",),
                    test_evidence="`tests/integration/menu.spec.ts`",
                ),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            diff = data_of(result)["diff"]
            self.assertIn("import { expect, test } from '@playwright/test';", diff)
            self.assertIn("test.describe('menu.spec', () => {", diff)
            self.assertIn("test('the menu opens', async ({ page }) => {", diff)

    def test_existing_test_file_is_refused_without_force(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n  test_root: tests\n")
            story = write(root, STORY, story_text())
            existing = write(root, GODOT_TEST, "extends GdUnitTestSuite\n# old\n")

            result = run(root, story, "--write")
            self.assertEqual(result.returncode, 1)
            self.assertIn("--force", result.stderr)
            self.assertEqual(existing.read_text(encoding="utf-8"), "extends GdUnitTestSuite\n# old\n")

            diff_result = run(root, story)
            self.assertEqual(diff_result.returncode, 0, diff_result.stderr)
            self.assertIn(f"--- {GODOT_TEST}", diff_result.stdout)

            forced = run(root, story, "--write", "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertIn('assert(false, "TODO: AC-1', existing.read_text(encoding="utf-8"))

    def test_story_without_test_evidence_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n  test_root: tests\n")
            story = write(root, STORY, story_text(test_evidence=None))

            result = run(root, story)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Test Evidence", result.stderr)

            placeholder = write(
                root,
                STORY,
                story_text(test_evidence="`tests/unit/[system]/[story-slug]_test.[ext]`"),
            )
            result = run(root, placeholder)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Test Evidence", result.stderr)

    def test_write_refuses_a_path_outside_the_test_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n  test_root: tests\n")
            story = write(
                root,
                STORY,
                story_text(test_evidence="`src/movement/jump_test.gd`"),
            )

            result = run(root, story, "--write")
            self.assertEqual(result.returncode, 1)
            self.assertIn("outside the test root", result.stderr)
            self.assertFalse((root / "src/movement/jump_test.gd").exists())

    def test_visual_story_marks_deferred_feel_criteria(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n  test_root: tests\n")
            story = write(
                root,
                STORY,
                story_text(
                    story_type="Visual/Feel",
                    criteria=("the jump feels weighty", "the menu opens"),
                ),
            )

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            diff = data_of(result)["diff"]
            self.assertIn("Deferred feel criteria", diff)
            self.assertIn("AC-1: the jump feels weighty", diff)
            self.assertNotIn("AC-2: the menu opens", diff.split("Deferred feel criteria")[1])
            self.assertEqual(diff.count("func test_"), 2)

    def test_engine_is_inferred_from_the_test_suffix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = write(root, STORY, story_text())

            result = run(root, story, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = data_of(result)
            self.assertEqual(data["engine"], "Godot")
            self.assertEqual(data["test_root"], "")
            self.assertTrue(any("inferred Godot" in warning for warning in data["warnings"]))


if __name__ == "__main__":
    unittest.main()
