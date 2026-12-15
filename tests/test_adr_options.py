"""ADR options matrix for /architecture-decision Step 4.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_options.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-options.py"

VERSION = """\
# Godot Engine — Version Reference

| Field | Value |
|-------|-------|
| **Engine Version** | Godot 4.7 |

## Post-Cutoff Version Timeline

| Version | Release | Risk Level | Key Theme |
|---------|---------|------------|-----------|
| 4.7 | Jun 2026 | HIGH | Big changes |
| 4.6 | Jan 2026 | MEDIUM | Some changes |
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
    )


class AdrOptionsTests(unittest.TestCase):
    def test_two_valid_options_scored(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n")
            write(root, "docs/engine-reference/godot/VERSION.md", VERSION)
            options = write(
                root,
                "options.json",
                json.dumps(
                    [
                        {
                            "option": "Event bus",
                            "pros": ["decoupled", "testable", "one owner"],
                            "cons": ["indirection"],
                            "effort": "M",
                        },
                        {
                            "option": "Polling",
                            "pros": ["simple"],
                            "cons": ["cost per frame", "coupling"],
                            "effort": "S",
                        },
                    ]
                ),
            )
            result = run(root, "--options", str(options))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Engine risk default: HIGH", result.stdout)
            self.assertIn("RECOMMENDED: Event bus", result.stdout)
            self.assertLess(result.stdout.index("| Event bus |"), result.stdout.index("| Polling |"))

            as_json = run(root, "--options", str(options), "--json")
            self.assertEqual(as_json.returncode, 0, as_json.stderr)
            data = json.loads(as_json.stdout)
            self.assertEqual(data["recommended"]["option"], "Event bus")
            self.assertEqual(data["options"][0]["score"], 5)
            self.assertEqual(data["options"][1]["score"], 4)

    def test_single_option_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            options = write(
                root,
                "options.json",
                json.dumps(
                    [{"option": "Event bus", "pros": ["decoupled"], "cons": ["indirection"]}]
                ),
            )
            result = run(root, "--options", str(options))
            self.assertEqual(result.returncode, 1)
            self.assertIn("one option is not a decision", result.stderr)

    def test_duplicate_name_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            options = write(
                root,
                "options.json",
                json.dumps(
                    [
                        {"option": "Event bus", "pros": ["decoupled"], "cons": ["indirection"]},
                        {"option": "event bus", "pros": ["simple"], "cons": ["coupling"]},
                    ]
                ),
            )
            result = run(root, "--options", str(options))
            self.assertEqual(result.returncode, 1)
            self.assertIn("duplicate option name", result.stderr)

    def test_option_missing_con_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            options = write(
                root,
                "options.json",
                json.dumps(
                    [
                        {"option": "Event bus", "pros": ["decoupled"], "cons": []},
                        {"option": "Polling", "pros": ["simple"], "cons": ["coupling"]},
                    ]
                ),
            )
            result = run(root, "--options", str(options))
            self.assertEqual(result.returncode, 1)
            self.assertIn("Event bus: has no con", result.stderr)

    def test_markdown_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            table = (
                "| Option | Pros | Cons | Engine risk | Effort |\n"
                "|--------|------|------|-------------|--------|\n"
                "| Event bus | decoupled; testable | indirection | LOW | M |\n"
                "| Polling | simple | slow; coupling | MEDIUM | S |\n"
            )
            result = run(root, "--options", "-", stdin=table)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RECOMMENDED: Event bus", result.stdout)
            self.assertIn("| Polling | MEDIUM | 2 |", result.stdout)


if __name__ == "__main__":
    unittest.main()
