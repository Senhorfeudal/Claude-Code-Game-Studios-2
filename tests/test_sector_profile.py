"""Sector profile for /spy re-scans: merge by URL, seed, age and the JSON view.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_sector_profile.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/sector-profile.py"
PROFILE = "design/external-scan-profiles/roguelike-deckbuilders.json"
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


class SectorProfileTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def update(self, sources: list[dict], proposals: list[dict] | None = None) -> None:
        write(self.root, "design/external-scan.json", scan(sources, proposals))
        result = run(
            self.root,
            "update",
            "--sector",
            "roguelike deckbuilders",
            "--scan",
            "design/external-scan.json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_update_merges_by_url(self):
        self.update(
            [
                {"id": "S1", "url": "https://example.com/post", "title": "Pacing",
                 "recency": iso(30), "status": "ok", "evidence_strength": "High"},
                {"id": "S2", "url": "https://example.com/repo", "title": "Repo",
                 "recency": "2025-06", "status": "ok", "evidence_strength": "Medium"},
            ]
        )
        self.update(
            [
                {"id": "S1", "url": "https://example.com/post/", "title": "Pacing v2",
                 "recency": iso(5), "status": "ok", "evidence_strength": "High"},
                {"id": "S2", "url": "https://example.com/new", "title": "New",
                 "recency": "2026-01", "status": "dead", "evidence_strength": "Low"},
            ]
        )
        profile = read(self.root, PROFILE)
        self.assertEqual(profile["sector"], "roguelike deckbuilders")
        self.assertEqual(profile["scans"], 2)
        self.assertEqual(profile["updated"], TODAY)
        self.assertEqual(len(profile["sources"]), 3)
        urls = [source["url"] for source in profile["sources"]]
        self.assertEqual(urls.count("https://example.com/post"), 1)
        merged = next(s for s in profile["sources"] if s["url"] == "https://example.com/post")
        self.assertEqual(merged["id"], "S1")
        self.assertEqual(merged["title"], "Pacing v2")
        self.assertEqual(merged["date"], iso(5))
        kept = next(s for s in profile["sources"] if s["url"] == "https://example.com/repo")
        self.assertEqual(kept["id"], "S2")
        added = next(s for s in profile["sources"] if s["url"] == "https://example.com/new")
        self.assertEqual(added["status"], "dead")

    def test_update_counts_recurring_findings(self):
        proposal = {"type": "IMPROVEMENT", "proposal": "Add a shop between runs"}
        self.update([], [proposal])
        self.update([], [dict(proposal)])
        findings = read(self.root, PROFILE)["recurring_findings"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["count"], 2)

    def test_seed_separates_active_and_stale(self):
        write(
            self.root,
            PROFILE,
            {
                "sector": "roguelike deckbuilders",
                "updated": TODAY,
                "sources": [
                    {"id": "S1", "url": "https://example.com/active", "title": "Active",
                     "date": iso(10), "evidence_strength": "High", "status": "active"},
                    {"id": "S2", "url": "https://example.com/stale", "title": "Stale",
                     "date": iso(400), "evidence_strength": "Low", "status": "stale"},
                    {"id": "S3", "url": "https://example.com/dead", "title": "Dead",
                     "date": iso(400), "evidence_strength": "Low", "status": "dead"},
                ],
                "recurring_findings": [],
                "scans": 1,
            },
        )
        result = run(self.root, "seed", "--sector", "roguelike deckbuilders")
        self.assertEqual(result.returncode, 0, result.stderr)
        active_part, rest = result.stdout.split("Stale sources", 1)
        stale_part, dead_part = rest.split("Dead sources", 1)
        self.assertIn("https://example.com/active", active_part)
        self.assertNotIn("https://example.com/stale", active_part)
        self.assertIn("https://example.com/stale", stale_part)
        self.assertNotIn("https://example.com/active", stale_part)
        self.assertIn("https://example.com/dead", dead_part)

    def test_age_marks_old_sources(self):
        write(
            self.root,
            PROFILE,
            {
                "sector": "roguelike deckbuilders",
                "updated": "",
                "sources": [
                    {"id": "S1", "url": "https://example.com/old", "title": "",
                     "date": iso(200), "evidence_strength": "Low", "status": "active"},
                    {"id": "S2", "url": "https://example.com/recent", "title": "",
                     "date": iso(10), "evidence_strength": "High", "status": "active"},
                    {"id": "S3", "url": "https://example.com/dead", "title": "",
                     "date": iso(400), "evidence_strength": "Low", "status": "dead"},
                ],
                "recurring_findings": [],
                "scans": 0,
            },
        )
        result = run(self.root, "age", "--days", "180")
        self.assertEqual(result.returncode, 0, result.stderr)
        profile = read(self.root, PROFILE)
        sources = {source["id"]: source for source in profile["sources"]}
        self.assertEqual(sources["S1"]["status"], "stale")
        self.assertEqual(sources["S2"]["status"], "active")
        self.assertEqual(sources["S3"]["status"], "dead")
        self.assertEqual(profile["updated"], TODAY)

    def test_show_json(self):
        profile = {
            "sector": "roguelike deckbuilders",
            "updated": TODAY,
            "sources": [
                {"id": "S1", "url": "https://example.com/post", "title": "Pacing",
                 "date": iso(5), "evidence_strength": "High", "status": "active",
                 "reviews": {}, "reliability": "Unknown"},
            ],
            "recurring_findings": [
                {"type": "IMPROVEMENT", "text": "Add a shop", "count": 2,
                 "first_seen": TODAY, "last_seen": TODAY},
            ],
            "learned_queries": [],
            "lessons": [],
            "scans": 3,
        }
        write(self.root, PROFILE, profile)
        result = run(self.root, "show", "--sector", "roguelike deckbuilders", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), profile)
        text = run(self.root, "show", "--sector", "roguelike deckbuilders").stdout
        self.assertIn("roguelike deckbuilders", text)
        self.assertIn("https://example.com/post", text)


    def learn_scan(self, reviews: list[dict]) -> dict:
        source = {
            "id": "S1", "url": "https://docs.example.com/a", "title": "A",
            "recency": iso(30), "status": "ok", "evidence_strength": "High",
        }
        write(self.root, "design/external-scan.json", scan([source]))
        self.assertEqual(
            run(self.root, "update", "--sector", "roguelike deckbuilders",
                "--scan", "design/external-scan.json").returncode, 0
        )
        data = scan(
            [source],
            [{"id": "SCAN-2026-12-14-001-P1", "type": "IMPROVEMENT",
              "proposal": "Use a cap", "evidence": ["S1"], "confidence": "High"}],
        )
        data["queries"] = ["deckbuilder pacing"]
        data["reviews"] = reviews
        write(self.root, "design/external-scan.json", data)
        result = run(self.root, "learn", "--sector", "roguelike deckbuilders",
                     "--scan", "design/external-scan.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return read(self.root, PROFILE)

    def test_learn_updates_reliability_queries_and_lessons(self):
        profile = self.learn_scan([
            {"artifact": "design/game-brief.md", "verdict": "APPROVED", "outcome": "approved",
             "proposal": "SCAN-2026-12-14-001-P1", "reason": "matches S1", "date": TODAY},
            {"artifact": "design/gdd/combat.md", "verdict": "NOT APPROVED", "outcome": "corrected",
             "proposal": "SCAN-2026-12-14-001-P1", "reason": "cap was 30", "date": TODAY},
        ])
        entry = next(item for item in profile["sources"] if item["url"] == "https://docs.example.com/a")
        self.assertEqual(entry["reviews"], {"approved": 1, "corrected": 1})
        self.assertEqual(entry["reliability"], "Medium")
        self.assertEqual(len(profile["lessons"]), 2)
        self.assertEqual(profile["learned_queries"][0]["useful"], 1)
        seed = run(self.root, "seed", "--sector", "roguelike deckbuilders")
        self.assertIn("Reliability learned from reviews", seed.stdout)
        self.assertIn("Queries that worked before", seed.stdout)
        self.assertIn("Lessons from earlier reviews", seed.stdout)

    def test_cancelled_review_lowers_reliability(self):
        profile = self.learn_scan([
            {"artifact": "design/gdd/combat.md", "verdict": "NOT APPROVED", "outcome": "cancelled",
             "proposal": "SCAN-2026-12-14-001-P1", "reason": "the source was wrong", "date": TODAY},
        ])
        entry = next(item for item in profile["sources"] if item["url"] == "https://docs.example.com/a")
        self.assertEqual(entry["reliability"], "Low")

if __name__ == "__main__":
    unittest.main()
