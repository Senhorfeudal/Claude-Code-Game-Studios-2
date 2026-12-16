"""Checker for onboarding documents produced by /onboard.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_onboard_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/onboard-check.py"
TODAY = date.today().isoformat()

CLEAN = f"""# Onboarding: programmer

Date: {TODAY}

## Project Summary

Read `AGENTS.md` and `CLAUDE.md` first.

## Your Role

You own gameplay code.

### Read

- [x] EXISTS `AGENTS.md`
- [ ] MISSING `design/gdd/systems-index.md`

### Run

- [x] AVAILABLE `/dev-story` (skill `dev-story`)
- [ ] NOT FOUND `/story-readiness` (skill `story-readiness`)

### Know

- [x] REGISTERED `qa-tester` (`.claude/agents/qa-tester.md`)

## Project Architecture

### Key Directories

- `docs/architecture`
- `src`

### Key Files

- `README.md`

## Commands

Run `python3 -m unittest`.

## Questions to Ask

- Where is `design/gdd/systems-index.md`?
- Is `/story-readiness` installed?
- Who owns `qa-tester`?

## First Tasks

1. Read `README.md`.
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, doc: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--doc", str(doc), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(root: Path, doc: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(root, doc, "--json", *args)
    return result, json.loads(result.stdout or "{}")


class OnboardCheckTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        write(root, "AGENTS.md", "# Agents\n")
        write(root, "CLAUDE.md", "# Project\n")
        write(root, "README.md", "# Readme\n")
        (root / "docs/architecture").mkdir(parents=True)
        (root / "src").mkdir()
        write(root, ".claude/skills/dev-story/SKILL.md", "---\nname: dev-story\n---\n")
        write(root, ".claude/agents/qa-tester.md", "---\nname: qa-tester\n---\n")

    def document(self, root: Path, text: str) -> Path:
        return write(root, "onboard-programmer.md", text)

    def test_clean_document_has_no_findings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            doc = self.document(root, CLEAN)
            result, data = run_json(root, doc, "--strict")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["findings"], [])
            self.assertEqual(data["summary"]["errors"], 0)
            self.assertEqual(data["summary"]["warnings"], 0)

    def test_missing_section_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            text = CLEAN.replace("## Commands\n\nRun `python3 -m unittest`.\n\n", "")
            doc = self.document(root, text)
            _, data = run_json(root, doc)
            sections = [item for item in data["findings"] if item["check"] == "section"]
            self.assertEqual(len(sections), 1)
            self.assertIn("how to run", sections[0]["message"])
            self.assertEqual(run(root, doc, "--strict").returncode, 1)
            self.assertEqual(run(root, doc).returncode, 0)

    def test_missing_referenced_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            line = "Read `AGENTS.md` and `docs/ghost.md` first."
            text = CLEAN.replace("Read `AGENTS.md` and `CLAUDE.md` first.", line)
            doc = self.document(root, text)
            result, data = run_json(root, doc, "--strict")
            self.assertEqual(result.returncode, 1)
            paths = [item for item in data["findings"] if item["check"] == "path"]
            self.assertEqual(len(paths), 1)
            self.assertIn("docs/ghost.md", paths[0]["message"])
            self.assertEqual(paths[0]["line"], text.splitlines().index(line) + 1)

            rows = run(root, doc).stdout
            self.assertRegex(rows, r"ERROR\s+\d+\s+path does not exist")

    def test_missing_recommended_skill(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            text = CLEAN.replace(
                "- [x] AVAILABLE `/dev-story` (skill `dev-story`)",
                "- [x] AVAILABLE `/dev-story` (skill `dev-story`)\n- [x] AVAILABLE `/ghost-skill`",
            )
            doc = self.document(root, text)
            result, data = run_json(root, doc, "--strict")
            self.assertEqual(result.returncode, 1)
            skills = [item for item in data["findings"] if item["check"] == "skill"]
            self.assertEqual(len(skills), 1)
            self.assertIn("/ghost-skill", skills[0]["message"])

    def test_dropped_not_found_item(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            text = CLEAN.replace("- Is `/story-readiness` installed?\n", "")
            doc = self.document(root, text)
            result, data = run_json(root, doc, "--strict")
            self.assertEqual(result.returncode, 1)
            dropped = [item for item in data["findings"] if item["check"] == "not-found"]
            self.assertEqual(len(dropped), 1)
            self.assertIn("/story-readiness", dropped[0]["message"])

    def test_leftover_placeholder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            text = CLEAN.replace("You own gameplay code.", "You own gameplay code for [role].")
            doc = self.document(root, text)
            result, data = run_json(root, doc, "--strict")
            self.assertEqual(result.returncode, 1)
            placeholders = [item for item in data["findings"] if item["check"] == "placeholder"]
            self.assertEqual(len(placeholders), 1)
            self.assertIn("[role]", placeholders[0]["message"])

    def test_stale_date_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            text = CLEAN.replace(f"Date: {TODAY}", "Date: 2020-01-01")
            doc = self.document(root, text)
            result, data = run_json(root, doc, "--strict")
            self.assertEqual(result.returncode, 0, "warnings never block")
            dates = [item for item in data["findings"] if item["check"] == "date"]
            self.assertEqual(len(dates), 1)
            self.assertEqual(dates[0]["severity"], "WARNING")
            self.assertIn("2020-01-01", dates[0]["message"])


if __name__ == "__main__":
    unittest.main()
