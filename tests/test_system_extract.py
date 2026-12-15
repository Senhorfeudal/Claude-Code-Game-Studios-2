"""Candidate system extraction for /map-systems Phase 2.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_system_extract.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/system-extract.py"

INDEX_HEADER = (
    "# Systems Index: Test Game\n\n"
    "> **Status**: Draft\n"
    "> **Created**: 2026-12-14\n"
    "> **Last Updated**: 2026-12-14\n"
    "> **Source Concept**: design/game-brief.md\n\n"
    "## Systems Enumeration\n\n"
    "| # | System Name | Category | Priority | Status | Design Doc | Depends On |\n"
    "|---|-------------|----------|----------|--------|------------|------------|\n"
)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(root, "--json", *args)
    return result, json.loads(result.stdout or "{}")


def line_of(text: str, needle: str) -> int:
    return next(
        number for number, line in enumerate(text.splitlines(), 1) if needle in line
    )


class SystemExtractTests(unittest.TestCase):
    def test_brief_features_become_one_candidate_each(self):
        brief = (
            "# Game Brief: Test\n\n"
            "## Features\n"
            "- [ ] Player movement\n"
            "- [x] Enemy AI\n"
            "- [ ] Menu screen\n\n"
            "## Core loop\n"
            "- Move and dodge.\n"
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/game-brief.md", brief)
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            names = [candidate["name"] for candidate in data["candidates"]]
            self.assertEqual(names, ["Player movement", "Enemy AI", "Menu screen"])
            by_name = {candidate["name"]: candidate for candidate in data["candidates"]}
            for name in names:
                candidate = by_name[name]
                self.assertEqual(candidate["kind"], "feature")
                self.assertEqual(candidate["state"], "new")
                self.assertEqual(candidate["source"]["file"], "design/game-brief.md")
                self.assertEqual(candidate["source"]["line"], line_of(brief, name))
                self.assertIn(name, candidate["source"]["quote"])
            self.assertEqual(by_name["Player movement"]["layer"], "Foundation")
            self.assertEqual(by_name["Enemy AI"]["layer"], "Core")
            self.assertEqual(by_name["Menu screen"]["layer"], "Presentation")
            self.assertEqual(data["summary"], {"candidates": 3, "new": 3, "existing": 0})

    def test_concept_repeated_mechanic_becomes_candidate(self):
        concept = (
            "# Game Concept: Test\n\n"
            "## Core Loop\n\n"
            "- The cone reveals walls.\n"
            "- Move the cone with the mouse.\n"
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/game-concept.md", concept)
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["source"], {"file": "design/gdd/game-concept.md", "kind": "concept"})
            self.assertEqual([candidate["name"] for candidate in data["candidates"]], ["Cone"])
            cone = data["candidates"][0]
            self.assertEqual(cone["kind"], "mechanic")
            self.assertEqual(cone["count"], 2)
            self.assertEqual(cone["source"]["line"], line_of(concept, "The cone reveals walls"))
            self.assertIn("repeated 2", cone["rationale"])
            self.assertNotIn("Walls", [candidate["name"] for candidate in data["candidates"]])

    def test_existing_index_entry_is_marked_and_not_duplicated(self):
        brief = "# Game Brief: Test\n\n## Features\n- [ ] Combat\n- [ ] Inventory\n"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/game-brief.md", brief)
            write(
                root,
                "design/gdd/systems-index.md",
                INDEX_HEADER + "| 1 | Combat | Gameplay | MVP | Not Started | — | — |\n",
            )
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(data["index"]["found"])
            self.assertEqual(data["index"]["systems"], ["Combat"])
            self.assertEqual(len(data["candidates"]), 2)
            by_name = {candidate["name"]: candidate for candidate in data["candidates"]}
            self.assertEqual(by_name["Combat"]["state"], "existing")
            self.assertEqual(by_name["Combat"]["index_name"], "Combat")
            self.assertIn("already in design/gdd/systems-index.md", by_name["Combat"]["rationale"])
            self.assertEqual(by_name["Inventory"]["state"], "new")
            self.assertEqual(data["summary"]["existing"], 1)

    def test_brief_hooks_label_feeds_repeated_mechanics(self):
        brief = (
            "# Game Brief: Test\n\n"
            "**Hooks:** the cone is the hook.\n\n"
            "## Core loop\n"
            "- Keep the cone on the enemy.\n"
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/game-brief.md", brief)
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            names = [candidate["name"] for candidate in data["candidates"]]
            self.assertIn("Cone", names)
            cone = next(candidate for candidate in data["candidates"] if candidate["name"] == "Cone")
            self.assertEqual(cone["count"], 2)

    def test_no_concept_or_brief_is_a_clear_message(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(root)
            self.assertEqual(result.returncode, 2)
            self.assertIn("no game concept found", result.stderr)
            self.assertIn("design/gdd/game-concept.md", result.stderr)
            self.assertIn("design/game-brief.md", result.stderr)
            self.assertIn("/brainstorm", result.stderr)

    def test_out_writes_the_table_with_source_lines(self):
        brief = "# Game Brief: Test\n\n## Features\n- [ ] Player movement\n"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/game-brief.md", brief)
            out = root / "candidates.md"
            result = run(root, "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("| Candidate | Source | Layer hint | Rationale | State |", text)
            self.assertIn("Player movement", text)
            self.assertIn(f"design/game-brief.md:{line_of(brief, 'Player movement')}", text)
            self.assertIn("CANDIDATES 1 · NEW 1 · EXISTING 0", text)


if __name__ == "__main__":
    unittest.main()
