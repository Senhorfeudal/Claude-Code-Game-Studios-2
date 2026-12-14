"""Story splitter for /create-stories over-range drafts.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_split.py -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-split.py"
OUT_ROOT = Path("/tmp/opencode")

STORY = """# Story {number}: {title}

> **Epic**: combat
> **Status**: Ready
> **Layer**: Core
> **Type**: {type}
> **Estimate**: M

## Context

**GDD**: `design/gdd/combat.md`
**Requirement**: `{requirement}`

**ADR Governing Implementation**: {adr}

---

## Acceptance Criteria

{criteria}

---

## Dependencies

- Depends on: None
- Unlocks: None
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def story(root: Path, number: str, title: str, criteria: list[str]) -> Path:
    return write(
        root,
        f"production/epics/combat/story-{number}-{title.lower().replace(' ', '-')}.md",
        STORY.format(
            number=number,
            title=title,
            type="Logic",
            requirement="TR-combat-001",
            adr="ADR-0001: Hitbox resolution",
            criteria="\n".join(f"- [ ] {criterion}" for criterion in criteria),
        ),
    )


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def by_id(data: dict, number: str) -> dict:
    return next(story for story in data["stories"] if story["id"] == number)


class StorySplitTests(unittest.TestCase):
    def test_over_range_story_splits_into_two_parts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(
                root,
                "001",
                "Hitbox resolution",
                [
                    "Given a combat scene is loaded",
                    "TR-combat-001 hitbox resolves on contact with an enemy",
                    "TR-combat-001 hitbox ignores friendly actors",
                    "TR-damage-002 damage applies once per hit",
                    "TR-damage-002 damage shows a floating number",
                    "TR-damage-002 damage number fades after one second",
                ],
            )
            result = run("--epic-dir", str(root / "production/epics/combat"), "--granularity", "balanced", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            split = by_id(data, "001")
            self.assertEqual(split["status"], "SPLIT")
            self.assertEqual(len(split["parts"]), 2)
            self.assertEqual([part["count"] for part in split["parts"]], [3, 3])
            for part in split["parts"]:
                self.assertEqual(part["tr"], ["TR-combat-001"])
                self.assertEqual(part["adr"], ["ADR-0001"])
            self.assertEqual(split["parts"][1]["depends_on"], ["part 1"])
            self.assertIn("depends on part 1", split["parts"][1]["ordering"])
            self.assertIn("keeps the story's Dependencies", split["parts"][0]["ordering"])

    def test_in_range_story_is_untouched(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(
                root,
                "002",
                "Damage numbers",
                [
                    "damage shows a floating number",
                    "the number fades after one second",
                    "the number follows the target",
                ],
            )
            result = run("--epic-dir", str(root / "production/epics/combat"), "--granularity", "balanced", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(by_id(data, "002")["status"], "OK")
            self.assertNotIn("parts", by_id(data, "002"))

    def test_single_compound_criterion_cannot_split(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(
                root,
                "003",
                "Boss encounter",
                [
                    (
                        "The boss enters the arena, locks the gate behind the player, plays its intro "
                        "animation, waits for the camera to settle, applies the enrage timer, spawns "
                        "two adds on either side, telegraphs the first slam, resolves the slam damage "
                        "against every actor inside the radius, knocks them back, updates the health "
                        "bar, and only then returns control to the player"
                    )
                ],
            )
            result = run("--epic-dir", str(root / "production/epics/combat"), "--granularity", "fine", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(by_id(data, "003")["status"], "CANNOT_SPLIT")
            self.assertEqual(
                by_id(data, "003")["message"],
                "cannot split: one criterion, needs a design decision",
            )

    def test_story_list_markdown_is_parsed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            draft = write(
                root,
                "drafts.md",
                """## Stories for Epic: combat

Story 001: Hitbox resolution
  Type: Logic
  Requirement: TR-combat-001
  ADR: ADR-0001
  - [ ] Given a combat scene is loaded
  - [ ] TR-combat-001 hitbox resolves on contact
  - [ ] TR-combat-001 hitbox ignores friendly actors
  - [ ] TR-damage-002 damage applies once per hit
  - [ ] TR-damage-002 damage number fades
""",
            )
            result = run("--stories", str(draft), "--granularity", "balanced", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            split = by_id(data, "001")
            self.assertEqual(split["status"], "SPLIT")
            self.assertEqual(split["type"], "Logic")
            self.assertEqual(split["tr"], ["TR-combat-001"])
            self.assertEqual(split["adr"], ["ADR-0001"])
            self.assertEqual(len(split["parts"]), 2)

    def test_out_outside_tmp_opencode_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Hitbox resolution", ["hitbox resolves", "damage applies"])
            out = root / "report.json"
            result = run(
                "--epic-dir", str(root / "production/epics/combat"),
                "--granularity", "balanced",
                "--json",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("--out may only write under", result.stderr)
            self.assertFalse(out.exists())

    def test_out_under_tmp_opencode_is_written(self):
        OUT_ROOT.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(dir=OUT_ROOT))
        try:
            root = directory / "project"
            story(root, "001", "Hitbox resolution", ["hitbox resolves", "damage applies"])
            out = directory / "report.json"
            result = run(
                "--epic-dir", str(root / "production/epics/combat"),
                "--granularity", "balanced",
                "--json",
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(out.is_file())
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["granularity"], "balanced")
        finally:
            shutil.rmtree(directory)


if __name__ == "__main__":
    unittest.main()
