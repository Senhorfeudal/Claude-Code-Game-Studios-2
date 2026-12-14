"""Fix planner for /design-review Phase 5: ledger findings to an ordered plan.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_design_fix_plan.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/design-fix-plan.py"

COMBAT_GDD = """# Combat System

## Overview
Melee combat resolves one attack against one target.

## Detailed Design
### Core Rules
Attack rolls against defense and the difference becomes damage.

## Formulas
damage = max(0, attack - defense)

## Edge Cases
- Defense above attack.

## Dependencies
- enemy-definition-data
- loot-system

## Acceptance Criteria
- A hit deals damage equal to attack minus defense.
"""


def write_gdd(root: Path, text: str = COMBAT_GDD) -> Path:
    path = root / "design/gdd/combat.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_ledger(root: Path, findings: list[dict], verdict: str = "NEEDS REVISION") -> Path:
    directory = root / "design/gdd/reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "combat-review.json"
    path.write_text(
        json.dumps(
            {
                "doc": "design/gdd/combat.md",
                "date": "2026-12-14",
                "verdict": verdict,
                "findings": findings,
            }
        ),
        encoding="utf-8",
    )
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def plan(root: Path, ledger: Path, *args: str) -> dict:
    result = run("--ledger", str(ledger), "--root", str(root), "--json", *args)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class DesignFixPlanTests(unittest.TestCase):
    def test_blocking_findings_order_by_severity_then_age(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root)
            ledger = write_ledger(
                root,
                [
                    {"section": "Formulas", "severity": "recommended", "title": "Naming drift", "reviews_open": 5},
                    {"section": "Edge Cases", "severity": "blocking", "title": "Newer blocker", "reviews_open": 1},
                    {"section": "Formulas", "severity": "blocking", "title": "Older blocker", "reviews_open": 3},
                ],
            )
            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            output = result.stdout
            self.assertLess(output.index("Older blocker"), output.index("Newer blocker"))
            self.assertLess(output.index("Newer blocker"), output.index("Naming drift"))

    def test_fixed_and_waived_findings_are_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root)
            ledger = write_ledger(
                root,
                [
                    {"section": "Formulas", "severity": "blocking", "title": "Already fixed", "status": "fixed"},
                    {"section": "Scope", "severity": "blocking", "title": "Accepted risk", "status": "waived"},
                    {"section": "Edge Cases", "severity": "recommended", "title": "Still open", "status": "open"},
                ],
            )
            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Already fixed", result.stdout)
            self.assertNotIn("Accepted risk", result.stdout)
            self.assertIn("Still open", result.stdout)
            self.assertIn("Skipped: 2", result.stdout)

    def test_related_gdds_come_from_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root)
            ledger = write_ledger(
                root,
                [
                    {
                        "section": "Formulas",
                        "severity": "blocking",
                        "title": "enemy-definition-data damage value disagrees with the registry",
                    }
                ],
            )
            data = plan(root, ledger)
            self.assertEqual(data["items"][0]["related_gdds"], ["enemy-definition-data"])
            self.assertNotIn("loot-system", data["items"][0]["related_gdds"])

    def test_empty_plan_says_nothing_to_fix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root)
            ledger = write_ledger(
                root,
                [
                    {"section": "Formulas", "severity": "blocking", "title": "Done", "status": "fixed"},
                    {"section": "Scope", "severity": "recommended", "title": "Waived", "status": "waived"},
                ],
            )
            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Nothing to fix", result.stdout)
            self.assertNotIn("| # |", result.stdout)
            data = plan(root, ledger)
            self.assertEqual(data["items"], [])
            self.assertIn("Nothing to fix", data["message"])

    def test_heading_resolution_and_fix_category(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root)
            ledger = write_ledger(
                root,
                [
                    {"section": "Detailed Rules", "severity": "blocking", "title": "Rule is ambiguous"},
                    {
                        "section": "Acceptance Criteria",
                        "severity": "recommended",
                        "title": "Criterion is not testable",
                    },
                ],
            )
            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("`## Detailed Design`", result.stdout)
            self.assertIn("testability", result.stdout)

    def test_out_refuses_to_overwrite_the_gdd(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd = write_gdd(root)
            ledger = write_ledger(
                root,
                [{"section": "Formulas", "severity": "blocking", "title": "Negative damage"}],
            )
            result = run("--ledger", str(ledger), "--root", str(root), "--out", str(gdd))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("refusing to overwrite the GDD", result.stderr)
            self.assertEqual(gdd.read_text(encoding="utf-8"), COMBAT_GDD)


if __name__ == "__main__":
    unittest.main()
