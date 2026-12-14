"""Prioritized improvement plan for /skill-improve.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_skill_improve_plan.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/skill-improve-plan.py"

LINT = """skills\t1\t.claude/skills
skill\tdemo\tfiles=1\tlines=40
check1\tdemo\tfrontmatter=ok\tmissing=-\tname=match
check2\tdemo\tphases=1\th2=1\th2_total=1
check3\tdemo\tverdicts=-\tassessment_words=review
check4\tdemo\tmay_i_write=0\tbefore_writing=0\tapproval=0\task_write_lines=0\twrite_tools=Write
check5\tdemo\tlast_section=Phase 2\tskills_named=-\tnext_phrases=0/0
check6\tdemo\tcontext_fork=no\tphases=1\th2=1
check7\tdemo\thint=empty\targs_section=Phase 1@5
checked\t1 of 1
"""

STATIC_TEXT = """=== Skill Static Check: /demo ===
Check 1 — Frontmatter Fields:    PASS
Check 3 — Verdict Keywords:      FAIL (no verdict keyword)
Check 5 — Next-Step Handoff:     WARN (no follow-up section found)
"""


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def write_findings(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def plan_for(directory: Path, name: str, text: str, *extra: str) -> dict:
    path = write_findings(directory, name, text)
    result = run("--skill", "demo", "--findings", str(path), "--json", *extra)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


class SkillImprovePlanTests(unittest.TestCase):
    def test_lint_text_findings(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = plan_for(Path(temporary), "lint.tsv", LINT)
            self.assertEqual(data["skill"], "demo")
            self.assertEqual(data["source"].rsplit("/", 1)[-1], "lint.tsv")
            by_check = {entry["check"]: entry for entry in data["plan"]}
            self.assertEqual(set(by_check), {"check2", "check3", "check4", "check5", "check7"})
            self.assertEqual(by_check["check2"]["category"], "structure")
            self.assertEqual(by_check["check3"]["category"], "contract")
            self.assertEqual(by_check["check4"]["category"], "question-delivery")
            self.assertEqual(by_check["check4"]["status"], "FAIL")
            self.assertEqual(by_check["check4"]["expected_gain"], "high")
            self.assertEqual(by_check["check5"]["category"], "contract")
            self.assertEqual(by_check["check5"]["status"], "WARN")
            self.assertEqual(by_check["check7"]["category"], "structure")
            self.assertEqual(by_check["check7"]["effort"], "S")

    def test_skill_test_text_findings(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = plan_for(Path(temporary), "static.txt", STATIC_TEXT)
            checks = {entry["check"]: entry for entry in data["plan"]}
            self.assertEqual(set(checks), {"check3", "check5"})
            self.assertEqual(checks["check3"]["status"], "FAIL")
            self.assertEqual(checks["check5"]["status"], "WARN")
            self.assertIn("no follow-up section found", checks["check5"]["finding"])

    def test_json_findings(self):
        payload = {
            "findings": [
                {
                    "check": "check4",
                    "status": "FAIL",
                    "message": "No ask-before-write language",
                    "files": ["SKILL.md", "references/phase-3.md"],
                },
                {"check": "check1", "status": "WARN", "message": "argument-hint is empty"},
                {"check": "check1", "status": "PASS", "message": "frontmatter fields present"},
            ]
        }
        with tempfile.TemporaryDirectory() as temporary:
            data = plan_for(Path(temporary), "findings.json", json.dumps(payload))
            self.assertEqual(len(data["plan"]), 2)
            first, second = data["plan"]
            self.assertEqual(first["check"], "check4")
            self.assertEqual(first["category"], "question-delivery")
            self.assertEqual(first["files"], 2)
            self.assertEqual(first["effort"], "M")
            self.assertEqual(first["expected_gain"], "high")
            self.assertEqual(second["check"], "check1")
            self.assertEqual(second["category"], "structure")
            self.assertEqual(second["expected_gain"], "medium")

    def test_checks_map_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = plan_for(Path(temporary), "checks.json", json.dumps({"check4": "FAIL", "check1": "PASS"}))
            self.assertEqual(len(data["plan"]), 1)
            self.assertEqual(data["plan"][0]["check"], "check4")
            self.assertEqual(data["plan"][0]["category"], "question-delivery")

    def test_empty_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = write_findings(Path(temporary), "empty.txt", "")
            result = run("--skill", "demo", "--findings", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("No findings", result.stdout)
            data = plan_for(Path(temporary), "empty.txt", "", "--json")
            self.assertEqual(data["plan"], [])

    def test_orders_by_gain_then_effort(self):
        payload = [
            {"check": "check5", "status": "WARN", "message": "no next-step handoff"},
            {
                "check": "check4",
                "status": "FAIL",
                "message": "no ask-before-write",
                "files": ["SKILL.md", "references/a.md", "references/b.md"],
            },
            {"check": "check3", "status": "FAIL", "message": "no verdict keyword"},
            {"check": "check1", "status": "WARN", "message": "frontmatter field missing"},
            {"status": "WARN", "message": "hardcoded platform path"},
        ]
        with tempfile.TemporaryDirectory() as temporary:
            data = plan_for(Path(temporary), "order.json", json.dumps(payload))
            order = [entry["check"] for entry in data["plan"]]
            self.assertEqual(order, ["check3", "check4", "check5", "check1", None])
            self.assertEqual([entry["rank"] for entry in data["plan"]], [1, 2, 3, 4, 5])
            gains = [entry["expected_gain"] for entry in data["plan"]]
            self.assertEqual(gains, ["high", "high", "medium", "medium", "low"])
            self.assertEqual(data["plan"][0]["effort"], "S")
            self.assertEqual(data["plan"][1]["effort"], "L")

    def test_text_table_has_every_column(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = write_findings(Path(temporary), "lint.tsv", LINT)
            result = run("--skill", "demo", "--findings", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            for column in ("#", "Finding", "Category", "Effort", "Expected gain", "First edit"):
                self.assertIn(column, result.stdout)
            self.assertIn("question-delivery", result.stdout)

    def test_missing_findings_file_fails(self):
        result = run("--skill", "demo", "--findings", "/nonexistent/findings.txt")
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read findings", result.stderr)


if __name__ == "__main__":
    unittest.main()
