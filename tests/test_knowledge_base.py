"""Shared learning base: entries, revisions, consumers and the skill brief.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_knowledge_base.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/knowledge-base.py"
BASE = "design/knowledge-base.json"


def write(root: Path, name: str, data: dict) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def read(root: Path) -> dict:
    return json.loads((root / BASE).read_text(encoding="utf-8"))


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def seed(self) -> None:
        result = run(
            self.root, "add", "--topic", "deckbuilder pacing",
            "--insight", "Runs of 8-12 minutes keep the loop legible",
            "--source", "S1", "--confidence", "High",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ingest_creates_entries_and_dedupes(self):
        write(
            self.root, "design/external-scan.json",
            {
                "sector": "roguelike deckbuilders",
                "proposals": [
                    {"proposal": "Cap the combo window", "evidence": ["S1"], "confidence": "High"},
                    {"proposal": "Cap the combo window", "evidence": ["S1"], "confidence": "High"},
                    {"proposal": "Teach the shop in the tutorial", "evidence": ["S2"], "confidence": "Medium"},
                ],
            },
        )
        result = run(self.root, "ingest", "--scan", "design/external-scan.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = read(self.root)["entries"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["id"], "KB-001")
        self.assertEqual(entries[0]["sources"], ["S1"])
        self.assertEqual(entries[1]["confidence"], "Medium")

    def test_brief_filters_by_topic_and_marks_revised(self):
        self.seed()
        run(self.root, "add", "--topic", "combat math", "--insight", "Clamp damage at zero")
        run(self.root, "revise", "--id", "KB-001", "--insight", "Runs of 6-10 minutes", "--reason", "newer source")
        brief = run(self.root, "brief", "--for", "design-system", "--topic", "pacing")
        self.assertIn("KB-001", brief.stdout)
        self.assertIn("revised v2", brief.stdout)
        self.assertNotIn("KB-002", brief.stdout)
        self.assertIn("Cite the KB id", brief.stdout)

    def test_revision_makes_consumers_stale(self):
        self.seed()
        run(self.root, "use", "--id", "KB-001", "--skill", "design-system", "--artifact", "design/gdd/combat.md")
        fresh = run(self.root, "consumers", "--stale")
        self.assertIn("(no consumers recorded)", fresh.stdout)
        run(self.root, "revise", "--id", "KB-001", "--insight", "Runs of 6-10 minutes", "--reason", "newer source")
        stale = run(self.root, "consumers", "--stale")
        self.assertIn("design-system", stale.stdout)
        self.assertIn("STALE", stale.stdout)

    def test_deprecate_keeps_the_entry_and_history(self):
        self.seed()
        result = run(self.root, "deprecate", "--id", "KB-001", "--reason", "disproved by playtest")
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = read(self.root)["entries"][0]
        self.assertEqual(entry["status"], "deprecated")
        self.assertEqual(entry["version"], 2)
        self.assertEqual(entry["history"][0]["version"], 1)
        brief = run(self.root, "brief", "--for", "brainstorm")
        self.assertNotIn("KB-001", brief.stdout)

    def test_unknown_id_fails(self):
        result = run(self.root, "revise", "--id", "KB-999", "--insight", "x")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no entry KB-999", result.stderr)

    def test_diff_reports_added_and_revised(self):
        self.seed()
        run(self.root, "diff")
        run(self.root, "revise", "--id", "KB-001", "--insight", "Runs of 6-10 minutes", "--reason", "x")
        run(self.root, "add", "--topic", "ui", "--insight", "One action per screen")
        result = run(self.root, "diff")
        self.assertIn("ADDED: KB-002", result.stdout)
        self.assertIn("REVISED: KB-001", result.stdout)


if __name__ == "__main__":
    unittest.main()
