"""Read-only settings explorer for /project-settings.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_settings_show.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/settings-show.py"

PROJECT_YAML = """\
# fixture project config
modes:
  review_mode: lean
  rigor: standard
features:
  read_guard: off
engine:
  name: Godot
"""

PROJECT_LOCAL_YAML = """\
modes:
  review_mode: full
performance:
  enforce: block
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class SettingsShowTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        write(root, "project.yaml", PROJECT_YAML)

    def test_key_from_project_yaml(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = run(root, "--key", "modes.rigor")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("modes.rigor", result.stdout)
            self.assertIn("standard", result.stdout)
            self.assertIn("project.yaml:4", result.stdout)
            # The documented default is still shown as a shadowed candidate.
            self.assertIn("default=minimal", result.stdout)

    def test_local_override_shows_the_shadowed_value(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            write(root, "project.local.yaml", PROJECT_LOCAL_YAML)
            result = run(root, "--key", "modes.review_mode")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("project.local.yaml:2", result.stdout)
            self.assertIn("project.yaml:3=lean", result.stdout)

    def test_default_only_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = run(root, "--key", "features.read_guard_kb", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["value"], "40")
            self.assertEqual(data["source"], "default")
            self.assertEqual(data["location"], "default")
            self.assertEqual(data["default"], "40")
            self.assertEqual(data["shadowed"], [])

    def test_all_groups_by_section_and_marks_the_winner(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            write(root, "project.local.yaml", PROJECT_LOCAL_YAML)
            result = run(root, "--all")
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.splitlines()
            self.assertIn("modes:", lines)
            self.assertIn("features:", lines)
            self.assertIn("engine:", lines)
            self.assertLess(lines.index("modes:"), lines.index("features:"))
            self.assertLess(lines.index("features:"), lines.index("engine:"))

            review = next(line for line in lines if "review_mode:" in line)
            self.assertIn("* project.local.yaml:2", review)
            self.assertIn("shadows project.yaml:3=lean", review)

            read_kb = next(line for line in lines if "read_guard_kb:" in line)
            self.assertIn("40", read_kb)
            self.assertIn("* default", read_kb)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            write(root, "project.local.yaml", PROJECT_LOCAL_YAML)

            data = json.loads(run(root, "--key", "modes.review_mode", "--json").stdout)
            self.assertEqual(data["key"], "modes.review_mode")
            self.assertEqual(data["value"], "full")
            self.assertEqual(data["source"], "project.local.yaml")
            self.assertEqual(data["location"], "project.local.yaml:2")
            self.assertIsNone(data["default"])
            self.assertIn("project.yaml:3", [item["location"] for item in data["shadowed"]])

            everything = json.loads(run(root, "--all", "--json").stdout)
            self.assertIn("modes", everything["sections"])
            self.assertIn("performance", everything["sections"])
            keys = [setting["key"] for setting in everything["sections"]["modes"]]
            self.assertIn("modes.review_mode", keys)
            self.assertIn("modes.workflow", keys)  # fronted by rigor, no file entry

    def test_never_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            local = write(root, "project.local.yaml", PROJECT_LOCAL_YAML)
            before = ((root / "project.yaml").read_text(), local.read_text())
            run(root, "--all")
            run(root, "--key", "modes.review_mode")
            after = ((root / "project.yaml").read_text(), local.read_text())
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
