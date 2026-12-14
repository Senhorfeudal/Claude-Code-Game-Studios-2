"""Rule-level impact analysis for /create-control-manifest.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_manifest_impact.py -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/manifest-impact.py"

MANIFEST = """# Control Manifest

> **Engine**: Godot 4.7
> **Last Updated**: {version}
> **Manifest Version**: {version}
> **ADRs Covered**: ADR-0001, ADR-0002

## Foundation Layer Rules

### Required Patterns
- **Load scenes through SceneRouter** — source: ADR-0001

### Forbidden Approaches
- **Never block the main thread** — source: ADR-0002
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def manifest(root: Path, version: str = "2026-12-14") -> Path:
    return write(root, "docs/architecture/control-manifest.md", MANIFEST.format(version=version))


def adr(root: Path, number: int, status: str = "Accepted") -> Path:
    return write(
        root,
        f"docs/architecture/adr-{number:04d}-fixture.md",
        f"# ADR-{number:04d}: Fixture\n\n## Status\n{status}\n\n"
        "## Engine Compatibility\n\n| Field | Value |\n|---|---|\n| **Layer** | Foundation |\n",
    )


def story(
    root: Path,
    name: str,
    version: str | None = "2026-12-14",
    rules: tuple[str, ...] = ("Load scenes through SceneRouter",),
) -> Path:
    lines = [f"# Story {name}", "", "> **Status**: Ready"]
    if version is not None:
        lines.append(f"> **Manifest Version**: {version}")
    lines += ["", "## Context", "", "**Control Manifest Rules (this layer)**:", ""]
    lines += [f"- Required: {rule}" for rule in rules]
    lines += ["", "---"]
    return write(root, f"production/epics/core/story-{name}.md", "\n".join(lines))


def git(root: Path, *args: str, env: dict | None = None) -> None:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(root, *args, "--json")
    return result, json.loads(result.stdout or "{}")


class ManifestImpactTests(unittest.TestCase):
    def test_story_citing_removed_rule_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            adr(root, 1)
            story(root, "002", rules=("Use the legacy event bus",))
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            errors = [row for row in data["rows"] if row["severity"] == "ERROR"]
            self.assertEqual(len(errors), 1)
            self.assertIn("Use the legacy event bus", errors[0]["rule"])
            self.assertEqual(errors[0]["action"], "update the story")
            self.assertIn("story-002.md", errors[0]["stories"][0])
            text = run(root).stdout
            self.assertIn("ERROR", text)

    def test_older_story_after_adr_change_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root, version="2025-12-01")
            adr_path = adr(root, 1)
            story(root, "001", version="2026-01-01")
            git(root, "init")
            git(root, "config", "user.email", "test@example.com")
            git(root, "config", "user.name", "Test")
            git(root, "add", str(adr_path.relative_to(root)))
            env = {
                **os.environ,
                "GIT_AUTHOR_DATE": "2026-06-01T12:00:00+0000",
                "GIT_COMMITTER_DATE": "2026-06-01T12:00:00+0000",
            }
            git(root, "commit", "-m", "adr: fixture", env=env)

            result, data = run_json(root, "--adr", "ADR-0001")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["rows"]), 1)
            row = data["rows"][0]
            self.assertEqual(row["severity"], "WARNING")
            self.assertEqual(row["action"], "re-read the rule")
            self.assertEqual(row["changed_stories"][0]["adr_date"], "2026-06-01")
            self.assertEqual(row["changed_stories"][0]["version"], "2026-01-01")
            self.assertIn("WARNING", run(root, "--adr", "ADR-0001").stdout)

    def test_unaffected_story_has_no_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            adr(root, 1)
            story(root, "003")
            result, data = run_json(root, "--adr", "ADR-0001")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["rows"]), 1)
            row = data["rows"][0]
            self.assertEqual(row["severity"], "")
            self.assertEqual(row["action"], "none")
            self.assertEqual(row["changed_stories"], [])
            self.assertEqual(row["older_stories"], [])

    def test_summary_lists_only_affected_rules_worst_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            adr(root, 1)
            story(root, "004", version="2026-01-01")
            story(root, "005", rules=("Use the legacy event bus",))
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            rules = [row["rule"] for row in data["rows"]]
            self.assertEqual(data["rows"][0]["severity"], "ERROR")
            self.assertIn("Load scenes through SceneRouter", rules)
            self.assertNotIn("Never block the main thread", rules)
            self.assertEqual(data["summary"]["error"], 1)
            self.assertEqual(data["summary"]["affected_stories"], 2)

    def test_rule_filter_keeps_unaffected_selected_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            adr(root, 1)
            story(root, "006")
            result, data = run_json(root, "--rule", "SceneRouter")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["rows"]), 1)
            self.assertEqual(data["rows"][0]["rule"], "Load scenes through SceneRouter")
            self.assertEqual(data["rows"][0]["action"], "none")


if __name__ == "__main__":
    unittest.main()
