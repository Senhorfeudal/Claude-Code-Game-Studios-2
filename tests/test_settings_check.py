"""Consistency checker for /project-settings.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_settings_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/settings-check.py"

CLEAN_PROJECT = """\
schema_version: 1
modes:
  rigor: minimal
  automation: guided
engine:
  name: Godot
project:
  stage: Concept
"""

CLEAN_LOCAL = """\
testing:
  strict:
    logic: true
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


def rows_of(result: subprocess.CompletedProcess) -> list[dict]:
    return json.loads(result.stdout)["rows"]


class SettingsCheckTests(unittest.TestCase):
    def pair(self, root: Path, project: str, local: str = "") -> None:
        write(root, "project.yaml", project)
        if local:
            write(root, "project.local.yaml", local)

    def test_clean_pair(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(root, CLEAN_PROJECT, CLEAN_LOCAL)
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(rows_of(result), [])
            text = run(root)
            self.assertIn("settings-check: clean", text.stdout)

    def test_unknown_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(root, "modes:\n  rigor: minimal\n  mystery: 1\n")
            rows = rows_of(run(root, "--json"))
            self.assertEqual(len(rows), 1, rows)
            self.assertEqual(rows[0]["level"], "ERROR")
            self.assertEqual(rows[0]["key"], "modes.mystery")
            self.assertEqual(rows[0]["file"], "project.yaml")
            self.assertEqual(rows[0]["line"], 3)
            self.assertIn("unknown key", rows[0]["message"])
            # --strict is what turns an ERROR into a non-zero exit.
            self.assertEqual(run(root).returncode, 0)
            self.assertEqual(run(root, "--strict").returncode, 1)

    def test_invalid_enum(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(root, "modes:\n  automation: chaos\n")
            rows = rows_of(run(root, "--json"))
            self.assertEqual(len(rows), 1, rows)
            self.assertEqual(rows[0]["level"], "ERROR")
            self.assertIn("invalid value 'chaos'", rows[0]["message"])
            self.assertIn("collaborative", rows[0]["message"])

    def test_pinned_knob_seeded(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(root, "modes:\n  review_mode: lean\n")
            rows = rows_of(run(root, "--json", "--strict"))
            self.assertEqual(len(rows), 1, rows)
            self.assertEqual(rows[0]["level"], "ERROR")
            self.assertEqual(rows[0]["key"], "modes.review_mode")
            self.assertIn("must not be seeded in project.yaml", rows[0]["message"])
            self.assertIn("shadows the rigor expansion", rows[0]["message"])

    def test_local_override_is_info(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(root, "modes:\n  automation: guided\n", "modes:\n  automation: autonomous\n")
            result = run(root, "--json", "--strict")
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = rows_of(result)
            self.assertEqual(len(rows), 1, rows)
            self.assertEqual(rows[0]["level"], "INFO")
            self.assertEqual(rows[0]["file"], "project.local.yaml")
            self.assertEqual(rows[0]["line"], 2)
            self.assertIn('"autonomous"', rows[0]["message"])
            self.assertIn('"guided"', rows[0]["message"])
            self.assertIn("project.yaml:2", rows[0]["message"])

    def test_non_whitelisted_local_key_warns(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(root, CLEAN_PROJECT, "qa:\n  level: full\n")
            result = run(root, "--json", "--strict")
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = rows_of(result)
            self.assertEqual(len(rows), 1, rows)
            self.assertEqual(rows[0]["level"], "WARNING")
            self.assertEqual(rows[0]["key"], "qa.level")
            self.assertIn("ignored by resolution", rows[0]["message"])

    def test_duplicate_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.pair(
                root,
                "modes:\n  automation: guided\nmodes:\n  automation: autonomous\n",
            )
            rows = rows_of(run(root, "--json"))
            duplicates = [row for row in rows if "duplicate key" in row["message"]]
            self.assertTrue(duplicates)
            automation = [row for row in duplicates if row["key"] == "modes.automation"]
            self.assertEqual(len(automation), 1, duplicates)
            self.assertEqual(automation[0]["level"], "ERROR")
            self.assertIn("lines 2, 4", automation[0]["message"])


if __name__ == "__main__":
    unittest.main()
