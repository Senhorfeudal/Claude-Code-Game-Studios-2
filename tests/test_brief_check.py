"""Brief self-check for /brainstorm: required fields, Features, Build order.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_brief_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/brief-check.py"

CLEAN_GAME = """# Game Brief: Lantern Run

## In your words

A tiny game about carrying a lantern.

**Pitch:** Carry the last lantern through a collapsing mine.

**Genre:** maze chase

## Core loop
- explore
- find fuel

## Goal & fail state
Goal: reach the exit with the lantern lit. Fail: the light dies before you escape.

## Features
- [ ] Dash with a short cooldown
- [ ] Procedural mine layout

## Out of scope
- multiplayer

## Build order
1. Dash with a short cooldown
2. Procedural mine layout
"""

CLEAN_SOFTWARE = """# Software Brief: Decision Ledger

## Problem

The team loses track of decisions.

## Platform and stack

Web app, TypeScript, SQLite.

## Features (max 7)

- [ ] Add a decision
- [x] List decisions

## Build order

1. Add a decision
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )


class BriefCheckTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def check(self, text: str, name: str = "design/game-brief.md") -> dict:
        write(self.root, name, text)
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def checks(self, data: dict) -> set[str]:
        return {problem["check"] for problem in data["problems"]}

    def test_clean_game_brief(self):
        data = self.check(CLEAN_GAME)
        self.assertEqual(data["kind"], "game")
        self.assertEqual(data["counts"], {"error": 0, "warning": 0, "info": 0})
        self.assertEqual(data["problems"], [])

    def test_feature_missing_from_build_order(self):
        data = self.check(CLEAN_GAME.replace("2. Procedural mine layout\n", ""))
        missing = [p for p in data["problems"] if p["check"] == "build-order-missing"]
        self.assertEqual(len(missing), 1)
        self.assertIn("Procedural mine layout", missing[0]["message"])
        self.assertGreater(missing[0]["line"], 0)

    def test_duplicate_in_build_order(self):
        data = self.check(CLEAN_GAME.replace("2. Procedural mine layout", "2. Dash with a short cooldown"))
        duplicate = [p for p in data["problems"] if p["check"] == "build-order-duplicate"]
        self.assertEqual(len(duplicate), 1)
        self.assertIn("Dash with a short cooldown", duplicate[0]["message"])
        self.assertIn("build-order-missing", self.checks(data))

    def test_placeholder_left(self):
        data = self.check(
            CLEAN_GAME.replace(
                "Carry the last lantern through a collapsing mine.",
                "[The game in one excited sentence.]",
            )
        )
        placeholder = [p for p in data["problems"] if p["check"] == "placeholder"]
        self.assertEqual(len(placeholder), 1)
        self.assertIn("The game in one excited sentence.", placeholder[0]["message"])

    def test_missing_fail_state(self):
        data = self.check(
            CLEAN_GAME.replace(
                "Goal: reach the exit with the lantern lit. Fail: the light dies before you escape.",
                "Goal: reach the exit with the lantern lit.",
            )
        )
        self.assertIn("goal-missing-fail", self.checks(data))
        self.assertNotIn("goal-missing-goal", self.checks(data))

    def test_software_section_in_game_brief(self):
        data = self.check(CLEAN_GAME + "\n## Acceptance criteria\n\n- [ ] the app works\n")
        cross = [p for p in data["problems"] if p["check"] == "cross-kind"]
        self.assertEqual(len(cross), 1)
        self.assertIn("software-only", cross[0]["message"])
        self.assertIn("Acceptance criteria", cross[0]["message"])

    def test_clean_software_brief(self):
        data = self.check(CLEAN_SOFTWARE, name="design/software-brief.md")
        self.assertEqual(data["kind"], "software")
        self.assertEqual(data["counts"], {"error": 0, "warning": 0, "info": 0})

    def test_strict_exits_on_errors(self):
        write(self.root, "design/game-brief.md", CLEAN_GAME.replace("## Build order", "## Order"))
        soft = run(self.root)
        self.assertEqual(soft.returncode, 0, soft.stderr)
        self.assertGreater(json.loads(soft.stdout)["counts"]["error"], 0)
        strict = run(self.root, "--strict")
        self.assertEqual(strict.returncode, 1)
        self.assertIn("required field missing: Build order", strict.stdout)


if __name__ == "__main__":
    unittest.main()
