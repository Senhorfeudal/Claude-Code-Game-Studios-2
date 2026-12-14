"""Control manifest contract check for /create-control-manifest.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_manifest_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/manifest-check.py"

BASE = """# Control Manifest

> **Engine**: Godot 4.7
> **Last Updated**: 2026-12-14
> **Manifest Version**: 2026-12-14
> **ADRs Covered**: ADR-0001
> **Status**: Active

## Foundation Layer Rules

### Required Patterns
- **Load scenes through SceneRouter** — source: ADR-0001

### Forbidden Approaches
- **Never block the main thread** — source: technical-preferences.md

### Performance Guardrails
- **Frame budget**: max 16ms/frame — source: performance.frame_budget_ms

## Core Layer Rules

### Required Patterns
- **Pool bullets** — source: ADR-0001

## Feature Layer Rules

### Required Patterns
- **Feature flags default off** — source: technical-preferences.md

## Presentation Layer Rules

### Required Patterns
- **Cache node references** — source: docs/engine-reference/godot/current-best-practices.md

## Global Rules (All Layers)

### Naming Conventions
| Element | Convention | Example | Source |
|---------|-----------|---------|--------|
| Classes | PascalCase | PlayerController | naming.classes in project.yaml |

### Performance Budgets
| Target | Value | Source |
|--------|-------|--------|
| Frame budget | 16ms | performance.frame_budget_ms |

### Approved Libraries / Addons
- No libraries approved yet.

### Forbidden APIs (Godot 4.7)
- `TileMap` — deprecated since 4.3
- Source: `docs/engine-reference/godot/deprecated-apis.md`

### Cross-Cutting Constraints
- Every write goes through the save service — source: ADR-0001
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(root: Path) -> None:
    write(root, "docs/architecture/adr-0001-router.md", "# ADR-0001\n\n## Status\nAccepted\n")
    write(root, "docs/architecture/adr-0002-loop.md", "# ADR-0002\n\n## Status\nProposed\n")
    write(
        root,
        "docs/engine-reference/godot/deprecated-apis.md",
        "# Godot — Deprecated APIs\n\n"
        "| Deprecated | Use Instead |\n"
        "|---|---|\n"
        "| `TileMap` | `TileMapLayer` |\n",
    )


def manifest(root: Path, text: str = BASE) -> Path:
    return write(root, "docs/architecture/control-manifest.md", text)


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class ManifestCheckTests(unittest.TestCase):
    def test_rule_without_source_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            manifest(root, BASE.replace("- **Pool bullets** — source: ADR-0001", "- **Pool bullets**"))
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("rule-source", result.stdout)
            self.assertIn("control-manifest.md:", result.stdout)

    def test_rule_from_proposed_adr_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            manifest(
                root,
                BASE.replace("- **Pool bullets** — source: ADR-0001", "- **Pool bullets** — source: ADR-0002"),
            )
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("adr-not-accepted", result.stdout)
            self.assertIn("ADR-0002", result.stdout)

    def test_unequal_version_dates_are_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            manifest(
                root,
                BASE.replace("> **Manifest Version**: 2026-12-14", "> **Manifest Version**: 2026-11-01"),
            )
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("version-dates", result.stdout)

    def test_placeholder_left_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            manifest(
                root,
                BASE.replace(
                    "- **Feature flags default off**",
                    "- **[rule]** — source: ADR-0001",
                ),
            )
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("placeholder", result.stdout)
            self.assertIn("[rule]", result.stdout)

    def test_forbidden_api_absent_from_engine_reference_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            manifest(
                root,
                BASE.replace(
                    "- `TileMap` — deprecated since 4.3",
                    "- `NotARealApi` — deprecated since 9.9",
                ),
            )
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0)
            data = json.loads(result.stdout)
            self.assertEqual(data["counts"]["error"], 0)
            self.assertGreaterEqual(data["counts"]["warning"], 1)
            checks = {problem["check"] for problem in data["problems"]}
            self.assertIn("forbidden-api", checks)

            strict = run(root, "--strict")
            self.assertEqual(strict.returncode, 0)
            self.assertIn("WARNING", strict.stdout)
            self.assertIn("NotARealApi", strict.stdout)

    def test_clean_manifest_has_no_problems(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            manifest(root)
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("0 error", result.stdout)
            self.assertIn("0 warning", result.stdout)


if __name__ == "__main__":
    unittest.main()
