"""Recurring story deviations for /story-done's tech-debt step.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_deviations.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-deviations.py"


def write_ledger(root: Path, name: str, story: str, review_date: str, deviations: list) -> None:
    path = root / "production/story-done" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "story": story,
                "date": review_date,
                "verdict": "COMPLETE WITH NOTES",
                "deviations": deviations,
            }
        ),
        encoding="utf-8",
    )


def fixture(root: Path) -> None:
    write_ledger(
        root,
        "story-001.json",
        "production/epics/core/story-001.md",
        "2026-12-14",
        [
            {"severity": "advisory", "description": "HUD overlaps the clock", "reference": "GDD §3"},
            {"severity": "blocking", "description": "Hardcoded gravity", "reference": "ADR-0003"},
        ],
    )
    write_ledger(
        root,
        "story-002.json",
        "production/epics/core/story-002.md",
        "2026-12-15",
        [
            {"severity": "blocking", "description": "hud  overlaps the CLOCK", "reference": "GDD §3"},
            {"severity": "out-of-scope", "description": "Menu font is small", "reference": ""},
        ],
    )


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class StoryDeviationsTests(unittest.TestCase):
    def test_dedupe_across_two_stories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(len(data["patterns"]), 3)
            hud = next(row for row in data["patterns"] if row["pattern"] == "HUD overlaps the clock")
            self.assertEqual(hud["occurrences"], 2)
            self.assertEqual(len(hud["stories"]), 2)
            self.assertEqual(hud["dates"], ["2026-12-14", "2026-12-15"])

    def test_worst_severity_kept(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            data = json.loads(run(root, "--json").stdout)
            hud = next(row for row in data["patterns"] if row["pattern"] == "HUD overlaps the clock")
            self.assertEqual(hud["worst_severity"], "blocking")
            self.assertEqual(hud["score"], 6)

    def test_priority_ordering(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            data = json.loads(run(root, "--json").stdout)
            self.assertEqual([row["score"] for row in data["patterns"]], [6, 3, 1])
            self.assertEqual(data["patterns"][0]["pattern"], "HUD overlaps the clock")
            self.assertEqual(data["patterns"][-1]["pattern"], "Menu font is small")

    def test_trend_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write_ledger(
                root,
                "story-003.json",
                "production/epics/core/sprint-02/story-003.md",
                "2026-12-16",
                [{"severity": "advisory", "description": "Slow shader compile", "reference": ""}],
            )
            result = run(root, "--trend", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = {row["bucket"]: row for row in json.loads(result.stdout)["trend"]}
            self.assertEqual(rows["2026-12-14"]["blocking"], 1)
            self.assertEqual(rows["2026-12-14"]["advisory"], 1)
            self.assertEqual(rows["2026-12-15"]["blocking"], 1)
            self.assertEqual(rows["2026-12-15"]["out-of-scope"], 1)
            self.assertEqual(rows["sprint-02"]["by"], "sprint")
            self.assertEqual(rows["sprint-02"]["advisory"], 1)
            text = run(root, "--trend").stdout
            self.assertIn("2026-12-14 (date): blocking 1", text)
            self.assertIn("sprint-02 (sprint)", text)

    def test_no_write_without_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            register = root / "docs/tech-debt-register.md"
            result = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(register.exists())
            self.assertIn("HUD overlaps the clock", result.stdout)

            result = run(root, "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(register.exists())
            text = register.read_text(encoding="utf-8")
            self.assertIn("| TD-001 |", text)
            self.assertIn("HUD overlaps the clock", text)
            self.assertIn("Total items: 3", text)
            self.assertIn("| ID | Category | Description |", text)

            self.assertEqual(run(root, "--write").returncode, 0)
            self.assertEqual(register.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
