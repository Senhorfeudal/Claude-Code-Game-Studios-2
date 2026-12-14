"""Code review ledger for the lead-programmer's review block.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_code_review_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/code-review-ledger.py"
LEDGER = Path("production/qa/reviews/code-review-ledger.json")

X = (
    "src/combat/attack.gd:42",
    "blocking",
    "correctness",
    "Off-by-one in hitbox range",
    "Use an inclusive range",
)
Y = (
    "src/combat/attack.gd:50",
    "major",
    "readability",
    "Magic number 3",
    "Extract a named constant",
)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def review_block(rows, verdict="REQUEST CHANGES", scope="combat system") -> str:
    counts = {name: 0 for name in ("blocking", "major", "minor", "nit")}
    lines = []
    for index, (file_line, severity, category, finding, fix) in enumerate(rows, 1):
        counts[severity] += 1
        lines.append(f"| {index} | {file_line} | {severity} | {category} | {finding} | {fix} |")
    return (
        f"## Code Review: {scope}\n"
        f"Verdict: {verdict}\n"
        f"Findings: {len(rows)} (blocking {counts['blocking']}, major {counts['major']}, "
        f"minor {counts['minor']}, nit {counts['nit']})\n\n"
        "| # | File:line | Severity | Category | Finding | Suggested fix |\n"
        "|---|---|---|---|---|---|\n" + "\n".join(lines) + "\n\nNot assessed: none\n"
    )


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class CodeReviewLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def record(self, text: str, scope: str = "combat system", name: str = "review.md"):
        report = write(self.root, name, text)
        return run(self.root, "record", "--scope", scope, "--report", str(report))

    def ledger(self) -> dict:
        return json.loads((self.root / LEDGER).read_text(encoding="utf-8"))

    def test_record_a_valid_block(self):
        result = self.record(review_block([X, Y]))
        self.assertEqual(result.returncode, 0, result.stderr)
        review = self.ledger()["reviews"][0]
        self.assertEqual(review["scope"], "combat system")
        self.assertEqual(review["verdict"], "REQUEST CHANGES")
        self.assertEqual(len(review["findings"]), 2)
        blocking = review["findings"][0]
        self.assertEqual(blocking["file"], "src/combat/attack.gd")
        self.assertEqual(blocking["line"], 42)
        self.assertEqual(blocking["severity"], "blocking")
        self.assertEqual(blocking["category"], "correctness")
        self.assertEqual(blocking["fix"], "Use an inclusive range")
        self.assertEqual(blocking["status"], "open")
        self.assertEqual(blocking["first_seen"], review["date"])
        self.assertEqual(blocking["reviews_open"], 1)

    def test_record_rejects_a_malformed_block(self):
        result = self.record(review_block([X]).replace("Verdict: REQUEST CHANGES\n", ""))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Verdict", result.stderr)
        self.assertFalse((self.root / LEDGER).exists())

        mismatched = review_block([X]).replace("Findings: 1 (blocking 1", "Findings: 2 (blocking 1")
        result = self.record(mismatched)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("disagrees with the table", result.stderr)

    def test_record_rejects_request_changes_without_blocking_rows(self):
        result = self.record(review_block([Y], verdict="REQUEST CHANGES"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("zero blocking rows", result.stderr)
        self.assertFalse((self.root / LEDGER).exists())

    def test_diff_classifies_recurring_and_resolved(self):
        self.assertEqual(self.record(review_block([X, Y])).returncode, 0)
        path = self.root / LEDGER
        ledger = json.loads(path.read_text(encoding="utf-8"))
        ledger["reviews"][0]["date"] = "2026-01-01"
        for finding in ledger["reviews"][0]["findings"]:
            finding["first_seen"] = "2026-01-01"
        path.write_text(json.dumps(ledger), encoding="utf-8")

        moved = ("src/combat/attack.gd:44",) + X[1:]
        self.assertEqual(self.record(review_block([moved])).returncode, 0)

        result = run(self.root, "diff", "--scope", "combat system", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)[0]
        self.assertEqual(report["counts"]["recurring"], 1)
        self.assertEqual(report["counts"]["resolved"], 1)
        recurring = report["findings"][0]
        self.assertEqual(recurring["transition"], "recurring")
        self.assertEqual(recurring["first_seen"], "2026-01-01")
        self.assertEqual(recurring["reviews_open"], 2)
        self.assertEqual(report["resolved"][0]["finding"], "Magic number 3")

    def test_status_lists_open_findings(self):
        self.assertEqual(self.record(review_block([X, Y])).returncode, 0)
        self.assertEqual(self.record(review_block([X])).returncode, 0)

        result = run(self.root, "status", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        open_findings = json.loads(result.stdout)["open"]
        self.assertEqual(
            [item["finding"] for item in open_findings], ["Off-by-one in hitbox range"]
        )
        self.assertEqual(open_findings[0]["reviews_open"], 2)

        text = run(self.root, "status").stdout
        self.assertIn("- blocking src/combat/attack.gd:42", text)
        self.assertNotIn("Magic number 3", text)


if __name__ == "__main__":
    unittest.main()
