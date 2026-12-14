"""Control manifest consumers for /create-control-manifest.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_manifest_consumers.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/manifest-consumers.py"

MANIFEST = """# Control Manifest

> **Engine**: Godot 4.7
> **Last Updated**: 2026-12-14
> **Manifest Version**: 2026-12-14
> **ADRs Covered**: ADR-0001

## Foundation Layer Rules

### Required Patterns
- **Load scenes through SceneRouter** — source: ADR-0001

### Forbidden Approaches
- **Never block the main thread** — source: ADR-0001
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def manifest(root: Path) -> Path:
    return write(root, "docs/architecture/control-manifest.md", MANIFEST)


def story(
    root: Path,
    name: str,
    version: str | None = "2026-12-14",
    required: str = "Load scenes through SceneRouter",
    forbidden: str = "Never block the main thread",
) -> Path:
    lines = [f"# Story {name}", "", "> **Status**: Ready"]
    if version is not None:
        lines.append(f"> **Manifest Version**: {version}")
    lines += [
        "",
        "## Context",
        "",
        "**Control Manifest Rules (this layer)**:",
        f"- Required: {required}",
        f"- Forbidden: {forbidden}",
        "",
        "---",
    ]
    return write(root, f"production/epics/core/story-{name}.md", "\n".join(lines))


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class ManifestConsumersTests(unittest.TestCase):
    def test_stale_story_version_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            story(root, "001", version="2026-11-01")
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["counts"]["stale"], 1)
            self.assertEqual(data["counts"]["error"], 0)
            self.assertGreaterEqual(data["counts"]["warning"], 1)
            self.assertEqual(data["artifacts"][0]["state"], "stale")

    def test_removed_rule_cited_by_story_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            story(root, "002", required="Use the legacy event bus")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("removed-rule", result.stdout)
            self.assertIn("Use the legacy event bus", result.stdout)

    def test_current_story_has_no_problems(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            story(root, "003")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("current 1", result.stdout)
            self.assertNotIn("ERROR", result.stdout)
            self.assertNotIn("WARNING", result.stdout)

    def test_story_without_manifest_version_is_absent_info(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest(root)
            story(root, "004", version=None)
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["counts"]["absent"], 1)
            self.assertEqual(data["counts"]["error"], 0)
            self.assertGreaterEqual(data["counts"]["info"], 1)
            self.assertEqual(data["artifacts"][0]["state"], "absent")

            strict = run(root, "--strict")
            self.assertEqual(strict.returncode, 0, strict.stdout)


if __name__ == "__main__":
    unittest.main()
