"""Guarded settings writer for /project-settings.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_settings_set.py -v
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/settings-set.py"

PROJECT_YAML = """\
# fixture project config
modes:
  rigor: minimal
  automation: guided
framework:
  version: 1.8.2
"""

CRLF_YAML = (
    "# keep me\r\n"
    "modes:\r\n"
    "  rigor: minimal\r\n"
    "  automation: guided  # inline\r\n"
    "\r\n"
    "framework:\r\n"
    "  version: 1.8.2\r\n"
)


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


class SettingsSetTests(unittest.TestCase):
    def fixture(self, root: Path) -> Path:
        return write(root, "project.yaml", PROJECT_YAML)

    def test_preview_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.fixture(root)
            before = project.read_bytes()
            result = run(root, "--key", "modes.automation", "--value", "autonomous")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(project.read_bytes(), before)
            self.assertIn("guided -> autonomous", result.stdout)
            self.assertIn("project.yaml:4", result.stdout)
            self.assertIn("-  automation: guided", result.stdout)
            self.assertIn("+  automation: autonomous", result.stdout)
            self.assertIn("preview only", result.stdout)

    def test_yes_writes_and_keeps_comments_and_crlf(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = write(root, "project.yaml", CRLF_YAML)
            result = run(
                root, "--key", "modes.automation", "--value", "autonomous", "--yes"
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            raw = project.read_bytes()
            self.assertIn(b"# keep me\r\n", raw)
            self.assertIn(b"automation: autonomous  # inline\r\n", raw)
            # Every line ending is still CRLF: no bare LF and no bare CR.
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
            self.assertNotIn(b"\r", raw.replace(b"\r\n", b""))
            text = raw.decode()
            self.assertLess(text.index("modes:"), text.index("framework:"))
            self.assertIn("written to project.yaml:4", result.stdout)

    def test_unchanged_value_is_not_written(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.fixture(root)
            before = project.read_bytes()
            result = run(
                root, "--key", "modes.automation", "--value", "guided", "--yes"
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(project.read_bytes(), before)
            self.assertIn("unchanged: nothing written", result.stdout)

    def test_unknown_key_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = run(root, "--key", "modes.unknown_knob", "--value", "x", "--yes")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unknown key", result.stderr)

    def test_invalid_enum_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.fixture(root)
            before = project.read_bytes()
            result = run(root, "--key", "modes.automation", "--value", "chaos", "--yes")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Invalid value 'chaos'", result.stderr)
            self.assertIn("Allowed:", result.stderr)
            self.assertEqual(project.read_bytes(), before)

    def test_pinned_knob_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = self.fixture(root)
            before = project.read_bytes()
            result = run(root, "--key", "modes.review_mode", "--value", "full", "--yes")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must not be seeded in project.yaml", result.stderr)
            flat = " ".join(result.stderr.split())
            self.assertIn("shadows the rigor expansion", flat)
            self.assertEqual(project.read_bytes(), before)

    def test_local_creates_the_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            local = root / "project.local.yaml"
            self.assertFalse(local.exists())
            result = run(
                root, "--local", "--key", "modes.automation", "--value", "autonomous", "--yes"
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(local.is_file())
            text = local.read_text(encoding="utf-8")
            self.assertIn("# project.local.yaml", text)
            self.assertIn("modes:", text)
            self.assertIn("  automation: autonomous", text)
            # The base file is untouched.
            self.assertIn("automation: guided", (root / "project.yaml").read_text())

    def test_local_refuses_a_project_wide_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result = run(root, "--local", "--key", "qa.level", "--value", "full", "--yes")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cannot be locally overridden", result.stderr)
            self.assertFalse((root / "project.local.yaml").exists())


if __name__ == "__main__":
    unittest.main()
