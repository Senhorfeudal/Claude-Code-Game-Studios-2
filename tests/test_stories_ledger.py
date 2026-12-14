"""Stories ledger for /create-stories: history, blocked list and epic drift.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_stories_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/stories-ledger.py"


def write_ledger(path: Path, date: str, stories: list[dict], epic: str = "combat") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"epic": epic, "date": date, "stories": stories}),
        encoding="utf-8",
    )
    return path


def story(number: str, title: str, status: str, path: str | None = None, **extra) -> dict:
    entry = {
        "number": number,
        "path": path or f"production/epics/combat/story-{number}.md",
        "title": title,
        "type": "Logic",
        "tr": f"TR-combat-{number}",
        "adr": "ADR-0001",
        "status": status,
        "estimate": "M",
    }
    entry.update(extra)
    return entry


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class StoriesLedgerTests(unittest.TestCase):
    def test_diff_classifies_blocked_ready_transitions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write_ledger(
                root / "previous.json",
                "2026-11-01",
                [
                    story("001", "Resolved", "Blocked"),
                    story("002", "Reopened", "Ready"),
                    story("004", "Recurring", "Blocked", runs_open=2),
                    story("005", "Gone", "Blocked"),
                ],
            )
            new = write_ledger(
                root / "new.json",
                "2026-12-14",
                [
                    story("001", "Resolved", "Ready"),
                    story("002", "Reopened", "Blocked"),
                    story("003", "Brand new", "Blocked"),
                    story("004", "Recurring", "Blocked"),
                ],
            )
            result = run("diff", str(new), "--previous", str(previous), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledger"]["counts"]["resolved"], 2)
            self.assertEqual(data["ledger"]["counts"]["reopened"], 1)
            self.assertEqual(data["ledger"]["counts"]["recurring"], 1)
            self.assertEqual(data["ledger"]["counts"]["new"], 1)

            written = json.loads(new.read_text(encoding="utf-8"))
            by_number = {entry["number"]: entry for entry in written["stories"]}
            self.assertEqual(by_number["001"]["transition"], "resolved")
            self.assertEqual(by_number["001"]["runs_open"], 0)
            self.assertEqual(by_number["002"]["transition"], "reopened")
            self.assertEqual(by_number["002"]["runs_open"], 1)
            self.assertEqual(by_number["004"]["transition"], "recurring")
            self.assertEqual(by_number["004"]["runs_open"], 3)
            self.assertEqual(by_number["004"]["first_seen"], "2026-11-01")
            self.assertTrue(by_number["005"]["absent"])
            self.assertEqual(by_number["005"]["transition"], "resolved")
            self.assertEqual(written["counts"]["by_status"], {"Ready": 1, "Blocked": 3})
            self.assertEqual(written["counts"]["by_type"], {"Logic": 4})

    def test_diff_flags_number_reuse(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write_ledger(
                root / "previous.json",
                "2026-11-01",
                [
                    story(
                        "001",
                        "Old hitbox",
                        "Ready",
                        path="production/epics/combat/story-001-old-hitbox.md",
                    )
                ],
            )
            new = write_ledger(
                root / "new.json",
                "2026-12-14",
                [
                    story(
                        "001",
                        "New hitbox",
                        "Ready",
                        path="production/epics/combat/story-001-new-hitbox.md",
                    )
                ],
            )
            result = run("diff", str(new), "--previous", str(previous), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("NUMBER REUSE 001", result.stdout)

            data = json.loads(
                run("diff", str(new), "--previous", str(previous), "--json").stdout
            )
            self.assertEqual(len(data["ledger"]["number_reuse"]), 1)
            reuse = data["ledger"]["number_reuse"][0]
            self.assertEqual(
                reuse["previous_path"], "production/epics/combat/story-001-old-hitbox.md"
            )
            self.assertEqual(reuse["path"], "production/epics/combat/story-001-new-hitbox.md")
            self.assertTrue(json.loads(new.read_text(encoding="utf-8"))["stories"][0]["number_reuse"])

    def test_status_lists_blocked_stories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epic = root / "production/epics/combat"
            story_path = epic / "story-002-parry.md"
            story_path.parent.mkdir(parents=True, exist_ok=True)
            story_path.write_text(
                "# Story\n\n**Status**: Blocked\n\n"
                "BLOCKED: ADR-0004 is Proposed - accept it first\n",
                encoding="utf-8",
            )
            write_ledger(
                epic / "stories-ledger.json",
                "2026-12-14",
                [
                    {
                        "number": "001",
                        "path": "production/epics/combat/story-001-hit.md",
                        "title": "Hit",
                        "status": "Ready",
                        "adr": "ADR-0001",
                    },
                    {
                        "number": "002",
                        "path": "production/epics/combat/story-002-parry.md",
                        "title": "Parry",
                        "status": "Blocked",
                        "adr": "ADR-0004",
                    },
                ],
            )
            loot = root / "production/epics/loot"
            write_ledger(
                loot / "stories-ledger.json",
                "2026-12-14",
                [
                    {
                        "number": "001",
                        "path": "production/epics/loot/story-001-drop.md",
                        "title": "Drop table",
                        "status": "Blocked",
                        "adr": "ADR-0007",
                    }
                ],
                epic="loot",
            )
            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledgers"], 2)
            self.assertEqual([item["number"] for item in data["blocked"]], ["002", "001"])
            self.assertIn("ADR-0004 is Proposed", data["blocked"][0]["reason"])
            self.assertEqual(data["blocked"][1]["reason"], "ADR-0007 is not Accepted")

            text = run("status", "--root", str(root)).stdout
            self.assertIn("combat/002", text)
            self.assertIn("loot/001", text)

    def test_check_epic_flags_table_and_file_mismatches(self):
        with tempfile.TemporaryDirectory() as temporary:
            epic = Path(temporary) / "production/epics/combat"
            epic.mkdir(parents=True)
            (epic / "story-001-hitbox.md").write_text("# Story 001\n", encoding="utf-8")
            (epic / "story-001-alt.md").write_text("# Story 001 duplicate\n", encoding="utf-8")
            (epic / "story-002-menu.md").write_text("# Story 002\n", encoding="utf-8")
            (epic / "EPIC.md").write_text(
                "# Epic: Combat\n\n## Stories\n\n"
                "| # | Story | Type | Status | ADR |\n"
                "|---|-------|------|--------|-----|\n"
                "| 001 | Hitbox | Logic | Ready | ADR-0001 |\n"
                "| 003 | Ghost row | UI | Ready | ADR-0002 |\n",
                encoding="utf-8",
            )
            write_ledger(
                epic / "stories-ledger.json",
                "2026-12-14",
                [
                    {
                        "number": "001",
                        "path": "production/epics/combat/story-001-hitbox.md",
                        "title": "Hitbox",
                        "status": "Ready",
                    },
                    {
                        "number": "005",
                        "path": "production/epics/combat/story-005-ghost.md",
                        "title": "Ghost ledger",
                        "status": "Blocked",
                        "adr": "ADR-0009",
                    },
                ],
            )
            result = run("check-epic", str(epic), "--json")
            self.assertEqual(result.returncode, 1)
            data = json.loads(result.stdout)
            checks = {issue["check"] for issue in data["issues"]}
            self.assertEqual(
                checks,
                {
                    "file-missing-from-table",
                    "table-row-missing-file",
                    "duplicate-story-number",
                    "ledger-story-missing-file",
                },
            )

    def test_check_epic_reports_a_clean_epic(self):
        with tempfile.TemporaryDirectory() as temporary:
            epic = Path(temporary) / "production/epics/combat"
            epic.mkdir(parents=True)
            (epic / "story-001-hitbox.md").write_text("# Story 001\n", encoding="utf-8")
            (epic / "EPIC.md").write_text(
                "# Epic: Combat\n\n## Stories\n\n"
                "| # | Story | Type | Status | ADR |\n"
                "|---|-------|------|--------|-----|\n"
                "| 001 | Hitbox | Logic | Ready | ADR-0001 |\n",
                encoding="utf-8",
            )
            write_ledger(
                epic / "stories-ledger.json",
                "2026-12-14",
                [
                    {
                        "number": "001",
                        "path": "production/epics/combat/story-001-hitbox.md",
                        "title": "Hitbox",
                        "status": "Ready",
                    }
                ],
            )
            result = run("check-epic", str(epic))
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
