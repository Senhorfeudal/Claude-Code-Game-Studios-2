"""Gap-to-stage planner for /project-stage-detect.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_stage_path.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/stage-path.py"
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
        timeout=120,
    )
    return result, json.loads(result.stdout or "{}")


def missing_ids(result: dict) -> set[str]:
    return {entry["id"] for entry in result["missing"]}


def order(result: dict) -> dict[str, int]:
    return {entry["id"]: entry["order"] for entry in result["missing"]}


class StagePathTests(unittest.TestCase):
    def test_concept_project_plans_systems_design(self):
        # No --target: the target is auto-detected through stage-record.py.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "README.md", "# An idea\n")
            result, plan = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(plan["current_stage"], "Concept")
            self.assertEqual(plan["target"], "systems-design")
            self.assertEqual(plan["status"], "BLOCKED")
            self.assertTrue(plan["readiness"].startswith("BLOCKED by "))
            missing = {entry["id"]: entry for entry in plan["missing"]}
            self.assertIn("systems-index", missing)
            self.assertIn("gdds", missing)
            self.assertEqual(missing["systems-index"]["skill"], "/map-systems")
            self.assertFalse(missing["systems-index"]["exists"])
            self.assertEqual(missing["gdds"]["skill"], "/design-system")
            order_by_id = order(plan)
            self.assertLess(order_by_id["brief"], order_by_id["systems-index"])
            self.assertLess(order_by_id["systems-index"], order_by_id["gdds"])
            self.assertTrue(plan["path"][0].startswith("1. /brainstorm → "))
            # It observes only: auto-detection must not write the record.
            self.assertFalse((root / RECORD).exists())

    def test_missing_architecture_blocks_pre_production(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/game-concept.md", "# Concept\n")
            write(root, "project.yaml", 'engine:\n  name: "Godot"\n')
            write(root, "design/gdd/systems-index.md", "# Systems\n")
            _, plan = run(root, "--target", "pre-production")
            self.assertEqual(plan["current_stage"], "Pre-Production")
            self.assertEqual(plan["target"], "pre-production")
            missing = {entry["id"]: entry for entry in plan["missing"]}
            self.assertIn("architecture", missing)
            self.assertEqual(missing["architecture"]["skill"], "/create-architecture")
            order_by_id = order(plan)
            self.assertLess(order_by_id["gdds"], order_by_id["architecture"])
            self.assertLess(order_by_id["architecture"], order_by_id["control-manifest"])
            self.assertLess(order_by_id["control-manifest"], order_by_id["epics"])
            self.assertLess(order_by_id["epics"], order_by_id["stories"])

    def test_already_past_target_lists_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for number in range(10):
                write(root, f"src/unit-{number}.gd", "extends Node\n")
            _, plan = run(root, "--target", "systems-design")
            self.assertEqual(plan["current_stage"], "Production")
            self.assertEqual(plan["status"], "ALREADY PAST")
            self.assertEqual(plan["readiness"], "already past Production")
            self.assertEqual(plan["missing"], [])
            self.assertEqual(plan["path"], [])

    def test_ready_when_every_artifact_is_present(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/game-concept.md", "# Concept\n")
            write(root, "project.yaml", 'engine:\n  name: "Godot"\n')
            write(root, "design/art/art-bible.md", "# Art\n")
            write(root, "design/gdd/systems-index.md", "# Systems\n")
            write(root, "design/gdd/combat.md", "# Combat\n")
            write(root, "design/gdd/gdd-cross-review-1.md", "# Review\n")
            write(root, "docs/architecture/architecture.md", "# Architecture\n")
            for number in (1, 2, 3):
                write(root, f"docs/architecture/adr-{number:04d}.md", "# ADR\n")
            write(root, "docs/architecture/architecture-review-1.md", "# Review\n")
            write(root, "docs/architecture/control-manifest.md", "# Manifest\n")
            write(root, "design/accessibility-requirements.md", "# Accessibility\n")
            write(root, "design/ux/interaction-patterns.md", "# Patterns\n")
            write(root, ".github/workflows/tests.yml", "name: tests\n")
            for screen in ("main-menu", "hud", "pause"):
                write(root, f"design/ux/{screen}.md", "# Screen\n")
            write(root, "production/epics/core/EPIC.md", "# Epic\n")
            write(root, "production/epics/core/story-001.md", "# Story\n")
            write(root, "production/sprints/sprint-1.md", "# Sprint\n")
            _, plan = run(root, "--target", "pre-production")
            self.assertEqual(plan["status"], "READY")
            self.assertEqual(plan["readiness"], "READY")
            self.assertEqual(plan["missing"], [])

    def test_artifact_check_rows_decide_presence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                ".claude/scripts/artifact-check.sh",
                "#!/usr/bin/env bash\n"
                "echo 'STEP: map-systems required=true repeatable=false check=glob status=PRESENT count=1'\n",
            )
            # No systems-index.md on disk: the helper's row is what is trusted.
            _, plan = run(root, "--target", "systems-design")
            self.assertEqual(plan["source"], "artifact-check")
            self.assertNotIn("systems-index", missing_ids(plan))

    def test_record_next_stage_is_the_default_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, RECORD, json.dumps({"stage": "Concept", "next_stage": "Technical Setup"}))
            _, plan = run(root)
            self.assertEqual(plan["target"], "technical-setup")
            self.assertEqual(plan["current_stage"], "Concept")


if __name__ == "__main__":
    unittest.main()
