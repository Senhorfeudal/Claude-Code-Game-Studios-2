"""Story file checker for /create-stories Phase 7.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_file_check.py -v
"""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-file-check.py"

PROJECT = """engine:
  name: Godot
  code_root: src
  test_root: tests
"""

BASE = {
    "status": "Ready",
    "type": "Logic",
    "estimate": "M",
    "manifest": "2026-12-01",
    "gdd": "design/gdd/combat.md",
    "requirement": "TR-combat-001",
    "adr": "ADR-0001: Hitbox resolution",
    "adr_version": "2026-11-20",
    "engine": "Godot 4.3",
    "risk": "LOW",
    "criteria": "- [ ] the hitbox resolves on contact\n- [ ] damage applies once per hit",
    "test_evidence": (
        "**Story Type**: Logic\n"
        "**Required evidence**:\n"
        "- `tests/unit/combat/hitbox_test.gd`\n"
    ),
    "dependencies": "- Depends on: None\n- Unlocks: None",
    "files": "- `src/combat/hitbox.gd`\n- `tests/unit/combat/hitbox_test.gd`",
}

STORY = """# Story 001: Hitbox resolution

> **Epic**: combat
> **Status**: {status}
> **Layer**: Core
> **Type**: {type}
> **Estimate**: {estimate}
> **Manifest Version**: {manifest}

## Context

**GDD**: `{gdd}`
**Requirement**: `{requirement}`

**ADR Governing Implementation**: {adr}
**ADR Decision Summary**: Resolve a hit on the first overlapping frame.
**ADR Version**: {adr_version}

**Engine**: {engine} | **Risk**: {risk}
**Engine Notes**: none

**Control Manifest Rules (this layer)**:
- Required: one hit per contact
- Forbidden: none
- Guardrail: none

---

## Acceptance Criteria

{criteria}

---

## Implementation Notes

Resolve the hitbox before applying damage.

## Out of Scope

- Story 002: damage numbers

## Files

{files}

---

## QA Test Cases

*N/A - no qa-lead specs at this tier; implement against the Acceptance Criteria above*

---

## Test Evidence

{test_evidence}

**Status**: [ ] Not yet created

---

## Dependencies

{dependencies}
"""


def story_text(**overrides) -> str:
    values = dict(BASE)
    values.update(overrides)
    return STORY.format(**values)


def drop_section(text: str, name: str) -> str:
    return re.sub(rf"## {re.escape(name)}.*?(?=\n## |\Z)", "", text, flags=re.DOTALL)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def setup(
    root: Path,
    text: str,
    adr_status: str = "Accepted",
    project: str = PROJECT,
) -> Path:
    write(root, "project.yaml", project)
    write(
        root,
        "docs/architecture/adr-0001-hitbox.md",
        f"# ADR-0001: Hitbox\n\n## Status\n\n{adr_status}\n",
    )
    return write(root, "production/epics/combat/story-001-hitbox.md", text)


def run(root: Path, story: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--story", str(story), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def checks(result: subprocess.CompletedProcess) -> set[str]:
    data = json.loads(result.stdout)
    return {problem["check"] for problem in data["problems"]}


class StoryFileCheckTests(unittest.TestCase):
    def test_clean_story_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, story_text())
            result = run(root, story, "--strict", "--json")
            self.assertEqual(result.returncode, 0, result.stdout)
            data = json.loads(result.stdout)
            self.assertEqual(data["problems"], [])
            self.assertEqual(data["type"], "Logic")
            self.assertEqual(data["status"], "Ready")
            self.assertEqual(data["criteria"], 2)

    def test_ready_story_with_proposed_adr_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, story_text(), adr_status="Proposed")
            result = run(root, story, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            self.assertIn("adr-not-accepted", checks(result))

            story.write_text(
                story_text(status="Blocked — BLOCKED: ADR-0001 is Proposed"),
                encoding="utf-8",
            )
            result = run(root, story, "--strict", "--json")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertNotIn("adr-not-accepted", checks(result))

    def test_placeholder_is_flagged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, story_text(requirement="TR-[system]-NNN"))
            result = run(root, story, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            self.assertIn("header-placeholder", checks(result))

    def test_acceptance_criteria_count_out_of_range(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, story_text(criteria="- [ ] only one criterion"))
            result = run(root, story, "--json")
            self.assertIn("ac-count", checks(result))

    def test_missing_test_evidence_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, drop_section(story_text(), "Test Evidence"))
            result = run(root, story, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            self.assertIn("test-evidence-missing", checks(result))

    def test_files_outside_engine_roots(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, story_text(files="- `Assets/scripts/hitbox.cs`"))
            result = run(root, story, "--json")
            self.assertIn("files-root", checks(result))

    def test_src_path_is_a_guess_without_an_engine(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story = setup(root, story_text(), project="schema_version: 1\n")
            result = run(root, story, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            self.assertIn("files-guess", checks(result))


if __name__ == "__main__":
    unittest.main()
