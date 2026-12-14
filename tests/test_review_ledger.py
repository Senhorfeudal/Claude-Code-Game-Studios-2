"""Ledger operations for /review-all-gdds reports.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_review_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/review-ledger.py"


def write_ledger(root: Path, date: str, findings: list[dict], **extra) -> Path:
    directory = root / "design/gdd"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"gdd-cross-review-{date}.json"
    path.write_text(
        json.dumps({"date": date, "review_id": f"GCR-{date}", "findings": findings, **extra}),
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


class ReviewLedgerTests(unittest.TestCase):
    def test_diff_classifies_new_recurring_reopened_and_resolved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root,
                "2026-11-01",
                [
                    {"category": "consistency", "check": "2a", "severity": "warning",
                     "title": "Asymmetry", "gdds": ["a.md"], "status": "open",
                     "first_seen": "2026-10-01", "reviews_open": 2},
                    {"category": "consistency", "check": "2c", "severity": "blocking",
                     "title": "Stale ref", "gdds": ["b.md"], "status": "fixed",
                     "first_seen": "2026-10-01", "reviews_open": 1},
                    {"category": "design-theory", "check": "3d", "severity": "blocking",
                     "title": "No sink", "gdds": ["c.md"], "status": "open",
                     "first_seen": "2026-11-01", "reviews_open": 1},
                ],
            )
            new = write_ledger(
                root,
                "2026-12-14",
                [
                    {"category": "consistency", "check": "2a", "severity": "warning",
                     "title": "Asymmetry", "gdds": ["a.md"]},
                    {"category": "consistency", "check": "2c", "severity": "blocking",
                     "title": "Stale ref", "gdds": ["b.md"]},
                    {"category": "scenario", "check": "4b", "severity": "blocking",
                     "title": "Double level-up", "gdds": ["d.md"]},
                ],
            )
            result = run("diff", str(new))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("NEW 1", result.stdout)
            self.assertIn("RECURRING 1", result.stdout)
            self.assertIn("REOPENED 1", result.stdout)
            self.assertIn("RESOLVED 1", result.stdout)
            self.assertIn("open 3 review(s)", result.stdout)

    def test_diff_write_enriches_the_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root, "2026-11-01",
                [{"category": "consistency", "check": "2a", "severity": "warning",
                  "title": "Asymmetry", "gdds": ["a.md"], "status": "open",
                  "first_seen": "2026-10-01", "reviews_open": 2}],
            )
            new = write_ledger(
                root, "2026-12-14",
                [{"category": "consistency", "check": "2a", "severity": "warning",
                  "title": "Asymmetry", "gdds": ["a.md"]}],
            )
            run("diff", str(new), "--write")
            data = json.loads(new.read_text(encoding="utf-8"))
            finding = data["findings"][0]
            self.assertEqual(finding["transition"], "recurring")
            self.assertEqual(finding["reviews_open"], 3)
            self.assertEqual(finding["first_seen"], "2026-10-01")
            self.assertIn("fingerprint", finding)

    def test_gate_strict_fails_on_blocking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root, "2026-12-14",
                [{"category": "consistency", "check": "2c", "severity": "blocking",
                  "title": "Stale ref", "gdds": ["b.md"], "status": "open"}],
            )
            result = run("gate", str(path), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("GATE: FAIL", result.stdout)

    def test_graph_puts_upstream_systems_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root, "2026-12-14",
                [{"category": "consistency", "check": "2a", "severity": "warning",
                  "title": "Asymmetry", "gdds": ["combat.md"], "status": "open"}],
                dependencies={"combat.md": ["inventory.md"]},
            )
            result = run("graph", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            order = result.stdout.split("FIX ORDER (upstream first): ", 1)[1].strip()
            self.assertLess(order.index("inventory.md"), order.index("combat.md"))
            self.assertIn("combat --> inventory", result.stdout)


if __name__ == "__main__":
    unittest.main()
