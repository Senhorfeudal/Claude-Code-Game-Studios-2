"""Gate ledger, verdict engine and report contract for /gate-check.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_gate_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/gate-ledger.py"


def write_ledger(root: Path, date: str, items: list[dict], **extra) -> Path:
    directory = root / "production/gate-checks"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"gate-production-{date}.json"
    path.write_text(
        json.dumps({"gate": "production", "date": date, "items": items, **extra}),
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


class GateLedgerTests(unittest.TestCase):
    def test_diff_classifies_items(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root, "2026-11-01",
                [
                    {"kind": "artifact", "name": "arch.md", "status": "fail"},
                    {"kind": "quality", "name": "smoke", "status": "pass"},
                    {"kind": "manual", "name": "fun", "status": "manual"},
                ],
            )
            new = write_ledger(
                root, "2026-12-14",
                [
                    {"kind": "artifact", "name": "arch.md", "status": "not-assessed"},
                    {"kind": "quality", "name": "smoke", "status": "fail"},
                    {"kind": "manual", "name": "fun", "status": "pass"},
                ],
            )
            result = run("diff", str(new))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RECURRING 1", result.stdout)
            self.assertIn("REOPENED 1", result.stdout)
            self.assertIn("RESOLVED 1", result.stdout)

    def test_verdict_precedence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root, "2026-12-14",
                [
                    {"kind": "artifact", "name": "a", "status": "concerns"},
                    {"kind": "artifact", "name": "b", "status": "not-assessed"},
                ],
            )
            result = run("verdict", str(path))
            self.assertIn("VERDICT: CONCERNS", result.stdout)
            self.assertIn("OVERRIDE: not offered", result.stdout)

    def test_override_allowed_when_all_required_checks_ran(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root, "2026-12-14",
                [{"kind": "artifact", "name": "a", "status": "concerns"}],
            )
            result = run("verdict", str(path))
            self.assertIn("OVERRIDE: may be offered", result.stdout)

    def test_declared_verdict_mismatch_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root, "2026-12-14",
                [{"kind": "artifact", "name": "a", "status": "fail"}],
                verdict="PASS",
            )
            result = run("verdict", str(path))
            self.assertEqual(result.returncode, 3)
            self.assertIn("MISMATCH", result.stdout)

    def test_contract_rejects_pass_with_open_items(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "gate.md"
            report.write_text(
                "## Gate Check: A → B\n\n"
                "### Required Artifacts: 0/1 present\n- [ ] docs/a.md — MISSING\n\n"
                "### Quality Checks: 0/1 passing\n- [?] loop playtested\n\n"
                "### Blockers\n1. Missing docs/a.md\n\n"
                "### Recommendations\n- Write it.\n\n"
                "### Verdict: PASS\n\n"
                "### Chain-of-Verification: 5 questions checked — verdict unchanged\n",
                encoding="utf-8",
            )
            result = run("contract", str(report), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("PASS with 1 unchecked artifact(s)", result.stdout)
            self.assertIn("PASS with 1 MANUAL CHECK item(s)", result.stdout)

    def test_contract_accepts_a_consistent_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "gate.md"
            report.write_text(
                "## Gate Check: A → B\n\n"
                "### Required Artifacts: 1/1 present\n- [x] docs/a.md — exists\n\n"
                "### Quality Checks: 1/1 passing\n- [x] tests pass\n\n"
                "### Blockers\nNone.\n\n"
                "### Recommendations\n- Continue.\n\n"
                "### Verdict: PASS\n\n"
                "### Chain-of-Verification: 5 questions checked — verdict unchanged\n",
                encoding="utf-8",
            )
            result = run("contract", str(report), "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("CONTRACT: OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
