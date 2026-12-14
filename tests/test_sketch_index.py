"""Index and validator for the architecture sketches.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_sketch_index.py -v
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/sketch-index.py"
SKETCHES = Path("docs/architecture/sketches")
REQUIRED = (
    "Context",
    "Module boundaries",
    "Interfaces (contracts)",
    "Data flow",
    "Dependency direction",
    "Risks",
    "Alternatives considered",
    "Decision",
)


def sketch_text(
    status="accepted",
    owner="lead-programmer",
    supersedes="none",
    superseded_by="none",
    sections=REQUIRED,
    title="system",
) -> str:
    lines = [
        f"# {title}",
        "",
        f"Status: {status}",
        f"Owner: {owner}",
        f"Supersedes: {supersedes}",
        f"Superseded by: {superseded_by}",
        "",
    ]
    for section in sections:
        lines.extend([f"## {section}", "", "Text.", ""])
    return "\n".join(lines)


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class SketchIndexTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def write(self, name: str, **kwargs) -> Path:
        path = self.root / SKETCHES / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sketch_text(**kwargs), encoding="utf-8")
        return path

    def age(self, path: Path, days: int) -> None:
        stamp = time.time() - days * 86400
        os.utime(path, (stamp, stamp))

    def test_valid_accepted_sketch_is_clean(self):
        self.write("combat")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("combat.md", result.stdout)
        self.assertIn("accepted", result.stdout)
        self.assertNotIn("ERROR", result.stdout)

    def test_superseded_without_successor_is_an_error(self):
        self.write("old-combat", status="superseded")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("superseded-no-successor", result.stdout)

    def test_cycle_is_an_error(self):
        self.write("a", status="superseded", superseded_by="b")
        self.write("b", status="superseded", superseded_by="a")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("cycle", result.stdout)
        self.assertIn("supersession cycle", result.stdout)

    def test_stale_proposed_is_a_warning_not_a_failure(self):
        path = self.write("idea", status="proposed")
        self.age(path, 40)
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("stale-proposed", result.stdout)
        self.assertIn("WARNING", result.stdout)

    def test_accepted_missing_required_section_is_an_error(self):
        self.write("combat", sections=[name for name in REQUIRED if name != "Decision"])
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("required-section", result.stdout)
        self.assertIn("Decision", result.stdout)

    def test_successor_that_does_not_exist_is_an_error(self):
        self.write("old-combat", status="superseded", superseded_by="ghost")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("successor-missing", result.stdout)
        self.assertIn("ghost", result.stdout)

    def test_status_placeholder_is_an_error(self):
        self.write("combat", status="proposed | accepted | superseded")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("status-placeholder", result.stdout)

    def test_missing_back_pointer_is_a_warning(self):
        self.write("old", supersedes="none")
        self.write("new", supersedes="old")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("back-pointer", result.stdout)
        self.assertIn("new supersedes old", result.stdout)

    def test_fix_order_accepted_then_ready_then_blocked(self):
        self.write("a")
        self.write("b", status="proposed")
        self.write("c", status="superseded", superseded_by="b")
        result = run(self.root)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("1. a.md (accepted)", result.stdout)
        self.assertIn("2. b.md (ready)", result.stdout)
        self.assertIn("3. c.md (blocked by b)", result.stdout)

    def test_json_reports_sketches_problems_and_order(self):
        self.write("combat")
        self.write("old-combat", status="superseded")
        result = run(self.root, "--json", "--strict")
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["counts"]["error"], 1)
        self.assertEqual([entry["name"] for entry in payload["sketches"]], ["combat", "old-combat"])
        old = payload["sketches"][1]
        self.assertEqual(old["status"], "superseded")
        self.assertEqual(
            [problem["check"] for problem in old["problems"]], ["superseded-no-successor"]
        )
        self.assertEqual(
            [item["sketch"] for item in payload["fix_order"]], ["combat.md", "old-combat.md"]
        )

    def test_readme_is_ignored(self):
        self.write("README", status="proposed | accepted | superseded")
        result = run(self.root, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("No sketches", result.stdout)


if __name__ == "__main__":
    unittest.main()
