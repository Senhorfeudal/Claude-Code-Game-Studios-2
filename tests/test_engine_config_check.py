"""Engine config checker for /setup-engine.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_engine_config_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/engine-config-check.py"

ENGINES_TSV = (
    "engine\tcode_root\ttest_root\tasset_root\trun\tbuild\ttest\tsmoke\n"
    "Godot\tsrc\ttests\tassets\t-\t-\t-\t-\n"
    "Unity\tAssets\tAssets/Tests\tAssets\t-\t-\t-\t-\n"
    "Unreal\tSource\tSource/<Module>/Private/Tests\tContent\t-\t-\t-\t-\n"
    "Web\tsrc\ttests\tassets\t-\t-\t-\t-\n"
)

VERSION_MD = (
    "# Godot Engine — Version Reference\n\n"
    "| Field | Value |\n"
    "|-------|-------|\n"
    "| **Engine Version** | Godot 4.7 |\n"
    "| **Risk Level** | HIGH |\n"
    "| **LLM Knowledge Cutoff** | May 2025 |\n\n"
    "## Post-Cutoff Version Timeline\n\n"
    "| Version | Release | Risk Level | Key Theme |\n"
    "|---------|---------|------------|-----------|\n"
    "| 4.6 | Jan 2026 | HIGH | Jolt default |\n"
    "| 4.7 | Jun 2026 | HIGH | AreaLight3D |\n"
)

DEPRECATED_MD = (
    "# Godot — Deprecated APIs\n\n"
    "## Methods & Properties\n\n"
    "| Deprecated | Use Instead | Since | Notes |\n"
    "|------------|-------------|-------|-------|\n"
    "| `yield()` | `await signal` | 4.6 | Coroutine syntax |\n"
    "| `OldImage()` | `NewImage()` | 4.7 | Renamed |\n"
)

PROJECT_YAML = (
    "project:\n"
    "  stage: Production\n\n"
    "engine:\n"
    "  name: Godot\n"
    "  version: 4.7\n\n"
    "specialists:\n"
    "  code: godot-gdscript-specialist\n"
    "  shader: godot-shader-specialist\n"
    "  ui: godot-specialist\n"
)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


def by_check(data: dict) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {}
    for check in data["checks"]:
        found.setdefault(check["check"], []).append(check)
    return found


class EngineConfigCheckTests(unittest.TestCase):
    def coherent(self, root: Path) -> None:
        write(root, "project.yaml", PROJECT_YAML)
        write(root, ".claude/engines/engines.tsv", ENGINES_TSV)
        write(root, "docs/engine-reference/godot/VERSION.md", VERSION_MD)
        write(root, "docs/engine-reference/godot/deprecated-apis.md", DEPRECATED_MD)
        write(
            root,
            ".claude/docs/technical-preferences.md",
            "# Technical Preferences\n\n## Engine & Language\n\n- **Engine**: Godot 4.7\n",
        )
        for agent in ("godot-gdscript-specialist", "godot-shader-specialist", "godot-specialist"):
            write(root, f".claude/agents/{agent}.md", f"# {agent}\n")
        write(
            root,
            "CLAUDE.md",
            "# Studio\n\n## Technology Stack\n\n- **Engine**: Godot 4.7\n- **Language**: GDScript\n",
        )

    def test_coherent_godot_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.coherent(root)
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(data["summary"]["error"], 0, result.stdout)
            self.assertEqual(data["summary"]["warning"], 0, result.stdout)
            checks = by_check(data)
            for name in ("engines-tsv", "version-reference", "deprecated-apis", "technical-preferences"):
                self.assertEqual(checks[name][0]["severity"], "pass", name)

    def test_version_md_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.coherent(root)
            write(
                root,
                "docs/engine-reference/godot/VERSION.md",
                VERSION_MD.replace("| **Engine Version** | Godot 4.7 |", "| **Engine Version** | Godot 4.6 |"),
            )
            result, data = run(root)
            row = by_check(data)["version-reference"][0]
            self.assertEqual(row["severity"], "error")
            self.assertIn("4.6", row["message"])
            self.assertIn("4.7", row["message"])
            self.assertRegex(row["where"], r"VERSION\.md:\d+$")
            self.assertEqual(result.returncode, 0)
            strict, _ = run(root, "--strict")
            self.assertEqual(strict.returncode, 1)

    def test_technical_preferences_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.coherent(root)
            write(
                root,
                ".claude/docs/technical-preferences.md",
                "# Technical Preferences\n\n## Engine & Language\n\n- **Engine**: Unity 6.3\n",
            )
            _, data = run(root)
            row = by_check(data)["technical-preferences"][0]
            self.assertEqual(row["severity"], "warning")
            self.assertIn("disagrees", row["message"])
            self.assertRegex(row["where"], r"technical-preferences\.md:\d+$")

    def test_wrong_engine_specialist(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.coherent(root)
            write(
                root,
                "project.yaml",
                PROJECT_YAML.replace("code: godot-gdscript-specialist", "code: unity-specialist"),
            )
            write(root, ".claude/agents/unity-specialist.md", "# Unity Specialist\n")
            _, data = run(root)
            row = by_check(data)["specialists.code"][0]
            self.assertEqual(row["severity"], "warning")
            self.assertIn("unity-specialist", row["message"])
            self.assertIn("pinned to Godot", row["message"])

    def test_engines_tsv_row_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.coherent(root)
            write(
                root,
                ".claude/engines/engines.tsv",
                ENGINES_TSV.replace(
                    "Godot\tsrc\ttests\tassets", "Godot\tAssets\tAssets/Tests\tAssets"
                ),
            )
            _, data = run(root)
            row = by_check(data)["engines-tsv"][0]
            self.assertEqual(row["severity"], "error")
            self.assertIn("expected src, tests", row["message"])
            self.assertRegex(row["where"], r"engines\.tsv:\d+$")

    def test_duplicate_engine_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.coherent(root)
            write(
                root,
                "project.yaml",
                PROJECT_YAML.replace("  version: 4.7\n", "  version: 4.7\n  version: 4.6\n"),
            )
            _, data = run(root)
            row = by_check(data)["duplicate-key"][0]
            self.assertEqual(row["severity"], "error")
            self.assertIn("engine.version", row["message"])
            self.assertRegex(row["where"], r"project\.yaml:\d+$")


if __name__ == "__main__":
    unittest.main()
