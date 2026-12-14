"""Story readiness ledger: diff classification, aging and open items.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_readiness_ledger.py -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-readiness-ledger.py"


def write_ledger(root: Path, name: str, date: str, items: list[dict], **extra) -> Path:
    directory = root / "production/story-readiness"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.json"
    path.write_text(
        json.dumps(
            {
                "story": f"production/epics/core/{name}.md",
                "date": date,
                "verdict": "NEEDS WORK",
                "items": items,
                **extra,
            }
        ),
        encoding="utf-8",
    )
    return path


def item_key(item: dict) -> str:
    return "|".join(
        " ".join(str(item[field]).split()).lower() for field in ("group", "check")
    )


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class StoryReadinessLedgerTests(unittest.TestCase):
    def test_diff_classifies_items_and_ages_runs_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write_ledger(
                root, "story-001-hitbox-2026-11-01", "2026-11-01",
                [
                    {"group": "Open Questions", "check": "No open markers",
                     "status": "fail", "first_seen": "2026-10-01", "runs_open": 2},
                    {"group": "Scope Clarity", "check": "Dependencies listed",
                     "status": "pass"},
                    {"group": "Asset References", "check": "Assets exist",
                     "status": "fail"},
                    {"group": "Architecture Completeness", "check": "Engine notes",
                     "status": "fail"},
                    {"group": "Definition of Done", "check": "Type declared",
                     "status": "pass"},
                ],
            )
            new = write_ledger(
                root, "story-001-hitbox", "2026-12-14",
                [
                    {"group": "Open  Questions", "check": "No   open markers",
                     "status": "fail"},
                    {"group": "Scope Clarity", "check": "Dependencies listed",
                     "status": "fail"},
                    {"group": "Asset References", "check": "Assets exist",
                     "status": "pass"},
                    {"group": "Design Completeness", "check": "Testable",
                     "status": "fail"},
                ],
            )
            result = run("diff", str(new), "--previous", str(previous), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("NEW 1", result.stdout)
            self.assertIn("RECURRING 1", result.stdout)
            self.assertIn("REOPENED 1", result.stdout)
            self.assertIn("RESOLVED 2", result.stdout)

            enriched = json.loads(new.read_text(encoding="utf-8"))
            by_key = {item_key(item): item for item in enriched["items"]}

            recurring = by_key["open questions|no open markers"]
            self.assertEqual(recurring["transition"], "recurring")
            self.assertEqual(recurring["runs_open"], 3)
            self.assertEqual(recurring["first_seen"], "2026-10-01")

            reopened = by_key["scope clarity|dependencies listed"]
            self.assertEqual(reopened["transition"], "reopened")
            self.assertEqual(reopened["runs_open"], 1)

            resolved = by_key["asset references|assets exist"]
            self.assertEqual(resolved["transition"], "resolved")
            self.assertEqual(resolved["runs_open"], 0)
            self.assertEqual(resolved["resolved_in"], "2026-12-14")

            absent = by_key["architecture completeness|engine notes"]
            self.assertEqual(absent["transition"], "resolved")
            self.assertTrue(absent["absent"])
            self.assertEqual(absent["status"], "n/a")
            self.assertEqual(absent["runs_open"], 0)

            new_item = by_key["design completeness|testable"]
            self.assertEqual(new_item["transition"], "new")
            self.assertEqual(new_item["runs_open"], 1)

            self.assertEqual(enriched["ledger"]["counts"]["recurring"], 1)
            self.assertEqual(enriched["ledger"]["counts"]["resolved"], 2)
            self.assertEqual(enriched["ledger"]["previous"], str(previous))

    def test_status_lists_open_items_of_latest_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            older = write_ledger(
                root, "story-001-hitbox", "2026-11-01",
                [
                    {"group": "Design Completeness", "check": "Self-contained",
                     "status": "pass"},
                    {"group": "Scope Clarity", "check": "Estimate", "status": "fail",
                     "fix": "Add an estimate", "runs_open": 1},
                ],
            )
            os.utime(older, (1000, 1000))
            newer = write_ledger(
                root, "story-002-dash", "2026-12-14",
                [
                    {"group": "Design Completeness", "check": "Testable",
                     "status": "fail", "fix": "Name the input", "runs_open": 2},
                    {"group": "Asset References", "check": "Assets exist",
                     "status": "pass"},
                    {"group": "Architecture Completeness",
                     "check": "Manifest Version current", "status": "advisory",
                     "runs_open": 1},
                ],
                verdict="NEEDS WORK",
            )
            os.utime(newer, (2000, 2000))

            result = run("status", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("story-002-dash.json", result.stdout)
            self.assertIn("[fail] Design Completeness · Testable", result.stdout)
            self.assertIn(
                "[advisory] Architecture Completeness · Manifest Version current",
                result.stdout,
            )
            self.assertNotIn("Assets exist", result.stdout)
            self.assertIn("Fix: Name the input", result.stdout)

            data = json.loads(run("status", "--root", str(root), "--json").stdout)
            self.assertEqual(len(data["open"]), 2)
            self.assertEqual(data["open"][0]["runs_open"], 2)

            oldest = run(
                "status", "--root", str(root),
                "--story", "production/epics/core/story-001-hitbox.md",
            )
            self.assertEqual(oldest.returncode, 0, oldest.stderr)
            self.assertIn("story-001-hitbox.json", oldest.stdout)
            self.assertIn("[fail] Scope Clarity · Estimate", oldest.stdout)
            self.assertNotIn("Testable", oldest.stdout)

    def test_diff_without_previous_starts_every_item_new(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            new = write_ledger(
                root, "story-003-menu", "2026-12-14",
                [
                    {"group": "Design Completeness", "check": "Testable",
                     "status": "fail"},
                    {"group": "Scope Clarity", "check": "Estimate", "status": "pass"},
                ],
            )
            result = run("diff", str(new), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledger"]["counts"]["new"], 2)
            self.assertIsNone(data["ledger"]["previous"])


if __name__ == "__main__":
    unittest.main()
