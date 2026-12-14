"""Persistent accepted-risk register for /gate-check.

The register outlives a single gate ledger, so these tests pin the properties
that make it trustworthy: stable ids that are never reused, expiry by review
date, carry ordering (expired first) and closing that keeps the entry.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_risk_register.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/risk-register.py"
REGISTER = "production/gate-checks/accepted-risks.json"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def read_register(root: Path) -> list[dict]:
    path = root / REGISTER
    return json.loads(path.read_text(encoding="utf-8"))["risks"]


def add(root: Path, gate: str, item: str, risk: str, *extra: str) -> str:
    result = run(
        "add",
        "--gate", gate,
        "--item", item,
        "--risk", risk,
        "--root", str(root),
        *extra,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


class RiskRegisterTests(unittest.TestCase):
    def test_add_and_list(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = add(
                root,
                "pre-production",
                "GATE-2026-12-14-I03",
                "architecture docs incomplete",
                "--today", "2026-12-01",
                "--review-days", "30",
                "--owner", "lead",
            )
            self.assertIn("RISK-pre-production-01", output)
            self.assertIn("2026-12-31", output)  # 2026-12-01 + 30 days

            risks = read_register(root)
            self.assertEqual(len(risks), 1)
            entry = risks[0]
            self.assertEqual(entry["id"], "RISK-pre-production-01")
            self.assertEqual(entry["gate"], "pre-production")
            self.assertEqual(entry["item"], "GATE-2026-12-14-I03")
            self.assertEqual(entry["risk"], "architecture docs incomplete")
            self.assertEqual(entry["accepted"], "2026-12-01")
            self.assertEqual(entry["review_by"], "2026-12-31")
            self.assertEqual(entry["owner"], "lead")
            self.assertEqual(entry["status"], "open")

            listed = run("list", "--root", str(root))
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn("RISK-pre-production-01 [open]", listed.stdout)

            as_json = run("list", "--root", str(root), "--json")
            data = json.loads(as_json.stdout)
            self.assertEqual(data["counts"]["total"], 1)
            self.assertEqual(data["counts"]["open"], 1)
            self.assertEqual(data["risks"][0]["id"], "RISK-pre-production-01")

    def test_ids_are_stable_and_never_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            add(root, "production", "I01", "first risk", "--today", "2026-12-01")
            add(root, "production", "I02", "second risk", "--today", "2026-12-01")
            closed = run(
                "close", "RISK-production-01",
                "--reason", "fixed",
                "--root", str(root),
            )
            self.assertEqual(closed.returncode, 0, closed.stderr)
            output = add(
                root, "production", "I03", "third risk", "--today", "2026-12-01"
            )
            self.assertIn("RISK-production-03", output)
            ids = [entry["id"] for entry in read_register(root)]
            self.assertEqual(
                ids,
                ["RISK-production-01", "RISK-production-02", "RISK-production-03"],
            )
            # A closed id is kept, so it can never be handed out again.
            self.assertEqual(read_register(root)[0]["status"], "closed")

    def test_expire_marks_only_past_review_dates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            add(
                root, "production", "I01", "overdue",
                "--today", "2026-12-01", "--review-days", "10",
            )
            add(
                root, "production", "I02", "still fine",
                "--today", "2026-12-01", "--review-days", "40",
            )
            # On the review date itself it is due, not past: still open.
            on_due = run("expire", "--root", str(root), "--today", "2026-12-11")
            self.assertEqual(on_due.returncode, 0, on_due.stderr)
            self.assertEqual(
                [entry["status"] for entry in read_register(root)], ["open", "open"]
            )
            result = run("expire", "--root", str(root), "--today", "2026-12-20")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Expired 1 risk(s)", result.stdout)
            statuses = {entry["id"]: entry["status"] for entry in read_register(root)}
            self.assertEqual(statuses["RISK-production-01"], "expired")
            self.assertEqual(statuses["RISK-production-02"], "open")

    def test_carry_orders_expired_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            add(
                root, "production", "I01", "expired risk",
                "--today", "2026-12-01", "--review-days", "5",
            )
            add(
                root, "production", "I02", "open risk",
                "--today", "2026-12-01", "--review-days", "60",
            )
            add(
                root, "production", "I03", "closed risk",
                "--today", "2026-12-01", "--review-days", "60",
            )
            run("expire", "--root", str(root), "--today", "2026-12-20")
            run(
                "close", "RISK-production-03",
                "--reason", "resolved",
                "--root", str(root),
            )
            result = run("carry", "--gate", "production", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = [
                line for line in result.stdout.splitlines() if line.startswith("- RISK")
            ]
            self.assertEqual(len(lines), 2)
            self.assertIn("RISK-production-01 [expired]", lines[0])
            self.assertIn("RISK-production-02 [open]", lines[1])
            self.assertNotIn("RISK-production-03", result.stdout)
            self.assertIn("WARNING: 1 expired risk(s)", result.stdout)

    def test_carry_includes_earlier_gates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            add(root, "pre-production", "I01", "earlier risk", "--today", "2026-12-01")
            add(root, "production", "I02", "later risk", "--today", "2026-12-01")
            result = run("carry", "--gate", "production", "--root", str(root))
            self.assertIn("RISK-pre-production-01", result.stdout)
            self.assertIn("RISK-production-01", result.stdout)
            earlier = run("carry", "--gate", "pre-production", "--root", str(root))
            self.assertIn("RISK-pre-production-01", earlier.stdout)
            self.assertNotIn("RISK-production-01", earlier.stdout)

    def test_close_keeps_the_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            add(root, "production", "I01", "slow save path", "--today", "2026-12-01")
            result = run(
                "close", "RISK-production-01",
                "--reason", "save path profiled",
                "--in", "production gate",
                "--root", str(root),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            risks = read_register(root)
            self.assertEqual(len(risks), 1)
            self.assertEqual(risks[0]["status"], "closed")
            self.assertEqual(
                risks[0]["closed_in"], "production gate: save path profiled"
            )

            open_only = run("list", "--root", str(root), "--open")
            self.assertNotIn("RISK-production-01", open_only.stdout)
            everything = run("list", "--root", str(root))
            self.assertIn("RISK-production-01 [closed]", everything.stdout)
            self.assertIn("production gate: save path profiled", everything.stdout)

    def test_unknown_id_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = run(
                "close", "RISK-production-99",
                "--reason", "nope",
                "--root", str(temporary),
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("no risk with id RISK-production-99", result.stderr)


if __name__ == "__main__":
    unittest.main()
