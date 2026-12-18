"""Deterministic source scoring for the external scan.

Covers the documented factors (recency, source type, corroboration), the
strength thresholds, the proposal minimum and the --write approval boundary.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_source_score.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/source-score.py"
SCAN = "design/external-scan.json"
MD_SCAN = "design/external-scan.md"
TODAY = date.today().isoformat()


def iso(days_ago: int) -> str:
    return (date.today() - timedelta(days=days_ago)).isoformat()


def write(root: Path, name: str, data) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=2)
    path.write_text(text, encoding="utf-8")
    return path


def read(root: Path, name: str) -> dict:
    return json.loads((root / name).read_text(encoding="utf-8"))


def source(
    source_id: str,
    url: str,
    title: str,
    recency: str,
    status: str = "ok",
    strength: str = "Low",
) -> dict:
    return {
        "id": source_id,
        "url": url,
        "title": title,
        "recency": recency,
        "license": "-",
        "status": status,
        "evidence_strength": strength,
    }


def proposal(proposal_id: str, evidence: list[str], confidence: str) -> dict:
    return {
        "id": proposal_id,
        "type": "IMPROVEMENT",
        "proposal": f"Change {proposal_id}",
        "evidence": evidence,
        "confidence": confidence,
    }


def scan(sources: list[dict], proposals: list[dict] | None = None) -> dict:
    return {
        "scan_id": "SCAN-2026-12-14-001",
        "sector": "roguelike deckbuilders",
        "project_kind": "game",
        "scanned": TODAY,
        "sources": sources,
        "proposals": proposals or [],
    }


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class SourceScoreTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def score(self, data: dict) -> dict:
        write(self.root, SCAN, data)
        result = run(self.root, "--scan", SCAN, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_recency_is_measured_from_the_scan_date(self):
        data = scan(
            [source("S1", "https://docs.example.com/pacing", "Pacing guide", "2019")]
        )
        data["scanned"] = "2021-01-01"
        report = self.score(data)
        # 2019 is within 3 years of the 2021 scan, but 7 years from today.
        self.assertEqual(report["sources"][0]["factors"]["recency"], 1)
        self.assertEqual(report["date_source"], "scan")

    def test_fresh_official_source_scores_high(self):
        report = self.score(
            scan(
                [
                    source(
                        "S1",
                        "https://docs.example.com/pacing",
                        "Deckbuilder pacing guide",
                        iso(30),
                    ),
                    source(
                        "S2",
                        "https://github.com/example/pacing",
                        "Pacing notes for deckbuilders",
                        iso(60),
                    ),
                ]
            )
        )
        s1 = next(item for item in report["sources"] if item["id"] == "S1")
        self.assertEqual(
            s1["factors"], {"recency": 2, "source_type": 2, "corroboration": 1}
        )
        self.assertEqual(s1["total"], 5)
        self.assertEqual(s1["strength"], "High")

    def test_fresh_official_source_alone_tops_out_at_medium(self):
        report = self.score(
            scan(
                [
                    source(
                        "S1",
                        "https://docs.example.com/pacing",
                        "Deckbuilder pacing guide",
                        iso(30),
                    )
                ]
            )
        )
        s1 = report["sources"][0]
        self.assertEqual(s1["total"], 4)
        self.assertEqual(s1["strength"], "Medium")

    def test_old_forum_post_scores_low(self):
        report = self.score(
            scan(
                [
                    source(
                        "S1",
                        "https://www.reddit.com/r/gamedev/comments/x",
                        "Best roguelike ever",
                        iso(4 * 365),
                    )
                ]
            )
        )
        s1 = report["sources"][0]
        self.assertEqual(
            s1["factors"], {"recency": 0, "source_type": 0, "corroboration": 0}
        )
        self.assertEqual(s1["strength"], "Low")

    def test_corroboration_raises_score(self):
        base = source(
            "S1", "https://example.com/pacing", "Deckbuilder pacing notes", iso(400)
        )
        alone = self.score(scan([base]))["sources"][0]
        self.assertEqual(alone["factors"]["recency"], 1)
        self.assertEqual(alone["factors"]["corroboration"], 0)
        self.assertEqual(alone["total"], 2)
        self.assertEqual(alone["strength"], "Low")

        paired = self.score(
            scan(
                [
                    base,
                    source(
                        "S2",
                        "https://example.com/more",
                        "Pacing in deckbuilders",
                        iso(400),
                    ),
                ]
            )
        )["sources"][0]
        self.assertEqual(paired["factors"]["corroboration"], 1)
        self.assertEqual(paired["total"], 3)
        self.assertEqual(paired["strength"], "Medium")

    def test_proposal_strength_is_minimum_of_evidence(self):
        report = self.score(
            scan(
                [
                    source(
                        "S1",
                        "https://docs.example.com/pacing",
                        "Deckbuilder pacing guide",
                        iso(10),
                    ),
                    source(
                        "S2",
                        "https://www.reddit.com/r/gamedev/comments/x",
                        "Random thread",
                        iso(4 * 365),
                    ),
                    source(
                        "S3",
                        "https://github.com/example/pacing",
                        "Pacing notes for deckbuilders",
                        iso(20),
                    ),
                ],
                [
                    proposal("P1", ["S1", "S2"], "High"),
                    proposal("P2", ["S1", "S3"], "Medium"),
                    proposal("P3", [], "High"),
                    proposal("P4", ["S1", "S9"], "High"),
                ],
            )
        )
        proposals = {item["id"]: item for item in report["proposals"]}
        self.assertEqual(proposals["P1"]["strength"], "Low")
        self.assertEqual(proposals["P1"]["weakest"], "S2")
        self.assertEqual(proposals["P2"]["strength"], "High")
        self.assertEqual(proposals["P3"]["strength"], "Low")
        self.assertEqual(proposals["P4"]["unknown_evidence"], ["S9"])
        self.assertEqual(proposals["P4"]["strength"], "Low")

    def test_no_write_without_write_flag(self):
        data = scan(
            [
                source(
                    "S1",
                    "https://docs.example.com/pacing",
                    "Deckbuilder pacing guide",
                    iso(10),
                    strength="Low",
                ),
                source(
                    "S2",
                    "https://www.reddit.com/r/gamedev/comments/x",
                    "Random thread",
                    iso(4 * 365),
                    strength="High",
                ),
                source(
                    "S3",
                    "https://github.com/example/pacing",
                    "Pacing notes for deckbuilders",
                    iso(20),
                    strength="Low",
                ),
            ],
            [
                proposal("P1", ["S1", "S2"], "High"),
                proposal("P2", ["S1"], "Low"),
            ],
        )
        path = write(self.root, SCAN, data)
        before = path.read_bytes()

        printed = run(self.root, "--scan", SCAN, "--json")
        self.assertEqual(printed.returncode, 0, printed.stderr)
        self.assertIsNone(json.loads(printed.stdout)["written"])
        self.assertEqual(path.read_bytes(), before)

        written = run(self.root, "--scan", SCAN, "--write", "--json")
        self.assertEqual(written.returncode, 0, written.stderr)
        report = json.loads(written.stdout)
        self.assertEqual(report["written"]["sources_updated"], 3)
        self.assertEqual(report["written"]["proposals_capped"], 1)

        after = read(self.root, SCAN)
        strengths = {item["id"]: item["evidence_strength"] for item in after["sources"]}
        self.assertEqual(strengths["S1"], "High")
        self.assertEqual(strengths["S2"], "Low")
        self.assertEqual(strengths["S3"], "High")
        confidences = {item["id"]: item["confidence"] for item in after["proposals"]}
        self.assertEqual(confidences["P1"], "Low")
        self.assertEqual(confidences["P2"], "Low")

    def test_markdown_table_is_read_only(self):
        markdown = f"""# External scan - roguelike deckbuilders

