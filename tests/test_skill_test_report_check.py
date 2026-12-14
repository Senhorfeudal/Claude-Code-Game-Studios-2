"""Report checker for /skill-test.

Run from the repository root:
    python3 -m unittest tests.test_skill_test_report_check -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".claude/scripts/skill-test-report-check.py"

PASS_WITH_FAILED_CHECK = """=== Skill Static Check: /demo ===

Check 1 - Frontmatter Fields: PASS
Check 2 - Multiple Phases: FAIL

Verdict: PASS
"""

FAIL_WITHOUT_FAILED_CHECK = """=== Skill Spec Test: /demo ===

Static Assertions:
  [PASS] Required frontmatter fields present

Overall Verdict: FAIL
"""

BATCH = """# Skill Test Batch: static

Date: 2026-12-14
Mode: static
Skills: 2

| Skill | Result | Failed | Warnings |
|---|---|---|---|
| alpha | PASS | 0 | 0 |
| beta | FAIL | 1 | 0 |

Counts: {counts}

## 10 worst (most failed checks)

| Skill | Failed checks |
|---|---|
| {worst} | check1.fields (1) |
"""

SILENT_OMISSION = """=== Skill Static Check: All 3 Skills ===

Skill                  | Result       | Issues
-----------------------|--------------|-------
alpha                  | COMPLIANT    |
beta                   | COMPLIANT    |

Summary: 2 COMPLIANT, 0 WARNINGS, 0 NON-COMPLIANT, 0 NOT ASSESSED
Aggregate Verdict: 0 WARNINGS / 0 FAILURES / 0 NOT ASSESSED
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


class SkillTestReportCheckTests(unittest.TestCase):
    def check(self, root: Path, report: str, *args: str) -> subprocess.CompletedProcess:
        path = write(root, "report.md", report)
        return run(root, "--report", str(path), *args)

    def test_pass_row_with_failed_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.check(root, PASS_WITH_FAILED_CHECK, "--strict")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("ERROR", result.stdout)
            self.assertIn("PASS row 'demo' contains a failed check", result.stdout)

    def test_fail_row_without_failed_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.check(root, FAIL_WITHOUT_FAILED_CHECK, "--strict")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("FAIL row 'demo' names no failed check", result.stdout)

    def test_summary_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = BATCH.format(counts="2 PASS, 0 FAIL, 0 MISSING", worst="beta")
            result = self.check(root, report, "--strict", "--json")
            self.assertEqual(result.returncode, 1, result.stdout)
            data = json.loads(result.stdout)
            self.assertTrue(any("counts say" in error["message"] for error in data["errors"]))
            self.assertTrue(all(error["line"] > 0 for error in data["errors"]))

    def test_silently_omitted_skill(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("alpha", "beta", "gamma"):
                write(root, f".claude/skills/{name}/SKILL.md", f"# {name}\n")
            result = self.check(root, SILENT_OMISSION, "--strict")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("skill 'gamma' is neither assessed nor named SKIPPED/MISSING", result.stdout)

    def test_clean_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = BATCH.format(counts="1 PASS, 1 FAIL, 0 MISSING", worst="beta")
            result = self.check(root, report, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("OK: no problems", result.stdout)

    def test_worst_entry_must_be_a_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = BATCH.format(counts="1 PASS, 1 FAIL, 0 MISSING", worst="ghost")
            result = self.check(root, report, "--strict")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("worst entry 'ghost' is not a row", result.stdout)


if __name__ == "__main__":
    unittest.main()
