"""Report validation for /architecture-review.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_arch_review_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/arch-review-check.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, report: str, *args: str) -> subprocess.CompletedProcess:
    path = write(root, "report.md", report)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(path), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def problems(result: subprocess.CompletedProcess) -> list[dict]:
    return json.loads(result.stdout or "{}").get("problems", [])


class ArchReviewCheckTests(unittest.TestCase):
    def test_pass_with_gaps_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = (
                "## Architecture Review Report\n\n### Traceability Summary\n"
                "Total requirements: 2\n✅ Covered: 1\n❌ Gaps: 1\n\n"
                "### Verdict: PASS\n"
            )
            result = run(root, report)
            self.assertTrue(any(item["check"] == "verdict-coverage" for item in problems(result)))

    def test_matrix_adr_must_exist_and_be_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/combat.md", "# Combat\n")
            write(root, "docs/architecture/adr-0003-hitbox.md", "# ADR-0003\n\n## Status\nProposed\n")
            report = (
                "## Architecture Review Report\n\n"
                "| Requirement ID | GDD | System | Requirement | ADR Coverage | Status |\n"
                "|---|---|---|---|---|---|\n"
                "| TR-combat-001 | combat.md | Combat | Hitbox | ADR-0003 | ✅ |\n"
                "| TR-combat-002 | combat.md | Combat | Aim | ADR-9999 | ❌ |\n\n"
                "### Verdict: CONCERNS\n"
            )
            result = run(root, report)
            entries = problems(result)
            self.assertTrue(any(item["check"] == "matrix-status" for item in entries), entries)
            self.assertTrue(any(item["check"] == "matrix-adr" for item in entries), entries)

    def test_summary_counts_cannot_exceed_total(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = (
                "## Architecture Review Report\n\n### Traceability Summary\n"
                "Total requirements: 2\n✅ Covered: 2\n❌ Gaps: 1\n\n"
                "### Verdict: CONCERNS\n"
            )
            result = run(root, report)
            self.assertTrue(any(item["check"] == "summary-counts" for item in problems(result)))

    def test_clean_report_passes_strict(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "docs/architecture/architecture.md", "# Architecture\n")
            write(root, "docs/architecture/adr-0003-hitbox.md", "# ADR-0003\n\n## Status\nAccepted\n")
            write(root, "design/gdd/combat.md", "# Combat\n")
            report = (
                "## Architecture Review Report\n\n### Traceability Summary\n"
                "Total requirements: 1\n✅ Covered: 1\n⚠️ Partial: 0\n❌ Gaps: 0\n\n"
                "| Requirement ID | GDD | System | Requirement | ADR Coverage | Status |\n"
                "|---|---|---|---|---|---|\n"
                "| TR-combat-001 | combat.md | Combat | Hitbox | ADR-0003 | ✅ |\n\n"
                "### Verdict: PASS\n"
            )
            result = run(root, report, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(json.loads(result.stdout)["counts"]["error"], 0)


if __name__ == "__main__":
    unittest.main()
