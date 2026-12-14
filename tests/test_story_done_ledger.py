"""Story completion ledger for /story-done.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_done_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-done-ledger.py"


def ledger(**overrides) -> dict:
    data = {
        "story": "production/epics/core/story-001.md",
        "date": "2026-12-14",
        "verdict": "COMPLETE WITH NOTES",
        "review_mode": "lean",
        "workflow_tier": "standard",
        "reviewed_by": "lead-programmer",
        "criteria": [],
        "deviations": [],
        "own_calls": [],
        "receipt_file": "",
    }
    data.update(overrides)
    return data


def write(root: Path, name: str, data: dict) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class StoryDoneLedgerTests(unittest.TestCase):
    def test_criteria_resolved_reopened_recurring(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write(
                root,
                "production/story-done/previous.json",
                ledger(
                    criteria=[
                        {"id": "AC-1", "text": "Jump works", "status": "fail"},
                        {"id": "AC-2", "text": "Menu opens", "status": "pass"},
                        {"id": "AC-3", "text": "Sound plays", "status": "untested"},
                    ]
                ),
            )
            new_path = write(
                root,
                "production/story-done/new.json",
                ledger(
                    criteria=[
                        {"id": "AC-1", "text": "Jump works", "status": "pass"},
                        {"id": "AC-2", "text": "Menu opens", "status": "fail"},
                        {"id": "AC-3", "text": "Sound plays", "status": "untested"},
                    ]
                ),
            )
            result = run("diff", str(new_path), "--previous", str(previous), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(new_path.read_text(encoding="utf-8"))
            transitions = {item["id"]: item["transition"] for item in enriched["criteria"]}
            self.assertEqual(
                transitions, {"AC-1": "resolved", "AC-2": "reopened", "AC-3": "recurring"}
            )
            counts = enriched["ledger"]["counts"]["criteria"]
            self.assertEqual(counts["resolved"], 1)
            self.assertEqual(counts["reopened"], 1)
            self.assertEqual(counts["recurring"], 1)
            runs_open = {item["id"]: item["runs_open"] for item in enriched["criteria"]}
            self.assertEqual(runs_open["AC-1"], 0)
            self.assertEqual(runs_open["AC-2"], 1)
            self.assertEqual(runs_open["AC-3"], 2)

    def test_absent_open_criterion_is_resolved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write(
                root,
                "production/story-done/previous.json",
                ledger(criteria=[{"id": "AC-9", "text": "Old criterion", "status": "fail"}]),
            )
            new_path = write(root, "production/story-done/new.json", ledger())
            result = run("diff", str(new_path), "--previous", str(previous), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(new_path.read_text(encoding="utf-8"))
            carried = [item for item in enriched["criteria"] if item["id"] == "AC-9"]
            self.assertEqual(len(carried), 1)
            self.assertEqual(carried[0]["transition"], "resolved")
            self.assertEqual(carried[0]["resolved_in"], "2026-12-14")
            self.assertEqual(enriched["ledger"]["counts"]["criteria"]["resolved"], 1)

    def test_pending_own_calls_surfaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            new_path = write(
                root,
                "production/story-done/new.json",
                ledger(
                    own_calls=[
                        {
                            "call": "Coins fall at 70 a second",
                            "decision": "pending",
                            "location": "data/config.json",
                        },
                        {"call": "Menu is blue", "decision": "kept", "location": "ui/menu.ts"},
                    ]
                ),
            )
            result = run("diff", str(new_path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledger"]["pending_own_calls"], ["Coins fall at 70 a second"])
            self.assertEqual(data["ledger"]["counts"]["own_calls"]["pending"], 1)
            self.assertTrue(
                any("PENDING" in line and "Coins fall" in line for line in data["summary"])
            )
            self.assertFalse(
                any("PENDING" in line and "Menu is blue" in line for line in data["summary"])
            )

    def test_status_lists_open_items(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "production/story-done/story-001.json",
                ledger(
                    criteria=[
                        {"id": "AC-1", "text": "Jump works", "status": "pass"},
                        {"id": "AC-2", "text": "Menu opens", "status": "fail"},
                        {"id": "AC-3", "text": "Sound plays", "status": "untested"},
                    ],
                    deviations=[
                        {
                            "severity": "advisory",
                            "description": "HUD overlaps the clock",
                            "reference": "GDD §3",
                        }
                    ],
                    own_calls=[
                        {
                            "call": "Coins fall at 70 a second",
                            "decision": "pending",
                            "location": "data/config.json",
                        },
                        {"call": "Menu is blue", "decision": "kept", "location": "ui/menu.ts"},
                    ],
                ),
            )
            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual([item["id"] for item in data["open"]["criteria"]], ["AC-2", "AC-3"])
            self.assertEqual(len(data["open"]["deviations"]), 1)
            self.assertEqual(
                [item["call"] for item in data["open"]["own_calls"]],
                ["Coins fall at 70 a second"],
            )

    def test_status_story_selects_its_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "production/story-done/story-001.json",
                ledger(criteria=[{"id": "AC-1", "text": "First", "status": "fail"}]),
            )
            write(
                root,
                "production/story-done/story-002.json",
                ledger(
                    story="production/epics/core/story-002.md",
                    criteria=[{"id": "AC-2", "text": "Second", "status": "untested"}],
                ),
            )
            result = run(
                "status",
                "--root",
                str(root),
                "--story",
                "production/epics/core/story-002.md",
                "--json",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["story"], "production/epics/core/story-002.md")
            self.assertEqual([item["id"] for item in data["open"]["criteria"]], ["AC-2"])


if __name__ == "__main__":
    unittest.main()
