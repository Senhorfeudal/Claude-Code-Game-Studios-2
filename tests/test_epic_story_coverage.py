"""Epic story coverage matrix for /create-stories.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_epic_story_coverage.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/epic-story-coverage.py"

EPIC = """# Epic: Combat

> **Layer**: Core
> **GDD**: design/gdd/combat.md
> **Status**: Ready
> **Stories**: {stories}

## GDD Requirements

| TR-ID | Requirement | ADR Coverage |
|-------|-------------|--------------|
{rows}
"""

EPIC_EMPTY = """# Epic: Combat

> **Layer**: Core
> **Status**: Ready
> **Stories**: {stories}
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def story_text(
    requirement: str,
    adr: str = "ADR-0001",
    status: str = "Ready",
    story_type: str = "Logic",
) -> str:
    return f"""# Story 001: Test story

> **Status**: {status}
> **Type**: {story_type}

## Context

**Requirement**: `{requirement}`
**ADR Governing Implementation**: {adr}
"""


def setup(
    root: Path,
    rows: str | None,
    stories: dict[str, str],
    project: str = "modes:\n  rigor: standard\n",
) -> None:
    write(root, "project.yaml", project)
    template = EPIC if rows is not None else EPIC_EMPTY
    write(
        root,
        "production/epics/combat/EPIC.md",
        template.format(stories=f"{len(stories)} stories", rows=rows or ""),
    )
    for name, text in stories.items():
        write(root, f"production/epics/combat/{name}", text)


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def data(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout)


class EpicStoryCoverageTests(unittest.TestCase):
    def test_tr_with_no_story_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(
                root,
                "| TR-combat-001 | Hit detection | ADR-0001 |\n"
                "| TR-combat-002 | Parry window | ADR-0002 |",
                {"story-001-hitbox.md": story_text("TR-combat-001")},
            )
            result = run(root, "--epic", "combat", "--json", "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            matrix = {row["tr"]: row for row in data(result)["rows"]}
            self.assertEqual(matrix["TR-combat-001"]["state"], "covered")
            self.assertEqual(matrix["TR-combat-002"]["state"], "no-story")
            issues = data(result)["issues"]
            self.assertIn("no-story", {issue["check"] for issue in issues})
            self.assertNotIn("error", {issue["severity"] for issue in issues})

    def test_duplicate_coverage_is_named(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(
                root,
                "| TR-combat-001 | Hit detection | ADR-0001 |",
                {
                    "story-001-hitbox.md": story_text("TR-combat-001"),
                    "story-002-hitbox-fix.md": story_text("TR-combat-001"),
                },
            )
            result = run(root, "--epic", "combat", "--json")
            self.assertEqual(result.returncode, 0, result.stdout)
            matrix = {row["tr"]: row for row in data(result)["rows"]}
            self.assertEqual(matrix["TR-combat-001"]["state"], "duplicate")
            self.assertEqual(
                matrix["TR-combat-001"]["stories"],
                ["story-001-hitbox.md", "story-002-hitbox-fix.md"],
            )
            duplicate = next(
                issue for issue in data(result)["issues"] if issue["check"] == "duplicate"
            )
            self.assertIn("story-001-hitbox.md", duplicate["message"])
            self.assertIn("story-002-hitbox-fix.md", duplicate["message"])

    def test_story_tr_not_in_the_epic_is_strict_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(
                root,
                "| TR-combat-001 | Hit detection | ADR-0001 |",
                {"story-001-hitbox.md": story_text("TR-combat-099")},
            )
            result = run(root, "--epic", "combat", "--json")
            self.assertEqual(result.returncode, 0, result.stdout)
            issue = next(
                issue
                for issue in data(result)["issues"]
                if issue["check"] == "story-unknown-tr"
            )
            self.assertEqual(issue["severity"], "warning")
            self.assertIn("TR-combat-099", issue["message"])

            result = run(root, "--epic", "combat", "--json", "--strict")
            self.assertEqual(result.returncode, 1)
            issue = next(
                issue
                for issue in data(result)["issues"]
                if issue["check"] == "story-unknown-tr"
            )
            self.assertEqual(issue["severity"], "error")

    def test_full_coverage_is_clean(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(
                root,
                "| TR-combat-001 | Hit detection | ADR-0001 |\n"
                "| TR-combat-002 | Parry window | ADR-0002 |",
                {
                    "story-001-hitbox.md": story_text("TR-combat-001"),
                    "story-002-parry.md": story_text("TR-combat-002"),
                },
            )
            result = run(root, "--epic", "combat", "--json", "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            payload = data(result)
            self.assertEqual(payload["issues"], [])
            self.assertEqual({row["state"] for row in payload["rows"]}, {"covered"})
            self.assertEqual(payload["summary"]["no_story"], 0)

    def test_empty_table_warns_at_standard_and_is_expected_at_minimal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            setup(
                root,
                None,
                {"story-001-menu.md": story_text("Brief MVP feature 1")},
            )
            result = run(root, "--epic", "combat", "--json", "--strict")
            self.assertEqual(result.returncode, 1)
            issue = next(
                issue for issue in data(result)["issues"] if issue["check"] == "empty-table"
            )
            self.assertEqual(issue["severity"], "error")

            write(root, "project.yaml", "modes:\n  rigor: minimal\n")
            result = run(root, "--epic", "combat", "--json", "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            issue = next(
                issue for issue in data(result)["issues"] if issue["check"] == "empty-table"
            )
            self.assertEqual(issue["severity"], "info")
            self.assertIn("expected at minimal", issue["message"])


if __name__ == "__main__":
    unittest.main()
