"""Behaviour of .claude/scripts/code-smells.py.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_code_smells.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".claude/scripts/code-smells.py"

LONG_FUNCTION = "def long_one():\n    \"\"\"Doc.\"\"\"\n" + "    pass\n" * 42
BRANCHY = "def branchy(x):\n    \"\"\"Doc.\"\"\"\n" + "    if x:\n        pass\n" * 11 + "    return 0\n"
MAGIC = "def damage(base):\n    \"\"\"Doc.\"\"\"\n    return base * 3\n"


class CodeSmellsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), *args],
            capture_output=True, text=True, timeout=30,
        )

    def rows(self, *args: str) -> list[dict]:
        result = self.run_script("--json", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout or "[]")

    def checks(self, rows: list[dict]) -> list[str]:
        return [row["check"] for row in rows]

    def test_long_function(self):
        self.write("src/game.py", LONG_FUNCTION)
        result = self.run_script("src/game.py")
        self.assertIn("[long-function]", result.stdout)
        self.assertIn("long-function", self.checks(self.rows("src/game.py")))

    def test_high_complexity(self):
        self.write("src/game.py", BRANCHY)
        rows = self.rows("src/game.py")
        complexity = [row for row in rows if row["check"] == "complexity"]
        self.assertTrue(complexity, rows)
        self.assertIn("cyclomatic complexity 12", complexity[0]["message"])

    def test_missing_docstring_only_on_public_definitions(self):
        self.write(
            "src/game.py",
            "def public_missing():\n    return 1\n\n\n"
            "def _private_missing():\n    return 1\n\n\n"
            "class PublicMissing:\n    pass\n",
        )
        rows = [row for row in self.rows("src/game.py") if row["check"] == "missing-docstring"]
        messages = " ".join(row["message"] for row in rows)
        self.assertIn("public_missing", messages)
        self.assertIn("PublicMissing", messages)
        self.assertNotIn("_private_missing", messages)

    def test_todo_comment_with_line(self):
        self.write(
            "src/game.py",
            "def todo():\n    \"\"\"Doc.\"\"\"\n"
            "    value = 1  # TODO: replace with config\n"
            "    text = '# FIXME not a comment'\n"
            "    return value, text\n",
        )
        rows = [row for row in self.rows("src/game.py") if row["check"] == "todo"]
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["line"], 3)
        self.assertIn("TODO", rows[0]["message"])

    def test_magic_number_skips_data_config_and_tests(self):
        self.write("src/gameplay/combat.py", MAGIC)
        self.write("data/tuning.py", MAGIC)
        self.write("config/settings.py", MAGIC)
        self.write("tests/test_combat.py", MAGIC)
        rows = self.rows("src", "data", "config", "tests")
        magic = [row for row in rows if row["check"] == "magic-number"]
        self.assertEqual([row["file"] for row in magic], ["src/gameplay/combat.py"], magic)
        self.assertIn("magic number 3", magic[0]["message"])

    def test_clean_file_has_no_rows_and_passes_strict(self):
        self.write(
            "src/clean.py",
            "\"\"\"Clean module.\"\"\"\n\n\n"
            "def add(left, right):\n    \"\"\"Return the sum.\"\"\"\n    return left + right\n\n\n"
            "class Counter:\n    \"\"\"A small counter.\"\"\"\n\n"
            "    def __init__(self):\n        self.total = 0\n",
        )
        result = self.run_script("--strict", "src/clean.py")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Summary: no findings", result.stdout)
        self.assertEqual(self.rows("src/clean.py"), [])

    def test_strict_exits_one_on_findings(self):
        self.write("src/game.py", LONG_FUNCTION)
        result = self.run_script("--strict", "src/game.py")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Summary:", result.stdout)


if __name__ == "__main__":
    unittest.main()
