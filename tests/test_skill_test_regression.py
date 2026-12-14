"""Regression mode for /skill-test: baseline diff over the deterministic inputs.

Run from the repository root:
    python3 -m unittest tests.test_skill_test_regression -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".claude/scripts/skill-test-regression.py"
LINT = REPO / ".claude/scripts/skill-lint.sh"

GOOD_SKILL = """---
name: demo
description: "Demo skill used by the regression tests."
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
NO_HANDOFF_SKILL = GOOD_SKILL.replace(
    "Recommended next step: run /skill-test spec demo.\n", ""
)

SPEC_RESULT = """# Spec Test Result: /demo

Date: 2026-12-10

## Static Assertions

- [PASS] Required frontmatter fields present
- [FAIL] Next-step handoff

## Cases

| Case | Verdict |
|---|---|
| 1. Happy path | PASS |

## Overall Verdict: FAIL
"""

SPEC_RESULT_FIXED = (
    SPEC_RESULT.replace("- [FAIL] Next-step handoff", "- [PASS] Next-step handoff")
    .replace("## Overall Verdict: FAIL", "## Overall Verdict: PASS")
)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def project(root: Path, body: str, name: str = "demo") -> None:
    lint = root / ".claude/scripts/skill-lint.sh"
    lint.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(LINT, lint)
    write(root, f".claude/skills/{name}/SKILL.md", body)


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


class SkillTestRegressionTests(unittest.TestCase):
    def test_no_baseline_reports_nothing_to_compare(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, GOOD_SKILL)
            result = run(root, "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("no baseline: nothing to compare", result.stdout)
            self.assertFalse((root / "studio-tests/results/demo.json").exists())

    def test_first_run_writes_baseline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, GOOD_SKILL)
            result = run(root, "--skill", "demo", "--update-baseline")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("first run: baseline written", result.stdout)
            baseline = json.loads(
                (root / "studio-tests/results/demo.json").read_text(encoding="utf-8")
            )
            self.assertEqual(baseline["skill"], "demo")
            self.assertEqual(baseline["mode"], "static")
            self.assertEqual(baseline["score"], 100.0)
            self.assertEqual(baseline["items"]["check1.fields"], "PASS")

    def test_new_failure_is_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, GOOD_SKILL)
            run(root, "--skill", "demo", "--update-baseline")
            project(root, BROKEN_SKILL)
            result = run(root, "--skill", "demo")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("NEW FAILURES (1):", result.stdout)
            self.assertIn("check1.fields", result.stdout)
            self.assertIn("PASS → FAIL", result.stdout)

    def test_fixed_item_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, BROKEN_SKILL)
            run(root, "--skill", "demo", "--update-baseline")
            project(root, GOOD_SKILL)
            result = run(root, "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("FIXED (1):", result.stdout)
            self.assertIn("check1.fields", result.stdout)
            self.assertIn("FAIL → PASS", result.stdout)

    def test_score_delta_is_printed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, NO_HANDOFF_SKILL)
            run(root, "--skill", "demo", "--update-baseline")
            project(root, GOOD_SKILL)
            result = run(root, "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("SCORE: 94.4 → 100.0 (+5.6)", result.stdout)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root, GOOD_SKILL)
            run(root, "--skill", "demo", "--update-baseline")
            result = run(root, "--skill", "demo", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["status"], "compared")
            self.assertEqual(data["score_delta"], 0.0)
            self.assertEqual(data["new_failures"], {})
            self.assertEqual(data["unchanged"], 9)

    def test_spec_mode_reads_latest_stored_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result_file = "studio-tests/results/skill-test-spec-demo-2026-12-10.md"
            write(root, result_file, SPEC_RESULT)
            result = run(root, "--skill", "demo", "--mode", "spec", "--update-baseline")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("first run: baseline written", result.stdout)
            write(root, result_file, SPEC_RESULT_FIXED)
            result = run(root, "--skill", "demo", "--mode", "spec")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("FIXED (2):", result.stdout)
            self.assertIn("SCORE: 50.0 → 100.0 (+50.0)", result.stdout)

    def test_spec_mode_without_stored_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(root, "--skill", "demo", "--mode", "spec")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("nothing to compare", result.stdout)


if __name__ == "__main__":
    unittest.main()
