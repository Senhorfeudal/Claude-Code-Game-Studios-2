"""Engine upgrade planner for /setup-engine upgrade.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_engine_upgrade_plan.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/engine-upgrade-plan.py"

VERSION_MD = (
    "# Unreal Engine — Version Reference\n\n"
    "| Field | Value |\n"
    "|-------|-------|\n"
    "| **Engine Version** | Unreal Engine 5.8 |\n"
    "| **LLM Knowledge Cutoff** | May 2025 |\n\n"
    "## Post-Cutoff Version Timeline\n\n"
    "| Version | Release | Risk Level | Key Theme |\n"
    "|---------|---------|------------|-----------|\n"
    "| 5.6 | Jun 2025 | MEDIUM | Large open worlds |\n"
    "| 5.7 | Nov 2025 | HIGH | PCG production-ready |\n"
    "| 5.8 | Jun 2026 | HIGH | MegaLights production-ready |\n"
)

DEPRECATED_MD = (
    "# Unreal Engine — Deprecated APIs\n\n"
    "## Methods & Properties\n\n"
    "| Deprecated | Use Instead | Since | Notes |\n"
    "|------------|-------------|-------|-------|\n"
    "| `OldThing` | `NewThing` | 5.7 | Renamed |\n"
    "| `Ancient` | `Modern` | 5.0 | Long gone |\n"
)

SPECIALISTS = (
    "specialists:\n"
    "  code: unreal-specialist\n"
    "  shader: unreal-specialist\n"
    "  ui: ue-umg-specialist\n"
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


class EngineUpgradePlanTests(unittest.TestCase):
    def setup_project(self, root: Path, version: str = "5.6") -> None:
        write(
            root,
            "project.yaml",
            f"project:\n  stage: Production\n\nengine:\n  name: Unreal\n  version: {version}\n\n"
            + SPECIALISTS,
        )
        write(root, "docs/engine-reference/unreal/VERSION.md", VERSION_MD)
        write(root, "docs/engine-reference/unreal/deprecated-apis.md", DEPRECATED_MD)
        write(
            root,
            ".claude/agents/unreal-specialist.md",
            "# Unreal Specialist\n\n## Version Awareness\n\nRead VERSION.md.\n",
        )
        write(
            root,
            ".claude/agents/ue-umg-specialist.md",
            "# UMG Specialist\n\n## Version Awareness\n\nRead VERSION.md.\n",
        )

    def test_upgrade_with_risk_increase(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.setup_project(root)
            original = (root / "project.yaml").read_text(encoding="utf-8")
            result, plan = run(root, "--to", "5.8")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(plan["status"], "upgrade")
            self.assertEqual(plan["risk"]["before"], "MEDIUM")
            self.assertEqual(plan["risk"]["after"], "HIGH")
            self.assertEqual(plan["risk"]["delta"], "increase")
            self.assertEqual(
                [step["version"] for step in plan["risk"]["steps"]], ["5.7", "5.8"]
            )
            self.assertTrue(any(flag["severity"] == "high" for flag in plan["flags"]))
            self.assertTrue(
                any(entry["since"] == "5.7" for entry in plan["deprecated_entries"])
            )
            paths = {item["path"] for item in plan["files"]}
            self.assertIn("project.yaml", paths)
            self.assertIn("docs/engine-reference/unreal/VERSION.md", paths)
            self.assertIn(".claude/docs/technical-preferences.md", paths)
            self.assertTrue(plan["verification"]["before"])
            self.assertTrue(plan["verification"]["after"])
            self.assertEqual(
                (root / "project.yaml").read_text(encoding="utf-8"), original
            )

    def test_downgrade_is_warned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.setup_project(root, version="5.8")
            result, plan = run(root, "--to", "5.6")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(plan["status"], "downgrade")
            self.assertEqual(plan["verdict"], "CONCERNS")
            warnings = [
                flag for flag in plan["flags"] if flag["severity"] == "warning"
            ]
            self.assertTrue(warnings)
            self.assertIn("downgrade", warnings[0]["message"].lower())
            self.assertIn("5.6", warnings[0]["message"])
            self.assertEqual(plan["risk"]["delta"], "decrease")

    def test_same_version_has_nothing_to_do(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.setup_project(root, version="5.8")
            result, plan = run(root, "--to", "5.8")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(plan["status"], "same")
            self.assertEqual(plan["verdict"], "NOTHING TO DO")
            self.assertFalse(
                [flag for flag in plan["flags"] if flag["severity"] == "error"]
            )
            self.assertTrue(
                any(
                    "nothing to do" in flag["message"].lower()
                    for flag in plan["flags"]
                )
            )

    def test_target_missing_from_version_md_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.setup_project(root, version="5.8")
            result, plan = run(root, "--to", "5.9")
            self.assertEqual(result.returncode, 1)
            self.assertEqual(plan["verdict"], "BLOCKED")
            errors = [
                flag for flag in plan["flags"] if flag["severity"] == "error"
            ]
            self.assertTrue(errors)
            self.assertIn("5.9", errors[0]["message"])
            self.assertIn("VERSION.md", errors[0]["message"])
            self.assertEqual(plan["risk"]["after"], "NOT ASSESSED")

    def test_pin_falls_back_to_technical_preferences(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.setup_project(root)
            write(root, "project.yaml", "project:\n  stage: Production\n")
            write(
                root,
                ".claude/docs/technical-preferences.md",
                "# Technical Preferences\n\n## Engine & Language\n\n- **Engine**: Unreal 5.6\n",
            )
            _, plan = run(root, "--to", "5.8")
            self.assertEqual(plan["engine"]["current"], "5.6")
            self.assertEqual(plan["engine"]["current_source"], "technical-preferences.md")

    def test_out_writes_only_under_tmp_opencode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.setup_project(root)
            output_root = Path("/tmp/opencode")
            output_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output_root) as out_dir:
                out = Path(out_dir) / "plan.txt"
                result = subprocess.run(
                    [
                        sys.executable,
                        str(SCRIPT),
                        "--to",
                        "5.8",
                        "--root",
                        str(root),
                        "--out",
                        str(out),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(out.is_file())
                self.assertIn("Engine upgrade plan", out.read_text(encoding="utf-8"))
            refused = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--to",
                    "5.8",
                    "--root",
                    str(root),
                    "--out",
                    str(root / "plan.txt"),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(refused.returncode, 2)
            self.assertFalse((root / "plan.txt").exists())


if __name__ == "__main__":
    unittest.main()
