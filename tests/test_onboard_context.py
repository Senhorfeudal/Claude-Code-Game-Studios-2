"""Onboarding context collector for /onboard.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_onboard_context.py -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/onboard-context.py"
DRAFT_ROOT = Path("/tmp/opencode")

ENGINE_TABLE = (
    "engine\tcode_root\ttest_root\tasset_root\trun\tbuild\ttest\tsmoke\n"
    "Godot\tsrc\ttests\tassets\tgodot --path .\t-\t"
    "godot --headless -s res://tests/run.gd\tgodot --headless --quit-after 5\n"
)

PROJECT = """schema_version: 1

project:
  name: Bullet Echo
  stage: Production

engine:
  name: Godot
  version: "4.7"
  language: GDScript
  rendering: Forward+
  physics: Jolt

commands:
  test: "godot --headless -s res://tests/run.gd"
  build: "godot --headless --export-debug 'Linux/X11'"
  smoke: "godot --headless --quit-after 5"
"""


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


class OnboardContextTests(unittest.TestCase):
    def docs_fixture(self, root: Path) -> None:
        write(root, "project.yaml", PROJECT)
        write(root, ".claude/engines/engines.tsv", ENGINE_TABLE)
        write(root, "AGENTS.md", "# Agents\n\nRead the rules.\n")
        write(root, "CLAUDE.md", "# Project\n")
        write(root, "README.md", "# Bullet Echo\n")
        write(root, "production/stage.txt", "Production")
        write(
            root,
            "production/session-state/project-stage.json",
            json.dumps(
                {"stage": "Production", "observed_stage": "Pre-Production", "confidence": "medium"}
            ),
        )
        write(root, "design/gdd/systems-index.md", "# Systems Index\n")
        write(root, "design/gdd/combat.md", "# Combat\n")
        write(
            root,
            "design/CLAUDE.md",
            "# Design Directory\n\nWhen authoring design docs, follow these standards.\n",
        )
        write(root, "docs/architecture/adr-0001-loop.md", "# ADR-0001\n\n## Status\nAccepted\n")
        write(root, "docs/architecture/control-manifest.md", "# Control Manifest\n")
        write(root, "production/sprints/sprint-001.md", "# Sprint 001\n")
        write(root, "production/sprint-status.yaml", "sprint: 1\n")
        write(root, "production/epics/core/story-001.md", "# Story\n")
        write(
            root,
            ".claude/agents/level-designer.md",
            "---\nname: level-designer\ndescription: \"Design espacial de levels.\"\n---\n",
        )
        write(
            root,
            ".claude/agents/qa-lead.md",
            "---\nname: qa-lead\ndescription: \"Test strategy and bug triage.\"\n---\n",
        )
        write(
            root,
            ".claude/agents/gameplay-programmer.md",
            "---\nname: gameplay-programmer\ndescription: \"Gameplay code.\"\n---\n",
        )
        write(
            root,
            ".claude/skills/team-level/SKILL.md",
            "---\nname: team-level\ndescription: \"Orquestra a equipe de level.\"\n---\n",
        )
        write(
            root,
            ".claude/skills/design-system/SKILL.md",
            "---\nname: design-system\ndescription: \"Autoria de GDD.\"\n---\n",
        )
        write(
            root,
            ".claude/skills/qa-plan/SKILL.md",
            "---\nname: qa-plan\ndescription: \"Plano de testes.\"\n---\n",
        )
        write(root, ".claude/rules/coding.md", "# Coding\n")

    def test_project_with_docs_and_engine(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.docs_fixture(root)
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["project"]["name"], "Bullet Echo")
            self.assertEqual(data["stage"]["stage"], "Production")
            self.assertEqual(data["stage"]["source"], "project.yaml")
            self.assertTrue(data["stage"]["disagreements"])
            self.assertEqual(data["engine"]["name"], "Godot")
            self.assertEqual(data["engine"]["version"], "4.7")
            self.assertEqual(data["engine"]["language"], "GDScript")
            self.assertEqual(data["engine"]["code_root"], "src")
            self.assertEqual(data["engine"]["sources"]["code_root"], ".claude/engines/engines.tsv")
            self.assertEqual(
                data["commands"]["test"]["configured"], "godot --headless -s res://tests/run.gd"
            )
            docs = {doc["path"]: doc["status"] for doc in data["docs"]}
            for path in (
                "AGENTS.md",
                "CLAUDE.md",
                "design/gdd/systems-index.md",
                "docs/architecture",
                "docs/architecture/control-manifest.md",
                "production/sprints",
                "README.md",
            ):
                self.assertEqual(docs[path], "FOUND", path)
            directories = {entry["directory"]: entry for entry in data["directories"]}
            self.assertIn("Design Directory", directories["design"]["purpose"])
            self.assertIsNone(directories["production"]["purpose"])
            self.assertEqual(data["state"]["sprint_plan"], "production/sprints/sprint-001.md")
            self.assertEqual(data["state"]["story_count"], 1)
            self.assertEqual(data["rules"], ["coding.md"])

            markdown = run(root).stdout
            self.assertIn("## Project Summary", markdown)
            self.assertIn("Stage disagreement", markdown)
            self.assertIn("`AGENTS.md`", markdown)
            self.assertIn("| test |", markdown)

    def test_bare_project_marks_not_found(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIsNone(data["stage"]["stage"])
            self.assertIsNone(data["engine"]["name"])
            self.assertEqual(data["activity"]["commits"], [])
            self.assertTrue(all(doc["status"] == "NOT FOUND" for doc in data["docs"]))
            self.assertEqual(data["people"]["agents"]["total"], 0)
            markdown = run(root).stdout
            self.assertGreaterEqual(markdown.count("NOT FOUND"), 10)

    def test_role_filter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.docs_fixture(root)
            _, data = run_json(root, "--role", "level designer")
            agents = [agent["id"] for agent in data["people"]["agents"]["matched"]]
            self.assertEqual(agents[0], "level-designer")
            self.assertNotIn("qa-lead", agents)
            self.assertNotIn("gameplay-programmer", agents)
            skills = [skill["id"] for skill in data["people"]["skills"]["matched"]]
            self.assertIn("team-level", skills)
            self.assertIn("design-system", skills)
            self.assertNotIn("qa-plan", skills)

            markdown = run(root, "--role", "level designer").stdout
            self.assertIn("ROLE: `level designer`", markdown)
            self.assertIn("`.claude/agents/level-designer.md`", markdown)

    def test_out_only_writes_under_draft_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "project:\n  stage: Concept\n")
            DRAFT_ROOT.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=DRAFT_ROOT) as draft:
                target = Path(draft) / "nested" / "onboard.md"
                result = run(root, "--out", str(target))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Wrote draft", result.stdout)
                self.assertTrue(target.is_file())
                self.assertIn("# Onboarding draft", target.read_text(encoding="utf-8"))

            outside = root / "onboard.md"
            result = run(root, "--out", str(outside))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--out must be under", result.stderr)
            self.assertFalse(outside.exists())

    @unittest.skipUnless(shutil.which("git"), "git is required for this fixture")
    def test_recent_activity_is_subjects_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            git = [
                "git",
                "-c", "user.name=Fixture",
                "-c", "user.email=fixture@example.invalid",
                "-c", "commit.gpgsign=false",
                "-C", str(root),
            ]
            subprocess.run(
                ["git", "init", "-q", str(root)], check=True, capture_output=True, text=True
            )
            write(root, "a.txt", "a\n")
            subprocess.run([*git, "add", "."], check=True, capture_output=True, text=True)
            subprocess.run(
                [*git, "commit", "-q", "-m", "feat: first commit", "-m", "body line"],
                check=True,
                capture_output=True,
                text=True,
            )
            write(root, "b.txt", "b\n")
            subprocess.run([*git, "add", "."], check=True, capture_output=True, text=True)
            subprocess.run(
                [*git, "commit", "-q", "-m", "fix: second commit"],
                check=True,
                capture_output=True,
                text=True,
            )
            _, data = run_json(root)
            self.assertEqual(
                data["activity"]["commits"], ["fix: second commit", "feat: first commit"]
            )
            self.assertNotIn("body line", data["activity"]["commits"])


if __name__ == "__main__":
    unittest.main()
