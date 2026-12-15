"""Slice scope builder for /vertical-slice Phase 2.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_slice_scope.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/slice-scope.py"

INDEX = """# Systems Index: Test Game

> **Status**: Draft
> **Created**: 2026-01-01
> **Last Updated**: 2026-01-01
> **Source Concept**: design/gdd/game-concept.md

## Systems Enumeration

| # | System Name | Category | Priority | Status | Design Doc | Depends On |
|---|-------------|----------|----------|--------|------------|------------|
| 1 | Input | Core | MVP | In Design | design/gdd/input.md | — |
| 2 | Player Controller | Core | MVP | In Design | design/gdd/player-controller.md | Input |
| 3 | Camera | Core | MVP | In Design | design/gdd/camera.md | Input |
| 4 | Combat | Gameplay | MVP | In Design | design/gdd/combat.md | Player Controller |
| 5 | Save System | Persistence | Alpha | Not Started | — | Input |

## Dependency Map

### Foundation Layer (no dependencies)

1. Input — raw input events

### Core Layer (depends on foundation)

1. Player Controller — depends on: Input
2. Camera — depends on: Input

### Feature Layer (depends on core)

1. Combat — depends on: Player Controller

### Presentation Layer (depends on features)

1. Save System — depends on: Input

## Recommended Design Order

| Order | System | Priority | Layer | Agent(s) | Est. Effort |
|-------|--------|----------|-------|----------|-------------|
| 1 | Input | MVP | Foundation | gameplay-programmer | S |
| 2 | Player Controller | MVP | Core | gameplay-programmer | M |
| 3 | Camera | MVP | Core | gameplay-programmer | S |
| 4 | Combat | MVP | Feature | game-designer | M |
| 5 | Save System | Alpha | Presentation | gameplay-programmer | S |
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(root: Path) -> None:
    write(root, "design/gdd/systems-index.md", INDEX)


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


def run_text(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class SliceScopeTests(unittest.TestCase):
    def test_named_system_pulls_in_dependency_closure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result, data = run(root, "--question", "Does combat feel good within 5 minutes?")
            self.assertEqual(result.returncode, 0, result.stderr)
            names = [entry["name"] for entry in data["in_scope"]]
            self.assertEqual(names, ["Input", "Player Controller", "Combat"])
            why = {entry["name"]: entry["why"] for entry in data["in_scope"]}
            self.assertEqual(why["Combat"], "named in the question")
            self.assertEqual(why["Player Controller"], "dependency of Combat")
            self.assertEqual(why["Input"], "dependency of Player Controller")
            layer = {entry["name"]: entry["layer"] for entry in data["in_scope"]}
            self.assertEqual(layer["Input"], "Foundation")
            self.assertEqual(layer["Combat"], "Feature")

            text = run_text(root, "--question", "Does combat feel good within 5 minutes?")
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("VALIDATION QUESTION:", text.stdout)
            self.assertIn("IN SCOPE (3 system(s)):", text.stdout)
            self.assertIn("OUT OF SCOPE (2 system(s)):", text.stdout)
            self.assertIn("RISKIEST DEPENDENCY: Input", text.stdout)

    def test_question_matching_nothing_warns_instead_of_inventing_scope(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result, data = run(root, "--question", "Does the menu look nice?")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                data["warning"], "question matches no system: name one or pick from the index"
            )
            self.assertEqual(data["in_scope"], [])
            self.assertEqual(data["out_of_scope"], [])
            self.assertIsNone(data["riskiest"])

            text = run_text(root, "--question", "Does the menu look nice?")
            self.assertIn("WARNING: question matches no system", text.stdout)
            self.assertNotIn("IN SCOPE", text.stdout)

    def test_out_of_scope_system_is_listed_with_its_reason(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            _, data = run(root, "--question", "Does combat feel good within 5 minutes?")
            out = {entry["name"]: entry for entry in data["out_of_scope"]}
            self.assertEqual(set(out), {"Camera", "Save System"})
            self.assertEqual(out["Camera"]["reason"], "not needed to answer the question")
            self.assertEqual(out["Camera"]["layer"], "Core")

            text = run_text(root, "--question", "Does combat feel good within 5 minutes?")
            self.assertIn("- Camera (Core) — not needed to answer the question", text.stdout)

    def test_deep_dependency_is_flagged_as_riskiest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            _, data = run(root, "--question", "Does combat feel good within 5 minutes?")
            risk = data["riskiest"]
            self.assertIsNotNone(risk)
            self.assertEqual(risk["name"], "Input")
            self.assertEqual(risk["depth"], 2)
            self.assertEqual(risk["dependents"], ["Player Controller"])
            self.assertIn("stub", risk["stub"].lower())
            self.assertIn("Player Controller", risk["stub"])

    def test_gdd_summary_matches_a_mechanic_the_question_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, "design/gdd/combat.md", "# Combat\n\n## Summary\n\nDodge rolls avoid attacks.\n")
            _, data = run(root, "--question", "Can the player dodge an attack?")
            seeds = {entry["name"]: entry for entry in data["seeds"]}
            self.assertIn("Combat", seeds)
            self.assertEqual(seeds["Combat"]["match"], "summary")
            self.assertIn("'dodge'", seeds["Combat"]["why"])
            self.assertIn("Player Controller", [entry["name"] for entry in data["in_scope"]])


if __name__ == "__main__":
    unittest.main()
