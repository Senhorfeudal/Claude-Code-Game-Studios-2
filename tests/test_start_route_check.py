"""Route check for /start Phase 3: the tree against the intake record.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_start_route_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/start-route-check.py"
RECORD = "production/session-state/intake.json"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def write(root: Path, name: str, text: str = "") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def record(root: Path, **fields) -> None:
    payload = {"answers": [], "files_written": [], "history": []}
    payload.update(fields)
    write(root, RECORD, json.dumps(payload))


def data(root: Path) -> dict:
    result = run(root, "--json")
    return json.loads(result.stdout or "{}")


class StartRouteCheckTests(unittest.TestCase):
    def test_no_brief_routes_to_brainstorm(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: web\n")
            result = data(root)
            self.assertEqual(result["derived"]["entry"], "brainstorm")
            self.assertEqual(result["derived"]["route"][0], "brainstorm")
            self.assertEqual(result["verdict"], "NO RECORD")

    def test_code_present_routes_to_reverse_document(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for number in range(10):
                write(root, f"src/unit{number}.js", "// game\n")
            result = data(root)
            self.assertEqual(result["signals"]["source_files"], 10)
            self.assertEqual(result["derived"]["entry"], "reverse-document")
            self.assertEqual(result["derived"]["route"][0], "reverse-document")

    def test_stories_present_routes_to_dev_story(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: web\n")
            write(root, "design/game-brief.md", "# Brief\n")
            write(root, "production/epics/core/story-001.md", "# Story\n")
            result = data(root)
            self.assertEqual(result["derived"]["entry"], "dev-story")
            self.assertEqual(result["derived"]["route"], ["dev-story"])

    def test_recorded_route_mismatches_the_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: web\n")
            write(root, "design/game-brief.md", "# Brief\n")
            record(root, path="minimal", stage="Production", engine="web", project_kind="game")
            result = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("MISMATCH", result.stdout)
            self.assertIn("first divergent step 1", result.stdout)
            self.assertIn("derived /create-stories", result.stdout)
            self.assertIn("recorded /dev-story", result.stdout)
            payload = data(root)
            self.assertEqual(payload["verdict"], "MISMATCH")
            self.assertEqual(payload["divergence"]["derived"], "create-stories")
            self.assertEqual(payload["divergence"]["recorded"], "dev-story")

    def test_matching_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: web\n")
            write(root, "design/game-brief.md", "# Brief\n")
            record(root, path="minimal", stage="Systems Design", engine="web", project_kind="game")
            result = run(root)
            self.assertIn("MATCH", result.stdout)
            self.assertEqual(data(root)["verdict"], "MATCH")

    def test_project_state_output_is_used(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                ".claude/scripts/project-state.sh",
                "#!/usr/bin/env bash\n"
                "printf 'engine\\tweb\\tproject.yaml\\n'\n"
                "printf 'code_root\\tsrc\\tproject.yaml\\n'\n"
                "printf 'source_files\\t12\\tsrc\\n'\n"
                "printf 'concept\\t-\\tabsent\\n'\n"
                "printf 'story\\t0\\tproduction/epics\\n'\n",
            )
            result = data(root)
            self.assertEqual(result["signals"]["source_files"], "12")
            self.assertEqual(result["derived"]["entry"], "reverse-document")

    def test_json_reports_both_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: web\n")
            write(root, "design/game-brief.md", "# Brief\n")
            record(root, path="minimal", stage="Concept", engine="web", project_kind="game")
            result = data(root)
            self.assertEqual(result["derived"]["route"], ["create-stories", "dev-story"])
            self.assertEqual(result["recorded"]["route"], ["brainstorm", "create-stories", "dev-story"])
            self.assertEqual(result["verdict"], "MISMATCH")


if __name__ == "__main__":
    unittest.main()
