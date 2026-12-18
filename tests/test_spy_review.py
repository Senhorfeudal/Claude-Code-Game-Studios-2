"""Review-loop ledger for artifacts created from a spy scan.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_spy_review.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/spy-review.py"


def write_scan(root: Path, reviews: list[dict] | None = None) -> Path:
    path = root / "design/external-scan.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "scan_id": "SCAN-2026-12-18-001",
                "sector": "roguelike deckbuilders",
                "sources": [],
                "proposals": [],
                "reviews": reviews or [],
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


class SpyReviewTests(unittest.TestCase):
    def test_approved_review_closes_the_loop(self):
        with tempfile.TemporaryDirectory() as temporary:
            scan = write_scan(Path(temporary))
            result = run(
                "record", "--scan", str(scan), "--artifact", "design/game-brief.md",
                "--verdict", "APPROVED", "--reason", "matches S1 and S2",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(scan.read_text(encoding="utf-8"))
            self.assertEqual(data["reviews"][0]["outcome"], "approved")
            check = run("loop-check", "--scan", str(scan), "--strict")
            self.assertEqual(check.returncode, 0, check.stdout)

    def test_not_approved_without_outcome_is_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            scan = write_scan(Path(temporary))
            run(
                "record", "--scan", str(scan), "--artifact", "design/game-brief.md",
                "--verdict", "NOT-APPROVED", "--reason", "contradicts S2",
                "--findings", "Features line 4 still says 20",
            )
            check = run("loop-check", "--scan", str(scan), "--strict")
            self.assertEqual(check.returncode, 1)
            self.assertIn("no outcome", check.stdout)
            status = run("status", "--scan", str(scan))
            self.assertIn("1 open review(s)", status.stdout)

    def test_kept_outcome_closes_the_loop(self):
        with tempfile.TemporaryDirectory() as temporary:
            scan = write_scan(Path(temporary))
            run(
                "record", "--scan", str(scan), "--artifact", "design/game-brief.md",
                "--verdict", "NOT-APPROVED", "--reason", "scope cut is deliberate",
                "--outcome", "kept",
            )
            check = run("loop-check", "--scan", str(scan), "--strict")
            self.assertEqual(check.returncode, 0, check.stdout)

    def test_round_three_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            scan = write_scan(Path(temporary))
            run(
                "record", "--scan", str(scan), "--artifact", "design/game-brief.md",
                "--verdict", "NOT-APPROVED", "--reason", "still off",
                "--round", "3",
            )
            check = run("loop-check", "--scan", str(scan), "--strict")
            self.assertEqual(check.returncode, 1)
            self.assertIn("exceeds 2", check.stdout)

    def test_approved_cannot_be_recorded_as_cancelled(self):
        with tempfile.TemporaryDirectory() as temporary:
            scan = write_scan(Path(temporary))
            result = run(
                "record", "--scan", str(scan), "--artifact", "x.md",
                "--verdict", "APPROVED", "--outcome", "cancelled",
            )
            self.assertNotEqual(result.returncode, 0)

    def test_not_assessed_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as temporary:
            scan = write_scan(Path(temporary))
            result = run(
                "record", "--scan", str(scan), "--artifact", "x.md",
                "--verdict", "NOT-ASSESSED",
            )
            self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
