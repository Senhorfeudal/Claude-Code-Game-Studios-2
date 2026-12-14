"""Path-block checker for /start Phase 6.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_start_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/start-check.py"

CLEAN = """workflow: minimal
stage: Concept
branch: game
completed: /setup-engine
next: /brainstorm
1. /setup-engine
2. /brainstorm
3. /create-stories
4. /dev-story
"""

SKILLS = ["setup-engine", "brainstorm", "create-stories", "dev-story"]


def fixture(root: Path, skills: list[str], report_text: str) -> Path:
    for name in skills:
        path = root / ".claude/skills" / name / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {name}\n", encoding="utf-8")
    report = root / "start-path.md"
    report.write_text(report_text, encoding="utf-8")
    return report


def run(root: Path, report: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class StartCheckTests(unittest.TestCase):
    def test_clean_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(root, fixture(root, SKILLS, CLEAN), "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("0 error(s), 0 warning(s)", result.stdout)

    def test_command_that_is_not_a_skill(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(root, SKILLS, CLEAN.replace("/brainstorm", "/not-a-skill"))
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("unknown-command", result.stdout)
            self.assertIn("/not-a-skill", result.stdout)
            self.assertIn("line 7:", result.stdout)

    def test_software_skill_on_a_game_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(
                root, SKILLS + ["sw-cursor"], CLEAN.replace("/brainstorm", "/sw-cursor")
            )
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("branch", result.stdout)
            self.assertIn("/sw-cursor is a software skill on a game path", result.stdout)

    def test_full_ladder_step_on_the_minimal_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(root, SKILLS + ["map-systems"], CLEAN + "5. /map-systems\n")
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn(
                "/map-systems is a full-ladder step on a minimal path", result.stdout
            )

    def test_invalid_stage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(root, SKILLS, CLEAN.replace("stage: Concept", "stage: Concept Design"))
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("is not a stage", result.stdout)
            self.assertIn("Concept Design", result.stdout)

    def test_template_placeholder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(root, SKILLS, CLEAN.replace("2. /brainstorm", "2. /[skill]"))
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("placeholder", result.stdout)
            self.assertIn("[skill]", result.stdout)

    def test_next_must_be_the_first_incomplete_step(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(root, SKILLS, CLEAN.replace("next: /brainstorm", "next: /dev-story"))
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("first incomplete step is /brainstorm", result.stdout)

    def test_game_only_skill_on_an_app_tool_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(
                root,
                SKILLS + ["prototype"],
                CLEAN.replace("branch: game", "branch: app/tool")
                .replace("/brainstorm", "/prototype"),
            )
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("/prototype is game-only on an app/tool path", result.stdout)

    def test_json_rows_and_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = fixture(root, SKILLS, CLEAN.replace("stage: Concept", "stage: Concept Design"))
            result = run(root, report, "--json")
            self.assertEqual(result.returncode, 0)
            data = json.loads(result.stdout)
            self.assertEqual(data["summary"]["errors"], 1)
            self.assertEqual(data["rows"][0]["check"], "stage")
            self.assertEqual(data["rows"][0]["line"], 2)
            self.assertEqual(data["stage"], "Concept Design")


if __name__ == "__main__":
    unittest.main()
