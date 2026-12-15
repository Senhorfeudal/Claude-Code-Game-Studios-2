"""Decision log for the AI TEAM runner: add, merge, supersede, list.

Run from the repository root:
    python3 -m unittest tests.test_ai_team_decisions -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".opencode/scripts/ai-team.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def log(root: Path) -> dict:
    path = root / "production/ai-team/decisions.json"
    return json.loads(path.read_text(encoding="utf-8"))


class AiTeamDecisionTests(unittest.TestCase):
    def test_add_and_list(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            root = Path(tmp)
            first = run(
                root, "decision", "--add", "Which engine?", "--choice", "Godot 4",
                "--feeds", "team-combat",
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("DECISION D-001 added", first.stdout)
            second = run(root, "decision", "--add", "Which platform?", "--choice", "Browser")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("DECISION D-002 added", second.stdout)

            data = log(root)
            self.assertEqual([e["id"] for e in data["decisions"]], ["D-001", "D-002"])
            entry = data["decisions"][0]
            self.assertEqual(entry["question"], "Which engine?")
            self.assertEqual(entry["choice"], "Godot 4")
            self.assertEqual(entry["feeds"], "team-combat")
            self.assertEqual(entry["status"], "open")
            self.assertTrue(entry["date"])

            listed = run(root, "decisions")
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn("D-001 [open]", listed.stdout)
            self.assertIn("Which engine? => Godot 4 -> team-combat", listed.stdout)
            self.assertIn("D-002 [open]", listed.stdout)

    def test_empty_log_reports_none(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            result = run(Path(tmp), "decisions", "--open")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("NO_DECISIONS open", result.stdout)

    def test_repeated_question_and_choice_merges(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            root = Path(tmp)
            run(root, "decision", "--add", "Which engine?", "--choice", "Godot 4")
            merged = run(
                root, "decision", "--add", "Which engine?", "--choice", "Godot 4",
                "--feeds", "team-narrative",
            )
            self.assertEqual(merged.returncode, 0, merged.stderr)
            self.assertIn("DECISION D-001 merged", merged.stdout)
            data = log(root)
            self.assertEqual(len(data["decisions"]), 1)
            self.assertEqual(data["decisions"][0]["id"], "D-001")
            self.assertEqual(data["decisions"][0]["feeds"], "team-narrative")

    def test_new_choice_supersedes_the_old_one(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            root = Path(tmp)
            run(root, "decision", "--add", "Which engine?", "--choice", "Godot 4")
            result = run(root, "decision", "--add", "Which engine?", "--choice", "Unity")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("DECISION D-002 added", result.stdout)
            self.assertIn("SUPERSEDED D-001 by D-002", result.stdout)

            entries = {e["id"]: e for e in log(root)["decisions"]}
            self.assertEqual(entries["D-001"]["status"], "superseded")
            self.assertEqual(entries["D-001"]["supersededBy"], "D-002")
            self.assertEqual(entries["D-002"]["status"], "open")

            current = run(root, "decisions", "--open")
            self.assertIn("D-002", current.stdout)
            self.assertNotIn("D-001", current.stdout)

    def test_explicit_supersede(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            root = Path(tmp)
            run(root, "decision", "--add", "Which engine?", "--choice", "Godot 4")
            result = run(
                root, "decision", "--add", "Which platform?", "--choice", "Browser",
                "--supersede", "D-001",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("SUPERSEDED D-001 by D-002", result.stdout)
            entries = {e["id"]: e for e in log(root)["decisions"]}
            self.assertEqual(entries["D-001"]["status"], "superseded")
            self.assertEqual(entries["D-001"]["supersededBy"], "D-002")

    def test_unknown_supersede_target_fails(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            root = Path(tmp)
            result = run(
                root, "decision", "--add", "Which engine?", "--choice", "Godot 4",
                "--supersede", "D-999",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("unknown decision D-999", result.stdout + result.stderr)
            self.assertFalse((root / "production/ai-team/decisions.json").exists())

    def test_json_output_and_open_filter(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-decisions-") as tmp:
            root = Path(tmp)
            run(root, "decision", "--add", "Which engine?", "--choice", "Godot 4")
            run(root, "decision", "--add", "Which engine?", "--choice", "Unity")
            run(root, "decision", "--add", "Which platform?", "--choice", "Browser")

            full = run(root, "decisions", "--json")
            self.assertEqual(full.returncode, 0, full.stderr)
            data = json.loads(full.stdout)
            self.assertEqual([e["id"] for e in data["decisions"]], ["D-001", "D-002", "D-003"])

            opened = run(root, "decisions", "--json", "--open")
            self.assertEqual(opened.returncode, 0, opened.stderr)
            current = json.loads(opened.stdout)
            self.assertEqual([e["id"] for e in current["decisions"]], ["D-002", "D-003"])


if __name__ == "__main__":
    unittest.main()
