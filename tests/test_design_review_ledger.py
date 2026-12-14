"""Design review ledger: stable findings across reviews of one GDD.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_design_review_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/design-review-ledger.py"


def write_ledger(root: Path, date: str, findings: list[dict], verdict: str = "NEEDS REVISION") -> Path:
    directory = root / "design/gdd/reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"combat-review-{date}.json"
    path.write_text(
        json.dumps({"doc": "design/gdd/combat.md", "date": date, "verdict": verdict, "findings": findings}),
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


class DesignReviewLedgerTests(unittest.TestCase):
    def test_diff_classifies_findings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root, "2026-11-01",
                [
                    {"section": "Formulas", "severity": "blocking", "title": "Negative damage", "status": "open"},
                    {"section": "Dependencies", "severity": "recommended", "title": "Missing GDD", "status": "fixed"},
                    {"section": "Edge Cases", "severity": "recommended", "title": "Overflow", "status": "open"},
                ],
            )
            new = write_ledger(
                root, "2026-12-14",
                [
                    {"section": "Formulas", "severity": "blocking", "title": "Negative damage"},
                    {"section": "Dependencies", "severity": "recommended", "title": "Missing GDD"},
                ],
            )
            result = run("diff", str(new))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RECURRING 1", result.stdout)
            self.assertIn("REOPENED 1", result.stdout)
            self.assertIn("RESOLVED 1", result.stdout)
            self.assertIn("open 2 review(s)", result.stdout)

    def test_prior_verdict_resolved_is_computed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root, "2026-11-01",
                [{"section": "Formulas", "severity": "blocking", "title": "Negative damage", "status": "open"}],
            )
            new = write_ledger(root, "2026-12-14", [], verdict="APPROVED")
            result = run("diff", str(new))
            self.assertIn("PRIOR VERDICT RESOLVED: Yes", result.stdout)

    def test_status_lists_open_findings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root, "2026-12-14",
                [{"section": "Formulas", "severity": "blocking", "title": "Negative damage", "status": "open"}],
            )
            result = run("status", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Negative damage", result.stdout)
            self.assertIn("1 open", result.stdout)


if __name__ == "__main__":
    unittest.main()
