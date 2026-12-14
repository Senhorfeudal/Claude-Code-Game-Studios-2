"""Dev-story implementation ledger for /dev-story.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_dev_story_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/dev-story-ledger.py"


def ledger(**overrides) -> dict:
    data = {
        "story": "production/epics/core/story-001.md",
        "date": "2026-12-14",
        "tier": "standard",
        "programmer_agent": "gameplay-programmer",
        "engine_specialist": "godot-specialist",
        "status": "Implemented",
        "files": [],
        "test_evidence": "tests/unit/core/story-001_test.gd",
        "run_result": {"kind": "OBSERVED", "text": "the menu rendered"},
        "same_seed": "",
        "own_calls": [],
        "blockers": [],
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


class DevStoryLedgerTests(unittest.TestCase):
    def test_status_reopened_recurring_resolved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = write(root, "production/dev-story/run-1.json", ledger(status="Implemented"))
            second = write(
                root,
                "production/dev-story/run-2.json",
                ledger(status="INCOMPLETE", blockers=["the test file is missing"]),
            )
            result = run("diff", str(second), "--previous", str(first), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(second.read_text(encoding="utf-8"))
            self.assertEqual(enriched["transition"], "reopened")
            self.assertEqual(enriched["runs_open"], 1)
            self.assertEqual(enriched["first_seen"], "2026-12-14")

            third = write(
                root,
                "production/dev-story/run-3.json",
                ledger(status="BLOCKED", blockers=["ADR-0003 is still Proposed"]),
            )
            result = run("diff", str(third), "--previous", str(second), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(third.read_text(encoding="utf-8"))
            self.assertEqual(enriched["transition"], "recurring")
            self.assertEqual(enriched["runs_open"], 2)

            fourth = write(root, "production/dev-story/run-4.json", ledger(status="Implemented"))
            result = run("diff", str(fourth), "--previous", str(third), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(fourth.read_text(encoding="utf-8"))
            self.assertEqual(enriched["transition"], "resolved")
            self.assertEqual(enriched["runs_open"], 0)
            self.assertEqual(enriched["resolved_in"], "2026-12-14")

    def test_files_added_and_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write(
                root,
                "production/dev-story/previous.json",
                ledger(files=["src/core/player.gd", "src/core/menu.gd"]),
            )
            new_path = write(
                root,
                "production/dev-story/new.json",
                ledger(files=["src/core/menu.gd", "tests/unit/core/story-001_test.gd"]),
            )
            result = run("diff", str(new_path), "--previous", str(previous), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(new_path.read_text(encoding="utf-8"))
            self.assertEqual(
                enriched["ledger"]["files"]["added"],
                ["tests/unit/core/story-001_test.gd"],
            )
            self.assertEqual(enriched["ledger"]["files"]["removed"], ["src/core/player.gd"])

    def test_pending_own_calls_surfaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write(
                root,
                "production/dev-story/previous.json",
                ledger(
                    own_calls=[
                        {
                            "call": "Coins fall at 70 a second",
                            "decision": "pending",
                            "location": "data/config.json",
                            "runs_open": 1,
                        }
                    ]
                ),
            )
            new_path = write(
                root,
                "production/dev-story/new.json",
                ledger(
                    own_calls=[
                        {
                            "call": "Coins fall at 70 a second",
                            "decision": "pending",
                            "location": "data/config.json",
                        },
                        {"call": "Menu is blue", "decision": "kept", "location": "ui/menu.gd"},
                    ]
                ),
            )
            result = run("diff", str(new_path), "--previous", str(previous), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            enriched = json.loads(new_path.read_text(encoding="utf-8"))
            self.assertEqual(
                enriched["ledger"]["pending_own_calls"], ["Coins fall at 70 a second"]
            )
            self.assertEqual(enriched["ledger"]["counts"]["own_calls"]["pending"], 1)
            self.assertEqual(enriched["ledger"]["counts"]["own_calls"]["new"], 1)
            pending = [
                call for call in enriched["own_calls"] if call["decision"] == "pending"
            ]
            self.assertEqual(pending[0]["runs_open"], 2)
            output = json.loads(result.stdout)
            self.assertTrue(
                any("PENDING" in line and "Coins fall" in line for line in output["summary"])
            )
            self.assertFalse(
                any("PENDING" in line and "Menu is blue" in line for line in output["summary"])
            )

    def test_status_lists_non_implemented_stories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "production/dev-story/story-001.json",
                ledger(story="production/epics/core/story-001.md", status="Implemented"),
            )
            write(
                root,
                "production/dev-story/story-002.json",
                ledger(
                    story="production/epics/core/story-002.md",
                    status="INCOMPLETE",
                    blockers=["the test file is missing"],
                ),
            )
            write(
                root,
                "production/dev-story/story-003.json",
                ledger(
                    story="production/epics/core/story-003.md",
                    status="BLOCKED",
                    blockers=["ADR-0003 is still Proposed"],
                ),
            )
            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            stories = [row["story"] for row in data["not_implemented"]]
            self.assertNotIn("production/epics/core/story-001.md", stories)
            self.assertIn("production/epics/core/story-002.md", stories)
            self.assertIn("production/epics/core/story-003.md", stories)
            blocker_lines = {
                row["story"]: row["blocker_line"] for row in data["not_implemented"]
            }
            self.assertEqual(
                blocker_lines["production/epics/core/story-002.md"],
                "the test file is missing",
            )
            self.assertEqual(
                blocker_lines["production/epics/core/story-003.md"],
                "ADR-0003 is still Proposed",
            )

            text = run("status", "--root", str(root))
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertNotIn("story-001", text.stdout)
            self.assertIn("story-002", text.stdout)
            self.assertIn("the test file is missing", text.stdout)


if __name__ == "__main__":
    unittest.main()
