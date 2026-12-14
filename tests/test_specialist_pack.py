"""Adversarial specialist pack for /design-review Phase 3b.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_specialist_pack.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/specialist-pack.py"
ROOT = Path(__file__).resolve().parents[1]

COMBAT_GDD = """# Combat System

## Overview
Melee combat resolves one attack against one target.

## Player Fantasy
The player reads the enemy tell and answers with the right strike.

## Detailed Design
### Core Rules
Attack rolls against defense and the difference becomes damage.

## Formulas
damage = max(0, attack - defense)
stagger = hit_damage / (poise + 1)

## Edge Cases
- Defense above attack.

## Dependencies
- enemy-definition-data

## Acceptance Criteria
- A hit deals damage equal to attack minus defense.
"""

UI_GDD = """# Pause Menu

## Overview
The pause menu lets the player resume, restart or quit.

## UI Requirements
- Resume button, restart button, quit button.

## Detailed Design
### States and Transitions
Paused -> Resumed when resume is pressed.

## Edge Cases
- Menu opened during a cutscene.

## Acceptance Criteria
- The menu closes within one frame of pressing resume.
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def pack(gdd: Path, *args: str) -> dict:
    result = run("--gdd", str(gdd), "--root", str(ROOT), "--json", *args)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class SpecialistPackTests(unittest.TestCase):
    def test_combat_gdd_gets_gameplay_specialists(self):
        with tempfile.TemporaryDirectory() as temporary:
            gdd = write(Path(temporary), "combat.md", COMBAT_GDD)
            data = pack(gdd)
            agents = [specialist["agent"] for specialist in data["specialists"]]
            for agent in ("game-designer", "systems-designer", "qa-lead"):
                self.assertIn(agent, agents)
            for specialist in data["specialists"]:
                self.assertGreaterEqual(len(specialist["questions"]), 3)
                self.assertLessEqual(len(specialist["questions"]), 5)
                self.assertTrue(specialist["signals"])

    def test_ui_gdd_gets_ui_specialists_without_gameplay_baseline(self):
        with tempfile.TemporaryDirectory() as temporary:
            gdd = write(Path(temporary), "pause-menu.md", UI_GDD)
            data = pack(gdd)
            agents = [specialist["agent"] for specialist in data["specialists"]]
            self.assertIn("ux-designer", agents)
            self.assertIn("ui-programmer", agents)
            self.assertNotIn("game-designer", agents)
            ui = next(specialist for specialist in data["specialists"] if specialist["agent"] == "ui-programmer")
            headings = [section["heading"] for section in ui["sections"]]
            self.assertIn("UI Requirements", headings)

    def test_lean_mode_skips_specialists(self):
        with tempfile.TemporaryDirectory() as temporary:
            gdd = write(Path(temporary), "combat.md", COMBAT_GDD)
            result = run("--gdd", str(gdd), "--root", str(ROOT), "--mode", "lean")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("specialists skipped at lean", result.stdout)
            self.assertNotIn("creative-director", result.stdout)
            self.assertIn("Main-review checklist", result.stdout)
            data = pack(gdd, "--mode", "solo")
            self.assertTrue(data["skipped"])
            self.assertEqual(data["specialists"], [])
            self.assertIn("specialists skipped at solo", data["message"])

    def test_formulas_get_boundary_questions(self):
        with tempfile.TemporaryDirectory() as temporary:
            gdd = write(Path(temporary), "combat.md", COMBAT_GDD)
            data = pack(gdd)
            systems = next(
                specialist for specialist in data["specialists"] if specialist["agent"] == "systems-designer"
            )
            questions = " ".join(systems["questions"]).lower()
            self.assertIn("boundary", questions)
            self.assertIn("divide by zero", questions)
            self.assertTrue(
                any("damage = max(0, attack - defense)" in question for question in systems["questions"])
            )
            sections = [section["heading"] for section in systems["sections"]]
            self.assertIn("Formulas", sections)

    def test_out_refuses_to_overwrite_the_gdd(self):
        with tempfile.TemporaryDirectory() as temporary:
            gdd = write(Path(temporary), "combat.md", COMBAT_GDD)
            result = run("--gdd", str(gdd), "--root", str(ROOT), "--out", str(gdd))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("refusing to overwrite", result.stderr)
            self.assertEqual(gdd.read_text(encoding="utf-8"), COMBAT_GDD)


if __name__ == "__main__":
    unittest.main()
