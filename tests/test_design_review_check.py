"""Contract validation for a /design-review report.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_design_review_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/design-review-check.py"

GDD = """# Combat

## Overview
Damage.

## Detailed Design
Rules.

## Formulas
damage = attack * multiplier

## Edge Cases
Clamp at zero.

## Dependencies
| System | Direction | Nature of Dependency |
|---|---|---|
| [Inventory] | This depends on Inventory | Item effects |

## Acceptance Criteria
- [ ] Player HP is exactly 100 at level 1
"""


def run(root: Path, report: str, *args: str) -> subprocess.CompletedProcess:
    report_path = root / "report.md"
    report_path.write_text(report, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report_path), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def data(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout or "{}")


class DesignReviewCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / "design/gdd").mkdir(parents=True)
        (self.root / "design/gdd/combat.md").write_text(GDD, encoding="utf-8")

    def tearDown(self):
        self.temporary.cleanup()

    def test_approved_with_blocking_finding_is_an_error(self):
        report = (
            "## Design Review: Combat\n\n### Completeness: 6/6 sections present\n\n"
            "### Required Before Implementation\n1. [game-designer] Formulas: damage can go negative.\n\n"
            "### Verdict: APPROVED\n"
        )
        result = run(self.root, report, "--doc", "design/gdd/combat.md", "--workflow", "standard")
        checks = [item["check"] for item in data(result)["problems"]]
        self.assertIn("verdict-findings", checks)

    def test_revision_verdict_needs_findings(self):
        report = "## Design Review: Combat\n\n### Verdict: NEEDS REVISION\n"
        result = run(self.root, report)
        checks = [item["check"] for item in data(result)["problems"]]
        self.assertIn("verdict-findings", checks)

    def test_hardcoded_eight_at_standard_is_an_error(self):
        report = (
            "## Design Review: Combat\n\n### Completeness: 5/8 sections present\n\n"
            "### Verdict: APPROVED\n"
        )
        result = run(self.root, report, "--doc", "design/gdd/combat.md", "--workflow", "standard")
        problems = data(result)["problems"]
        self.assertTrue(any(item["check"] == "completeness-denominator" for item in problems), problems)

    def test_dependency_graph_claim_is_checked(self):
        report = (
            "## Design Review: Combat\n\n### Dependency Graph\n"
            "- ✗ inventory.md — NOT FOUND\n\n### Verdict: APPROVED\n"
        )
        (self.root / "design/gdd/inventory.md").write_text("# Inventory\n", encoding="utf-8")
        result = run(self.root, report, "--doc", "design/gdd/combat.md")
        problems = data(result)["problems"]
        self.assertTrue(any(item["check"] == "dependency-graph" for item in problems), problems)

    def test_untestable_acceptance_criterion_is_warned(self):
        (self.root / "design/gdd/combat.md").write_text(
            GDD + "- [ ] Damage feels balanced\n", encoding="utf-8"
        )
        report = "## Design Review: Combat\n\n### Verdict: APPROVED\n"
        result = run(self.root, report, "--doc", "design/gdd/combat.md")
        problems = data(result)["problems"]
        self.assertTrue(any(item["check"] == "acceptance-criteria" for item in problems), problems)

    def test_missing_receipt_is_an_error(self):
        log = self.root / "design/gdd/reviews/combat-review-log.md"
        log.parent.mkdir(parents=True)
        log.write_text("## Review — 2026-12-14 — Verdict: APPROVED\nReview mode: lean\n", encoding="utf-8")
        report = "## Design Review: Combat\n\n### Verdict: APPROVED\n"
        result = run(self.root, report, "--doc", "design/gdd/combat.md")
        problems = data(result)["problems"]
        self.assertTrue(any(item["check"] == "receipt" for item in problems), problems)

    def test_clean_report_passes_strict(self):
        report = (
            "## Design Review: Combat\n\n### Completeness: 6/6 sections present\n\n"
            "### Dependency Graph\n- ✓ inventory.md — exists\n\n"
            "### Verdict: APPROVED\n"
        )
        (self.root / "design/gdd/inventory.md").write_text("# Inventory\n", encoding="utf-8")
        result = run(self.root, report, "--doc", "design/gdd/combat.md", "--workflow", "standard", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(data(result)["counts"]["error"], 0)


if __name__ == "__main__":
    unittest.main()
