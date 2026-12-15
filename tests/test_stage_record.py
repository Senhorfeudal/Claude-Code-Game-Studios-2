"""Machine-readable stage record for /project-stage-detect.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_stage_record.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/stage-record.py"
RECORD = "production/session-state/project-stage.json"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, json.loads(result.stdout or "{}")


class StageRecordTests(unittest.TestCase):
    def test_concept_only(self):
        # The skill's table: Concept is "no game concept doc, brainstorming
        # phase". A written concept doc is what moves the project on (the
        # boundary test below), so an empty tree is the Concept fixture.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "README.md", "# An idea\n")
            result, record = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(record["stage"], "Concept")
            self.assertEqual(record["observed_stage"], "Concept")
            self.assertEqual(record["next_stage"], "Systems Design")
            self.assertIsNone(record["configured"])
            self.assertEqual(record["confidence"], "high")
            self.assertEqual(record["contradictions"], [])

    def test_gdds_present_is_systems_design(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/game-concept.md", "# Concept\n")
            write(root, "design/gdd/combat.md", "# Combat\n")
            write(root, "design/gdd/inventory.md", "# Inventory\n")
            _, record = run(root)
            self.assertEqual(record["stage"], "Systems Design")
            self.assertEqual(record["observed_stage"], "Systems Design")
            self.assertEqual(record["next_stage"], "Technical Setup")
            self.assertEqual(record["confidence"], "high")
            gdds = next(
                row
                for row in record["evidence"]
                if row["artifact"] == "design/gdd/*.md (system GDDs)"
            )
            self.assertTrue(gdds["exists"])
            self.assertEqual(gdds["count"], 2)
            self.assertIn("design/gdd/systems-index.md", record["gaps_to_next"])

    def test_concept_doc_alone_moves_to_systems_design(self):
        # The table's boundary: "Systems Design: game concept exists, systems
        # index missing or incomplete".
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/game-brief.md", "# Brief\n")
            _, record = run(root)
            self.assertEqual(record["observed_stage"], "Systems Design")
            self.assertEqual(record["confidence"], "high")

    def test_story_without_gdd_is_a_contradiction(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/game-concept.md", "# Concept\n")
            write(root, "production/epics/core/story-001-hitbox.md", "# Story\n")
            _, record = run(root)
            self.assertEqual(record["stage"], "Systems Design")
            self.assertNotEqual(record["confidence"], "high")
            self.assertTrue(record["contradictions"])
            self.assertTrue(
                any(
                    item["artifact"] == "production/epics/**/story-*.md"
                    and item["missing_stage"] == "Systems Design"
                    and "design/gdd/*.md (system GDDs)" in item["missing"]
                    for item in record["contradictions"]
                ),
                record["contradictions"],
            )

    def test_configured_stage_is_reported_with_its_agreement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "project:\n  stage: Release\n")
            _, record = run(root)
            self.assertEqual(record["stage"], "Release")
            self.assertEqual(record["observed_stage"], "Concept")
            self.assertEqual(record["configured"]["source"], "project.yaml")
            self.assertFalse(record["configured"]["agrees"])
            self.assertEqual(record["confidence"], "low")
            self.assertIsNone(record["next_stage"])

    def test_helper_rows_are_used_when_present(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                ".claude/scripts/project-state.sh",
                "#!/usr/bin/env bash\n"
                "printf 'engine\\tGodot\\n'\n"
                "printf 'source_files\\t12\\n'\n",
            )
            _, record = run(root)
            self.assertEqual(record["observed_stage"], "Production")
            source = next(
                row
                for row in record["evidence"]
                if row["supports_stage"] == "Production"
                and row["artifact"] == "10+ source files under the code root"
            )
            self.assertTrue(source["exists"])
            self.assertEqual(source["count"], 12)

    def test_failing_helper_falls_back_to_direct_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, ".claude/scripts/project-state.sh", "#!/usr/bin/env bash\nexit 1\n")
            write(root, "design/gdd/game-concept.md", "# Concept\n")
            result, record = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(record["observed_stage"], "Systems Design")

    def test_write_saves_the_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = write(root, "project.yaml", "project:\n  stage: Concept\n")
            before = project.read_bytes()

            # Without --write the record is printed only.
            result, record = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((root / RECORD).exists())
            self.assertEqual(record["stage"], "Concept")

            result, _ = run(root, "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            path = root / RECORD
            self.assertTrue(path.is_file())
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["stage"], "Concept")
            self.assertEqual(saved["configured"]["stage"], "Concept")
            self.assertEqual(saved["configured"]["source"], "project.yaml")
            self.assertTrue(saved["configured"]["agrees"])
            self.assertEqual(saved["next_stage"], "Systems Design")
            # It only ever records: project.yaml is not rewritten.
            self.assertEqual(project.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
