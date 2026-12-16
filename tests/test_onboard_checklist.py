"""Role-specific onboarding checklist for /onboard.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_onboard_checklist.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/onboard-checklist.py"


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


def run_json(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(root, *args, "--json")
    return result, json.loads(result.stdout or "{}")


class OnboardChecklistTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        """A programmer project where some items exist and some do not."""
        write(root, "AGENTS.md", "# Agents\n")
        write(root, ".claude/docs/coding-standards.md", "# Coding Standards\n")
        write(root, "tests/unit/combat_test.gd", "extends Node\n")
        write(root, ".claude/skills/dev-story/SKILL.md", "---\nname: dev-story\n---\n")
        write(root, ".claude/scripts/test-run.sh", "#!/bin/sh\nexit 0\n")
        write(root, ".claude/agents/lead-programmer.md", "---\nname: lead-programmer\n---\n")

    def test_programmer_role_marks_each_item(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result, data = run_json(root, "--role", "gameplay-programmer")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["role"], "programmer")
            self.assertFalse(data["fallback"])

            read = {item["path"]: item["status"] for item in data["read"]}
            self.assertEqual(read["AGENTS.md"], "EXISTS")
            self.assertEqual(read[".claude/docs/coding-standards.md"], "EXISTS")
            self.assertEqual(read["docs/architecture/control-manifest.md"], "MISSING")
            self.assertEqual(read["design/gdd/systems-index.md"], "MISSING")

            run_items = {item["label"]: item["status"] for item in data["run"]}
            self.assertEqual(run_items["/dev-story"], "AVAILABLE")
            self.assertEqual(run_items["/story-readiness"], "NOT FOUND")
            self.assertEqual(run_items["test runner"], "AVAILABLE")

            know = {item["agent"]: item["status"] for item in data["know"]}
            self.assertEqual(know["lead-programmer"], "REGISTERED")
            self.assertEqual(know["qa-tester"], "NOT FOUND")

            self.assertGreaterEqual(data["summary"]["read"]["missing"], 2)
            self.assertEqual(data["summary"]["not_found"], len(data["not_found"]))

    def test_markdown_names_every_not_found(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            markdown = run(root, "--role", "programmer").stdout
            for heading in ("## Read", "## Run", "## Know", "## Summary", "## NOT FOUND"):
                self.assertIn(heading, markdown)
            self.assertIn("MISSING `docs/architecture/control-manifest.md`", markdown)
            self.assertIn("NOT FOUND `/story-readiness`", markdown)
            self.assertIn("NOT FOUND `qa-tester`", markdown)
            self.assertIn("Summary:", markdown)

    def test_unknown_role_falls_back_to_general(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            _, data = run_json(root, "--role", "astronaut")
            self.assertEqual(data["role"], "general")
            self.assertTrue(data["fallback"])
            self.assertIn("astronaut", data["fallback_reason"])

            markdown = run(root, "--role", "astronaut").stdout
            self.assertIn("not in the role table", markdown)
            self.assertIn("using `general`", markdown)

    def test_known_role_aliases(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            for role, expected in (
                ("level designer", "designer"),
                ("qa-tester", "qa"),
                ("art-director", "artist"),
                ("narrative-director", "writer"),
                ("producer", "producer"),
            ):
                with self.subTest(role=role):
                    _, data = run_json(root, "--role", role)
                    self.assertEqual(data["role"], expected)
                    self.assertFalse(data["fallback"])

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["role"], "general")
            self.assertEqual(
                data["role_table"],
                ["programmer", "designer", "qa", "producer", "artist", "writer", "general"],
            )
            for key in ("read", "run", "know", "summary", "not_found"):
                self.assertIn(key, data)
            self.assertEqual(
                data["summary"]["total"],
                len(data["read"]) + len(data["run"]) + len(data["know"]),
            )
            self.assertEqual(data["summary"]["not_found"], len(data["not_found"]))


if __name__ == "__main__":
    unittest.main()
