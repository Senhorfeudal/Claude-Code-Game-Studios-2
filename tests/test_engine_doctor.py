"""Engine doctor for /setup-engine.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_engine_doctor.py -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/engine-doctor.py"

ENGINES_TSV = (
    "engine\tcode_root\ttest_root\tasset_root\trun\tbuild\ttest\tsmoke\n"
    "Godot\tsrc\ttests\tassets\t-\t-\t-\t-\n"
    "Unity\tAssets\tAssets/Tests\tAssets\t-\t-\t-\t-\n"
    "Unreal\tSource\tSource/<Module>/Private/Tests\tContent\t-\t-\t-\t-\n"
    "Web\tsrc\ttests\tassets\t-\t-\t-\t-\n"
)

SPECIALISTS = (
    "specialists:\n"
    "  code: godot-gdscript-specialist\n"
    "  shader: godot-shader-specialist\n"
    "  ui: godot-specialist\n"
    '  additional: ["godot-gdextension-specialist"]\n'
)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(
    root: Path, *args: str, env: dict | None = None
) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    return result, json.loads(result.stdout or "{}")


def by_check(data: dict) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {}
    for check in data["checks"]:
        found.setdefault(check["check"], []).append(check)
    return found


def pin(
    root: Path,
    *,
    name: str = "Godot",
    version: str = "4.7",
    extra: str = "",
    specialists: str = SPECIALISTS,
) -> None:
    write(
        root,
        "project.yaml",
        "project:\n  stage: Production\n\n"
        "engine:\n"
        f"  name: {name}\n"
        f"  version: {version}\n" + extra + specialists,
    )


def reference(root: Path, version: str = "Godot 4.7") -> None:
    write(
        root,
        "docs/engine-reference/godot/VERSION.md",
        "# Godot Engine — Version Reference\n\n"
        "| Field | Value |\n"
        "|-------|-------|\n"
        f"| **Engine Version** | {version} |\n"
        "| **LLM Knowledge Cutoff** | May 2025 |\n",
    )


def agents(root: Path, *names: str) -> None:
    for name in names:
        write(root, f".claude/agents/{name}.md", f"# {name}\n")


class EngineDoctorTests(unittest.TestCase):
    def complete(self, root: Path, *, editor: bool = True) -> None:
        extra = ""
        if editor:
            executable = root / "godot-editor"
            executable.write_text("#!/bin/sh\n", encoding="utf-8")
            executable.chmod(0o755)
            extra = f'  path: "{executable}"\n'
        pin(root, extra=extra)
        write(root, ".claude/engines/engines.tsv", ENGINES_TSV)
        reference(root)
        write(root, "docs/engine-reference/godot/deprecated-apis.md", "# Deprecated APIs\n")
        agents(
            root,
            "godot-gdscript-specialist",
            "godot-shader-specialist",
            "godot-specialist",
            "godot-gdextension-specialist",
        )
        write(root, "project.godot", "config_version=5\n")
        (root / "src").mkdir()
        (root / "tests").mkdir()

    def test_complete_godot_pin_is_clean(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.complete(root)
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(data["summary"]["error"], 0, result.stdout)
            self.assertEqual(data["summary"]["warning"], 0, result.stdout)
            self.assertEqual(data["summary"]["not-assessed"], 0, result.stdout)
            checks = by_check(data)
            self.assertEqual(checks["specialists.additional"][0]["severity"], "pass")
            self.assertEqual(checks["engine-project-file"][0]["severity"], "pass")

    def test_version_mismatch_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.complete(root)
            reference(root, version="Godot 4.6")
            result, data = run(root)
            row = by_check(data)["version-reference"][0]
            self.assertEqual(row["severity"], "error")
            self.assertIn("4.6", row["message"])
            self.assertIn("4.7", row["message"])
            self.assertTrue(row["fix"])
            self.assertEqual(result.returncode, 0)
            strict, _ = run(root, "--strict")
            self.assertEqual(strict.returncode, 1)

    def test_invalid_code_root_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pin(root, extra="  code_root: scripts\n")
            write(root, ".claude/engines/engines.tsv", ENGINES_TSV)
            _, data = run(root)
            row = by_check(data)["code-root"][0]
            self.assertEqual(row["severity"], "error")
            self.assertIn("no folder 'scripts'", row["message"])

            pin(root, extra="  code_root: docs\n")
            _, data = run(root)
            row = by_check(data)["code-root"][0]
            self.assertEqual(row["severity"], "error")
            self.assertIn("framework folder 'docs'", row["message"])

    def test_missing_specialist_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.complete(root)
            (root / ".claude/agents/godot-shader-specialist.md").unlink()
            result, data = run(root)
            row = by_check(data)["specialists.shader"][0]
            self.assertEqual(row["severity"], "warning")
            self.assertIn("godot-shader-specialist", row["message"])
            self.assertTrue(row["fix"])
            self.assertEqual(result.returncode, 0)
            strict, _ = run(root, "--strict")
            self.assertEqual(strict.returncode, 0)

    def test_no_engine_pinned_is_never_a_silent_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "project:\n  stage: Concept\n")
            write(root, ".claude/engines/engines.tsv", ENGINES_TSV)
            result, data = run(root)
            checks = by_check(data)
            self.assertEqual(checks["engine.name"][0]["severity"], "error")
            self.assertEqual(checks["engine.version"][0]["severity"], "error")
            for name in (
                "engines-table",
                "code-root",
                "test-root",
                "version-reference",
                "deprecated-apis",
                "engine-executable",
                "engine-project-file",
            ):
                self.assertEqual(checks[name][0]["severity"], "not-assessed", name)
            self.assertEqual(result.returncode, 0)
            strict, _ = run(root, "--strict")
            self.assertEqual(strict.returncode, 1)

    def test_missing_executable_is_not_assessed_with_the_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.complete(root, editor=False)
            empty = root / "empty-bin"
            empty.mkdir()
            env = {**os.environ, "PATH": str(empty)}
            _, data = run(root, env=env)
            row = by_check(data)["engine-executable"][0]
            self.assertEqual(row["severity"], "not-assessed")
            self.assertEqual(row["fix"], "command -v godot")
            self.assertIn("could not be probed", row["message"])
            self.assertIn("engine.path is not set", row["message"])

    def test_not_assessed_is_printed_in_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "project:\n  stage: Concept\n")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertIn("NOT ASSESSED", result.stdout)
            self.assertIn("FIX:", result.stdout)

    def test_missing_root_is_a_usage_error(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", "/nonexistent/engine-doctor"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
