"""Architecture review ledger: coverage history of the GDD → ADR matrix.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_arch_review_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/arch-review-ledger.py"


def write_ledger(root: Path, date: str, requirements: list[dict], verdict: str = "CONCERNS") -> Path:
    directory = root / "docs/architecture"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"architecture-review-{date}.json"
    path.write_text(
        json.dumps({"date": date, "verdict": verdict, "requirements": requirements}),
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


class ArchReviewLedgerTests(unittest.TestCase):
    def test_diff_classifies_requirements(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root, "2026-11-01",
                [
                    {"tr": "TR-combat-001", "gdd": "combat.md", "requirement": "Hitbox", "adrs": ["ADR-0003"], "status": "partial"},
                    {"tr": "TR-inventory-001", "gdd": "inventory.md", "requirement": "Storage", "adrs": ["ADR-0005"], "status": "gap"},
                ],
            )
            new = write_ledger(
                root, "2026-12-14",
                [
                    {"tr": "TR-combat-001", "gdd": "combat.md", "requirement": "Hitbox", "adrs": ["ADR-0003"], "status": "covered"},
                    {"tr": "TR-inventory-001", "gdd": "inventory.md", "requirement": "Storage", "adrs": ["ADR-0005"], "status": "gap"},
                ],
            )
            result = run("diff", str(new))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RECURRING 1", result.stdout)
            self.assertIn("RESOLVED 1", result.stdout)
            self.assertIn("COVERAGE: covered=1", result.stdout)

    def test_reopened_when_covered_regresses(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(root, "2026-11-01", [{"tr": "TR-a-001", "gdd": "a.md", "requirement": "X", "status": "covered"}])
            new = write_ledger(root, "2026-12-14", [{"tr": "TR-a-001", "gdd": "a.md", "requirement": "X", "status": "gap"}])
            result = run("diff", str(new))
            self.assertIn("REOPENED 1", result.stdout)

    def test_trend_and_impact(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(root, "2026-11-01", [{"tr": "TR-a-001", "gdd": "a.md", "requirement": "X", "adrs": ["ADR-0003"], "status": "gap"}])
            write_ledger(root, "2026-12-14", [{"tr": "TR-a-001", "gdd": "a.md", "requirement": "X", "adrs": ["ADR-0003"], "status": "covered"}])
            trend = run("trend", "--root", str(root))
            self.assertIn("| 2026-12-14 |", trend.stdout)
            impact = run("impact", "ADR-0003", "--root", str(root))
            self.assertIn("1 requirement(s) depend on it", impact.stdout)
            self.assertIn("TR-a-001", impact.stdout)


if __name__ == "__main__":
    unittest.main()
