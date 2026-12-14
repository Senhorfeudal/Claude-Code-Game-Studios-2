"""Consolidated batch report for /skill-test.

Run from the repository root:
    python3 -m unittest tests.test_skill_test_batch -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".claude/scripts/skill-test-batch.py"
LINT = REPO / ".claude/scripts/skill-lint.sh"

GOOD_SKILL = """---
name: {name}
description: "Demo skill used by the batch tests."
argument-hint: "run | check"
user-invocable: true
allowed-tools: Read, Grep
---

# Demo

## Phase 1: Run

Read the input and report what it says.

## Phase 2: Report

Verdict: PASS.

May I write the report? Ask before writing it.

Recommended next step: run /skill-test spec demo.
"""

BROKEN_SKILL = GOOD_SKILL.replace('argument-hint: "run | check"\n', "")


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def project(root: Path, skills: dict[str, str]) -> None:
    lint = root / ".claude/scripts/skill-lint.sh"
    lint.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(LINT, lint)
    for name, body in skills.items():
        write(root, f".claude/skills/{name}/SKILL.md", body.format(name=name))


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def report(root: Path) -> dict:
    files = sorted((root / "studio-tests/results").glob("skill-test-batch-*.json"))
    return json.loads(files[-1].read_text(encoding="utf-8"))


class SkillTestBatchTests(unittest.TestCase):
    def test_batch_over_two_skills_writes_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, {"alpha": GOOD_SKILL, "beta": BROKEN_SKILL})
            result = run(root, "--mode", "static", "--skills", "alpha", "beta")
            self.assertEqual(result.returncode, 0, result.stderr)
            results = root / "studio-tests/results"
            data = report(root)
            self.assertTrue((results / f"skill-test-batch-{data['date']}.md").is_file())
            self.assertEqual(data["counts"], {"total": 2, "pass": 1, "fail": 1, "missing": 0})
            rows = {row["skill"]: row for row in data["skills"]}
            self.assertEqual(rows["alpha"]["result"], "PASS")
            self.assertEqual(rows["beta"]["result"], "FAIL")
            self.assertIn("check1.fields", rows["beta"]["failed_checks"])
            self.assertEqual(data["worst"][0]["skill"], "beta")
            markdown = (results / f"skill-test-batch-{data['date']}.md").read_text(encoding="utf-8")
            self.assertIn("| alpha | PASS |", markdown)
            self.assertIn("10 worst", markdown)

    def test_missing_skill_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, {"alpha": GOOD_SKILL})
            result = run(root, "--skills", "alpha", "ghost")
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("ghost", result.stderr)
            self.assertFalse((root / "studio-tests/results").exists())

    def test_empty_skill_list_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, {})
            result = run(root, "--all")
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("no skills", result.stderr)
            result = run(root)
            self.assertEqual(result.returncode, 2, result.stdout)

    def test_compare_detects_a_regression(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, {"alpha": GOOD_SKILL, "beta": GOOD_SKILL})
            first = run(root, "--mode", "static", "--all")
            self.assertEqual(first.returncode, 0, first.stderr)
            project(root, {"alpha": BROKEN_SKILL})
            second = run(root, "--mode", "static", "--all", "--compare")
            self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
            self.assertIn("REGRESSIONS (1):", second.stdout)
            self.assertIn("alpha  check1.fields  PASS → FAIL", second.stdout)
            self.assertIn("IMPROVEMENTS (0):", second.stdout)
            self.assertLess(
                second.stdout.index("REGRESSIONS"), second.stdout.index("IMPROVEMENTS")
            )

    def test_missing_stored_result_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, {"alpha": GOOD_SKILL})
            result = run(root, "--mode", "spec", "--skills", "alpha", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["counts"], {"total": 1, "pass": 0, "fail": 0, "missing": 1})
            self.assertEqual(data["skills"][0]["result"], "MISSING")


if __name__ == "__main__":
    unittest.main()