## Sources
| Source | URL | What it shows | Recency | Licence | Evidence strength |
| --- | --- | --- | --- | --- | --- |
| S1 | https://docs.example.com/pacing | Deckbuilder pacing guide | {iso(30)} | - | Medium |
| S2 | https://github.com/example/pacing | Pacing notes for deckbuilders | {iso(60)} | - | Medium |

## Reapplication proposals
| Type | Proposal | Evidence | Confidence | Owner skill/agent | Status | Applied to |
| --- | --- | --- | --- | --- | --- | --- |
| IMPROVEMENT | Tune pacing | S1, S2 | High | game-designer | proposed | - |
"""
        write(self.root, MD_SCAN, markdown)
        result = run(self.root, "--scan", MD_SCAN, "--md", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual([item["id"] for item in report["sources"]], ["S1", "S2"])
        self.assertEqual(report["sources"][0]["strength"], "High")
        self.assertEqual(report["proposals"][0]["evidence"], ["S1", "S2"])
        self.assertEqual(report["proposals"][0]["strength"], "High")

        refused = run(self.root, "--scan", MD_SCAN, "--md", "--write")
        self.assertEqual(refused.returncode, 2)

    def test_missing_sources_list_is_an_error(self):
        write(self.root, SCAN, {"scan_id": "SCAN-2026-12-14-001"})
        result = run(self.root, "--scan", SCAN)
        self.assertEqual(result.returncode, 1)
        self.assertIn("sources", result.stderr)


if __name__ == "__main__":
    unittest.main()
