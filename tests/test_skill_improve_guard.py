"""Guard one /skill-improve iteration.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_skill_improve_guard.py -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".claude/scripts/skill-improve-guard.py"
LINT = REPO / ".claude/scripts/skill-lint.sh"

GOOD_SKILL = """---
name: demo
description: "Demo skill."
argument-hint: "[x]"
user-invocable: true
allowed-tools: Read
---

# Demo

## Phase 1: Parse

## Phase 2: Do

Next step: run /skill-test.
"""

BAD_SKILL = """---
name: demo
---

# Demo

## Phase 1: Parse
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


class SkillImproveGuardTests(unittest.TestCase):
    def fixture(self, root: Path, skill_text: str = GOOD_SKILL, mode: str | None = "static") -> None:
        write(root, ".claude/skills/demo/SKILL.md", skill_text)
        write(root, ".claude/skills/other/SKILL.md", GOOD_SKILL.replace("name: demo", "name: other"))
        (root / ".claude/scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy(LINT, root / ".claude/scripts/skill-lint.sh")
        if mode is not None:
            write(
                root,
                "studio-tests/results/skill-improve-demo.json",
                json.dumps(
                    {
                        "skill": "demo",
                        "mode": mode,
                        "baseline": 3,
                        "iterations": [],
                        "status": "in-progress",
                    }
                ),
            )

    def guard(self, root: Path, *args: str) -> subprocess.CompletedProcess:
        return run(
            "--skill", "demo",
            "--mode", "static",
            "--baseline-score", "3",
            "--current-score", "1",
            "--files", "SKILL.md",
            "--root", str(root),
            *args,
        )

    def test_clean_keep(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = self.guard(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("SCOPE      PASS", result.stdout)
            self.assertIn("MODE       PASS", result.stdout)
            self.assertIn("STRUCTURE  PASS", result.stdout)
            self.assertIn("RECOMMEND  KEEP", result.stdout)

    def test_edit_outside_skill_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = run(
                "--skill", "demo", "--mode", "static",
                "--baseline-score", "3", "--current-score", "1",
                "--files", ".claude/skills/other/SKILL.md",
                "--root", str(root),
            )
            self.assertEqual(result.returncode, 0)
            self.assertIn("SCOPE      FAIL", result.stdout)
            self.assertIn("ERROR", result.stdout)
            self.assertIn("outside", result.stdout)
            self.assertIn("RECOMMEND  REVERT", result.stdout)

            strict = run(
                "--skill", "demo", "--mode", "static",
                "--baseline-score", "3", "--current-score", "1",
                "--files", ".claude/skills/other/SKILL.md",
                "--root", str(root), "--strict",
            )
            self.assertEqual(strict.returncode, 1)

    def test_mode_change_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root, mode="static")
            result = run(
                "--skill", "demo", "--mode", "spec",
                "--baseline-score", "3", "--current-score", "1",
                "--files", "SKILL.md",
                "--root", str(root), "--strict",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("MODE       FAIL", result.stdout)
            self.assertIn("mode changed: baseline static, current spec", result.stdout)

    def test_structural_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root, skill_text=BAD_SKILL)
            result = self.guard(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("STRUCTURE  FAIL", result.stdout)
            self.assertIn("check1", result.stdout)
            self.assertIn("check2", result.stdout)
            self.assertIn("RECOMMEND  REVERT", result.stdout)

    def test_no_ledger_mode_not_assessed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root, mode=None)
            result = self.guard(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("MODE       NOT ASSESSED", result.stdout)
            self.assertIn("RECOMMEND  KEEP", result.stdout)

    def test_score_recommendations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            worse = run(
                "--skill", "demo", "--mode", "static",
                "--baseline-score", "1", "--current-score", "3",
                "--files", "SKILL.md", "--root", str(root),
            )
            self.assertIn("RECOMMEND  REVERT", worse.stdout)
            equal = run(
                "--skill", "demo", "--mode", "static",
                "--baseline-score", "3", "--current-score", "3",
                "--files", "SKILL.md", "--root", str(root),
            )
            self.assertIn("RECOMMEND  PENDING", equal.stdout)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = self.guard(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["skill"], "demo")
            self.assertEqual(data["delta"], -2)
            self.assertEqual(data["checks"], {"scope": "PASS", "mode": "PASS", "structure": "PASS"})
            self.assertEqual(data["recommendation"], "KEEP")
            self.assertEqual(data["score_recommendation"], "KEEP")
            self.assertEqual(data["errors"], 0)
            self.assertEqual(data["issues"], [])


if __name__ == "__main__":
    unittest.main()
