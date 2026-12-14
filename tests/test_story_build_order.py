"""Build-order planner for /create-stories Phase 6/7.

Run from the repository root:
    python3 -m unittest tests.test_story_build_order -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-build-order.py"

STORY = """# Story {number}: {title}

> **Epic**: combat
> **Status**: {status}
> **Layer**: {layer}
> **Type**: {type}

## Context

**GDD**: `design/gdd/combat.md`
**Requirement**: `{requirement}`

**ADR Governing Implementation**: {adr}

---

## Acceptance Criteria

- [ ] a criterion

---

## Dependencies

- Depends on: {depends}
- Unlocks: None
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def story(
    root: Path,
    number: str,
    title: str,
    depends: str = "None",
    type: str = "Logic",
    layer: str = "Core",
    status: str = "Ready",
    adr: str = "ADR-0001: Hitbox resolution",
    requirement: str = "TR-combat-001",
) -> Path:
    return write(
        root,
        f"production/epics/combat/story-{number}-{title.lower().replace(' ', '-')}.md",
        STORY.format(
            number=number,
            title=title,
            status=status,
            layer=layer,
            type=type,
            requirement=requirement,
            adr=adr,
            depends=depends,
        ),
    )


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(*args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(*args, "--json")
    return result, json.loads(result.stdout or "{}")


class StoryBuildOrderTests(unittest.TestCase):
    def test_dependency_chain_orders_and_waves(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Hitbox")
            story(root, "002", "Damage", depends="story-001-hitbox.md")
            story(root, "003", "Damage numbers", depends="story-002-damage.md")
            result, data = run_json("--epic-dir", str(root / "production/epics/combat"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["order"], ["001", "002", "003"])
            self.assertEqual(data["waves"], [["001"], ["002"], ["003"]])
            self.assertEqual(data["stories"][1]["dependencies"], ["001"])

    def test_independent_stories_share_one_wave(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Hitbox")
            story(root, "002", "Stamina")
            _, data = run_json("--epic-dir", str(root / "production/epics/combat"))
            self.assertEqual(data["order"], ["001", "002"])
            self.assertEqual(data["waves"], [["001", "002"]])
            self.assertEqual(data["cycles"], [])

    def test_cycle_is_reported_and_no_order_claimed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Alpha", depends="story-002-beta.md")
            story(root, "002", "Beta", depends="story-001-alpha.md")
            story(root, "003", "Gamma", depends="story-001-alpha.md")
            result, data = run_json("--epic-dir", str(root / "production/epics/combat"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["order"], [])
            self.assertEqual(data["waves"], [])
            self.assertEqual(len(data["cycles"]), 1)
            cycle = data["cycles"][0]
            self.assertEqual(set(cycle["members"]), {"001", "002"})
            self.assertEqual(cycle["path"][0], cycle["path"][-1])
            self.assertEqual(data["waiting_on_cycle"], ["003"])
            text = run("--epic-dir", str(root / "production/epics/combat"))
            self.assertIn("No order is claimed past this cycle.", text.stdout)
            self.assertIn("Waiting on the cycle: story-003-gamma.md", text.stdout)

    def test_blocked_story_stays_in_order_with_adr_mark(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Hitbox")
            story(
                root,
                "002",
                "Boss",
                depends="story-001-hitbox.md",
                status="Blocked",
                adr="ADR-0004: Boss phases",
            )
            write(
                root,
                "docs/architecture/adr-0004-boss.md",
                "# ADR-0004: Boss phases\n\n## Status\n\nProposed\n",
            )
            _, data = run_json("--epic-dir", str(root / "production/epics/combat"))
            self.assertEqual(data["order"], ["001", "002"])
            self.assertEqual(data["stories"][1]["blocked"], "BLOCKED (ADR-0004 Proposed)")

    def test_foundation_behaviour_before_ui(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "HUD", type="UI", layer="Presentation")
            story(root, "002", "Damage", type="Logic", layer="Core")
            _, data = run_json("--epic-dir", str(root / "production/epics/combat"))
            self.assertEqual(data["order"], ["002", "001"])
            self.assertEqual(data["waves"], [["002", "001"]])

    def test_dependency_on_later_story_warns(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Alpha", depends="story-002-beta.md")
            story(root, "002", "Beta")
            _, data = run_json("--epic-dir", str(root / "production/epics/combat"))
            self.assertEqual(data["order"], ["002", "001"])
            self.assertEqual(len(data["warnings"]), 1)
            self.assertEqual(data["warnings"][0]["check"], "depends-on-later")
            self.assertEqual(data["warnings"][0]["story"], "story-001-alpha.md")
            self.assertEqual(data["warnings"][0]["depends_on"], "story-002-beta.md")

    def test_text_line_format_and_out_refuses_story_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story(root, "001", "Hitbox")
            epic = str(root / "production/epics/combat")
            result = run("--epic-dir", epic)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("001 story-001-hitbox.md [Logic] (depends on: none)", result.stdout)
            refused = run(
                "--epic-dir", epic,
                "--out", str(root / "production/epics/combat/story-999-report.md"),
            )
            self.assertEqual(refused.returncode, 2)
            self.assertIn("--out never writes a story file", refused.stderr)


if __name__ == "__main__":
    unittest.main()
