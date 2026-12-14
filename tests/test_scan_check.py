"""External scan check for /brainstorm: sources, staleness, proposals, JSON view.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_scan_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/scan-check.py"
TODAY = date.today()


def iso(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def scan(
    scanned: str | None = None,
    source_rows: list[str] | None = None,
    proposal_rows: list[str] | None = None,
) -> str:
    scanned = scanned if scanned is not None else iso(5)
    sources = source_rows if source_rows is not None else [
        f"| S1 | https://example.com/post | shop pacing | {iso(30)} | none | High |"
    ]
    proposals = proposal_rows if proposal_rows is not None else [
        "| IMPROVEMENT | Add a shop between runs | S1 | High | game-designer | proposed | - |"
    ]
    return f"""# External scan — roguelike deckbuilders

- Project kind: game
- Sector: roguelike deckbuilders
- Scanned: {scanned} — engine/platform/stage: Web / browser / prototype
- Decision informed: whether to add a shop between runs

## Sources
| Source | URL | What it shows | Recency | Licence | Evidence strength |
| --- | --- | --- | --- | --- | --- |
{chr(10).join(sources)}

## What is different out there
- S1: shops between runs lower frustration.

## Reapplication proposals
| Type | Proposal | Evidence | Confidence | Owner skill/agent | Status | Applied to |
| --- | --- | --- | --- | --- | --- | --- |
{chr(10).join(proposals)}
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )


class ScanCheckTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def check(self, text: str, json_text: str | None = None) -> dict:
        write(self.root, "design/external-scan.md", text)
        if json_text is not None:
            write(self.root, "design/external-scan.json", json_text)
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def checks(self, data: dict) -> set[str]:
        return {problem["check"] for problem in data["problems"]}

    def test_clean_scan(self):
        data = self.check(scan())
        self.assertEqual(data["counts"], {"error": 0, "warning": 0, "info": 0})
        self.assertEqual(data["problems"], [])

    def test_missing_scan(self):
        result = run(self.root)
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertIn("scan-missing", self.checks(data))
        strict = run(self.root, "--strict")
        self.assertEqual(strict.returncode, 1)

    def test_no_sources(self):
        data = self.check(scan(source_rows=[]))
        self.assertIn("sources-empty", self.checks(data))

    def test_stale_scan(self):
        data = self.check(scan(scanned=iso(40)))
        stale = [problem for problem in data["problems"] if problem["check"] == "scan-stale"]
        self.assertEqual(len(stale), 1)
        self.assertIn("40 days", stale[0]["message"])
        self.assertEqual(data["counts"]["error"], 0)

    def test_stale_source(self):
        data = self.check(
            scan(source_rows=[f"| S1 | https://example.com/post | old | {iso(400)} | none | Low |"])
        )
        self.assertIn("source-stale", self.checks(data))

    def test_proposal_without_status(self):
        data = self.check(
            scan(proposal_rows=["| IMPROVEMENT | Add a shop | S1 | High | game-designer | | - |"])
        )
        self.assertIn("proposal-status", self.checks(data))

    def test_declined_without_reason(self):
        data = self.check(
            scan(
                proposal_rows=[
                    "| IMPROVEMENT | Add a shop | S1 | High | game-designer | declined | - |"
                ]
            )
        )
        self.assertIn("proposal-reason", self.checks(data))

    def test_md_json_disagreement(self):
        machine = {
            "scan_id": "SCAN-2026-12-14-001",
            "proposals": [
                {
                    "id": "SCAN-2026-12-14-001-P1",
                    "type": "IMPROVEMENT",
                    "proposal": "Add a shop between runs",
                    "status": "applied",
                }
            ],
        }
        data = self.check(scan(), json.dumps(machine))
        self.assertIn("json-status", self.checks(data))
        self.assertNotIn("json-id", self.checks(data))
        self.assertEqual(data["counts"]["error"], 0)


if __name__ == "__main__":
    unittest.main()
