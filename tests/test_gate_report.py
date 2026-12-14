"""Gate report renderer for /gate-check.

The markdown report must be a view of the JSON ledger, never a hand-written
copy that drifts from it. These tests render fixtures and then run the
report contract check over the output.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_gate_report.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/gate-report.py"
LEDGER = Path(__file__).resolve().parents[1] / ".claude/scripts/gate-ledger.py"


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


def section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def pass_ledger(root: Path) -> Path:
    return write_ledger(
        root,
        "2026-12-14",
        [
            {
                "kind": "artifact",
                "name": "design/gdd/game-concept.md",
                "status": "pass",
                "path": "design/gdd/game-concept.md",
                "evidence": "exists, 2.4KB",
            },
            {
                "kind": "quality",
                "name": "GDD has 8/8 required sections",
                "status": "pass",
                "evidence": "8/8",
            },
        ],
        verdict="PASS",
        computed={
            "verdict": "PASS",
            "override_allowed": False,
            "unknown_required": [],
            "declared": "PASS",
        },
        ledger={
            "previous": None,
            "counts": {"new": 2, "recurring": 0, "reopened": 0, "resolved": 0},
        },
    )


class GateReportTests(unittest.TestCase):
    def assert_contract_ok(self, markdown: str) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "gate-report.md"
            report.write_text(markdown, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(LEDGER), "contract", str(report), "--strict"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout)

    def test_pass_ledger_renders_all_sections(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = pass_ledger(Path(temporary))
            result = run("--ledger", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            output = result.stdout
            self.assertIn("## Gate Check: Pre-Production → Production", output)
            self.assertIn("**Date**: 2026-12-14", output)
            self.assertIn(f"**Ledger**: {path}", output)
            self.assertIn("### Required Artifacts: 1/1 present", output)
            self.assertIn("- [x] design/gdd/game-concept.md — exists, 2.4KB", output)
            self.assertIn("### Quality Checks: 1/1 passing", output)
            self.assertIn("### Ledger Diff", output)
            self.assertIn(
                "NEW 2 · RECURRING 0 · REOPENED 0 · RESOLVED 0", output
            )
            self.assertIn("### Blockers\nNone.", output)
            self.assertIn("### Recommendations", output)
            self.assertIn("### Verdict: PASS", output)
            self.assertIn("### Chain-of-Verification: 5 questions checked", output)
            self.assertNotIn("### Accepted Risks", output)
            self.assert_contract_ok(output)

    def test_concerns_ledger_lists_blockers_and_recommendations(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = write_ledger(
                Path(temporary),
                "2026-12-14",
                [
                    {
                        "kind": "artifact",
                        "name": "docs/architecture/",
                        "status": "concerns",
                        "required": True,
                        "evidence": "only 1 ADR",
                    },
                    {
                        "kind": "quality",
                        "name": "tests",
                        "status": "not-assessed",
                        "required": True,
                        "evidence": "no test runner",
                    },
                    {
                        "kind": "artifact",
                        "name": "design/gdd/game-concept.md",
                        "status": "pass",
                    },
                ],
                verdict="CONCERNS",
                accepted_risks=[
                    {
                        "item": "GATE-2026-12-14-I01",
                        "risk": "architecture docs incomplete",
                        "accepted": "2026-12-14",
                        "still_open": True,
                    }
                ],
            )
            result = run("--ledger", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            output = result.stdout
            self.assertIn("### Required Artifacts: 1/2 present", output)
            self.assertIn("### Quality Checks: 0/1 passing", output)
            self.assertIn("- [?] tests — NOT ASSESSED: no test runner", output)
            self.assertIn("### Verdict: CONCERNS", output)
            blockers = section(output, "### Blockers", "### Recommendations")
            self.assertIn("1. **tests** [NOT ASSESSED]", blockers)
            self.assertNotIn("docs/architecture", blockers)
            recommendations = section(output, "### Recommendations", "### Verdict")
            self.assertIn("**docs/architecture/** [CONCERNS] — only 1 ADR", recommendations)
            accepted = section(output, "### Accepted Risks", "### Chain-of-Verification")
            self.assertIn("accepted by the user, 2026-12-14", accepted)
            self.assertIn("[still open]", accepted)
            self.assert_contract_ok(output)

    def test_declared_pass_with_computed_fail_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = write_ledger(
                Path(temporary),
                "2026-12-14",
                [
                    {
                        "kind": "artifact",
                        "name": "docs/architecture/",
                        "status": "fail",
                        "required": True,
                    }
                ],
                verdict="PASS",
                computed={
                    "verdict": "FAIL",
                    "override_allowed": False,
                    "unknown_required": [],
                    "declared": "PASS",
                },
            )
            result = run("--ledger", str(path))
            self.assertEqual(result.returncode, 3)
            self.assertIn("MISMATCH", result.stderr)
            self.assertIn("declares PASS", result.stderr)
            self.assertIn("compute FAIL", result.stderr)
            self.assertNotIn("## Gate Check", result.stdout)

    def test_out_writes_the_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = pass_ledger(root)
            out = root / "production/gate-checks/gate-production-2026-12-14.md"
            result = run("--ledger", str(path), "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(out.is_file())
            self.assertIn("Wrote", result.stdout)
            self.assertNotIn("## Gate Check", result.stdout)
            text = out.read_text(encoding="utf-8")
            self.assertIn("## Gate Check: Pre-Production → Production", text)
            self.assert_contract_ok(text)

    def test_json_mirrors_the_markdown_sections(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = pass_ledger(Path(temporary))
            result = run("--ledger", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["transition"], "Pre-Production → Production")
            self.assertEqual(data["verdict"]["computed"], "PASS")
            self.assertEqual(data["artifacts"]["present"], 1)
            self.assertEqual(data["artifacts"]["required"], 1)
            self.assertEqual(data["quality"]["passing"], 1)
            self.assertEqual(data["blockers"], [])
            self.assertIn("5 questions checked", data["chain_of_verification"])

    def test_evidence_findings_land_in_recommendations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = pass_ledger(root)
            evidence = root / "gate-evidence.json"
            evidence.write_text(
                json.dumps(
                    {
                        "counts": {"warning": 1, "info": 1},
                        "findings": [
                            {
                                "check": "smoke",
                                "severity": "warning",
                                "file": "smoke-2026-12-01.md",
                                "line": 12,
                                "message": "smoke report predates the code root",
                            },
                            {
                                "check": "adr",
                                "severity": "info",
                                "file": "",
                                "line": 0,
                                "message": "2 ADR(s), 1 Accepted",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            result = run("--ledger", str(path), "--evidence", str(evidence))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                "- Evidence [warning] smoke: smoke report predates the code root "
                "(smoke-2026-12-01.md:12)",
                result.stdout,
            )
            self.assertNotIn("Evidence [info]", result.stdout)


if __name__ == "__main__":
    unittest.main()
