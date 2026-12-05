"""Guardrails for the inline, two-at-a-time AI TEAM orchestration."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".opencode/scripts/ai-team.py"
SKILL = ROOT / ".claude/skills/ai-team/SKILL.md"
PRESIDENT = ROOT / ".claude/agents/president.md"
SECTORS = ROOT / ".opencode/config/ai-team-sectors.json"
CATALOG = ROOT / "studio-tests/catalog.yaml"
TEAM_SKILLS = sorted((ROOT / ".claude/skills").glob("team-*/SKILL.md"))


class AiTeamStructureTests(unittest.TestCase):
    def test_script_runs_inline_without_sector_sessions(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for token in ("def cmd_plan", "def cmd_profile", "def cmd_detect", "def cmd_phase", "def cmd_batch", "def cmd_mark", "def cmd_status", "def cmd_report"):
            self.assertIn(token, text)
        self.assertNotIn("/api/session", text)
        self.assertNotIn("urllib.request", text)
        for token in ("inline-main-chat", "make_batches", "batch_size", "phaseWarnings", "ai-team-work-map.json", "IN_PROGRESS"):
            self.assertIn(token, text)

    def test_sync_script_installs_runner_and_sector_map(self):
        text = (ROOT / ".opencode/scripts/sync-system-layer.py").read_text(encoding="utf-8")
        self.assertIn("def copy_files(", text)
        self.assertIn('sync.copy_files(ROOT / ".opencode/scripts", Path("scripts"), "*.py")', text)
        self.assertIn('sync.copy_files(ROOT / ".opencode/config", Path("config"), "*.json")', text)

    def test_runner_accepts_explicit_root_and_avoids_the_system_layer(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for token in (
            "def resolve_root(",
            "def apply_root(",
            "if explicit:",
            "SYSTEM_ROOT",
            'parser.add_argument(\n        "--root", default=None,',
            "apply_root(resolve_root(args.root))",
        ):
            self.assertIn(token, text)
        self.assertIn('python3 "$RUNNER" --root "$PROJECT_ROOT"', SKILL.read_text(encoding="utf-8"))

    def test_skill_orchestrates_two_team_skills_inline(self):
        text = SKILL.read_text(encoding="utf-8")
        for token in (
            "Everything from here happens **in this main chat**",
            "batches of **two**",
            "Project profile — before planning",
            "Phase and work queue — before sector selection",
            "ai-team-work-map.json",
            "PHASE-WARN",
            "Existing-project gate",
            "Suggest improvements",
            "What do you want to develop? Describe it in one sentence.",
            "Project orientation?",
            "--orientation",
            "What kind of game?",
            "Which genre?",
            "Which visual style?",
            "Primary platform?",
            "Which engine?",
            'python3 "$RUNNER" --root "$PROJECT_ROOT" profile --kind',
            "pass a `/team-*` id to",
            "no team skill",
            "orchestrates the named subagent directly",
            'python3 "$RUNNER" --root "$PROJECT_ROOT" batch',
            'python3 "$RUNNER" --root "$PROJECT_ROOT" mark --sector',
            "relay the answer to the **next batch**",
            "Prototype gate",
            "PROCEED",
            "PIVOT",
            "KILL",
            "production/ai-team/prototypes/vN/",
        ):
            self.assertIn(token, text)
        self.assertNotIn("creates only the planned sessions", text)

    def test_president_owns_inline_batches(self):
        text = PRESIDENT.read_text(encoding="utf-8")
        for token in (
            "at most **two**",
            "inline here — never as subagents",
            "Never call `subagent` with a `/team-*` id",
            "plan.phaseWarnings",
            "ai-team-work-map.json",
            "When a sector has **no team skill**",
            "direct `subagent` call",
            "at **every** rigor level",
            "hand it to",
            "next batch",
        ):
            self.assertIn(token, text)
        self.assertIn("## Error-Prevention Rules (non-negotiable)", text)
        self.assertIn("Prototype gate enforcement", text)
        self.assertIn("PROCEED", text)
        self.assertIn("PIVOT", text)
        self.assertIn("KILL", text)

    def test_every_team_skill_has_the_inline_batch_exception(self):
        self.assertEqual(len(TEAM_SKILLS), 9)
        for path in TEAM_SKILLS:
            text = path.read_text(encoding="utf-8")
            self.assertIn("AI TEAM batch", text, path.name)
            self.assertIn("Never spawn this team skill itself as a subagent", text, path.name)
            self.assertIn("subagent", text, path.name)

    def test_brainstorm_offers_ai_team_after_a_brief(self):
        game = (ROOT / ".claude/skills/brainstorm/SKILL.md").read_text(encoding="utf-8")
        software = (ROOT / ".claude/skills/brainstorm/references/software-concept.md").read_text(encoding="utf-8")
        self.assertIn("/ai-team game --brief", game)
        self.assertIn("/ai-team software --brief", software)

    def test_catalog_registers_skill_and_agent(self):
        catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
        skills = {entry["name"] for entry in catalog["skills"]}
        agents = {entry["name"] for entry in catalog["agents"]}
        self.assertIn("ai-team", skills)
        self.assertIn("president", agents)

    def test_work_map_organizes_the_project_queue(self):
        path = ROOT / ".opencode/config/ai-team-work-map.json"
        self.assertTrue(path.is_file())
        mapping = json.loads(path.read_text(encoding="utf-8"))
        phases = [item["id"] for item in mapping["phases"]]
        self.assertEqual(
            phases,
            ["concept", "systems-design", "technical-setup", "pre-production", "production", "polish", "release"],
        )
        self.assertEqual(len(mapping["team_skills"]), 9)
        self.assertEqual(mapping["team_skills"]["team-release"]["phases"], ["release"])
        self.assertIn("multi-role", " ".join(mapping["choice_rules"]))
        self.assertIn("direct subagent", " ".join(mapping["choice_rules"]))

    def test_sector_config_uses_batches_of_two(self):
        config = json.loads(SECTORS.read_text(encoding="utf-8"))
        self.assertEqual(config["supported_rigor"], ["minimal", "standard", "full"])
        self.assertEqual(config["selection"]["batch_size"], 2)
        self.assertEqual(config["selection"]["max_sectors"], 3)
        self.assertIn("qa", config["selection"]["game"]["always"])
        self.assertIn("quality", config["selection"]["software"]["always"])
        self.assertEqual(config["fallback_agents"]["localization"]["agent"], "localization-lead")
        self.assertEqual(config["fallback_agents"]["general"]["agent"], "general")


class AiTeamPlanTests(unittest.TestCase):
    def make_project(self, root: pathlib.Path, rigor: str) -> None:
        (root / ".opencode").mkdir(parents=True)
        shutil.copytree(ROOT / ".opencode/config", root / ".opencode/config")
        (root / ".opencode/commands").symlink_to(ROOT / ".opencode/commands", target_is_directory=True)
        (root / ".opencode/agents").symlink_to(ROOT / ".opencode/agents", target_is_directory=True)
        config = yaml.safe_load((ROOT / "project.yaml").read_text(encoding="utf-8"))
        config["modes"] = {"rigor": rigor}
        (root / "project.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")

    def run_script(self, root: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, CCGS_PROJECT_DIR=str(root))
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_phase_command_reports_the_queue(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-phase-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            result = self.run_script(root, "phase")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("PHASE concept", result.stdout)
            self.assertIn("TEAM team-narrative, team-ui", result.stdout)
            self.assertIn("RULE", result.stdout)
            planned = self.run_script(root, "plan", "--kind", "game", "--brief", "x", "--skip-prototype")
            self.assertEqual(planned.returncode, 0, planned.stderr)
            data = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(data["phase"], "concept")
            self.assertIn("phaseWarnings", data)

    def test_detect_reports_existing_project_and_empty_workspace(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-detect-") as tmp:
            root = pathlib.Path(tmp)
            empty = self.run_script(root, "detect")
            self.assertEqual(empty.returncode, 0, empty.stderr)
            self.assertIn("NO_EXISTING_PROJECT", empty.stdout)
            self.make_project(root, "minimal")
            (root / "design").mkdir(exist_ok=True)
            (root / "design/game-brief.md").write_text("# Brief\n")
            (root / "src").mkdir(exist_ok=True)
            (root / "src/main.ts").write_text("export {};\n")
            (root / "src/ui.ts").write_text("export {};\n")
            found = self.run_script(root, "detect")
            self.assertEqual(found.returncode, 0, found.stderr)
            self.assertIn("EXISTING_PROJECT", found.stdout)
            self.assertIn("design/game-brief.md", found.stdout)
            self.assertIn("2 source files", found.stdout)

    def test_profile_is_recorded_and_appended_to_the_brief(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            prof = self.run_script(
                root, "profile", "--kind", "game",
                "--idea", "a calm fishing game at dusk",
                "--orientation", "vertical",
                "--type", "Small / jam game", "--style", "Pixel / retro",
                "--genre", "Puzzle / strategy", "--platform", "Browser",
                "--engine", "Web / none yet",
            )
            self.assertEqual(prof.returncode, 0, prof.stderr)
            plan = self.run_script(
                root, "plan", "--kind", "game", "--brief", "Test brief",
                "--skip-prototype",
            )
            self.assertEqual(plan.returncode, 0, plan.stderr)
            data = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(data["profile"]["idea"], "a calm fishing game at dusk")
            self.assertEqual(data["profile"]["orientation"], "vertical")
            self.assertEqual(data["profile"]["genre"], "Puzzle / strategy")
            self.assertEqual(data["profile"]["platform"], "Browser")
            brief = (root / "production/ai-team/brief.md").read_text(encoding="utf-8")
            self.assertIn("## AI TEAM profile", brief)
            self.assertIn("Description: a calm fishing game at dusk", brief)
            self.assertIn("Orientation: vertical", brief)
            self.assertIn("Genre: Puzzle / strategy", brief)

    def test_plan_builds_batches_of_two(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            result = self.run_script(
                root, "plan", "--kind", "game",
                "--sectors", "combat,narrative,ui,qa", "--max-sectors", "4",
                "--brief", "Test brief", "--skip-prototype",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual([b["sectors"] for b in plan["batches"]], [
                ["combat", "narrative"], ["ui", "qa"]
            ])
            self.assertEqual(plan["mode"], "inline-main-chat")
            state = json.loads((root / "production/ai-team/state.json").read_text(encoding="utf-8"))
            self.assertEqual(set(state["sectors"]), {"combat", "narrative", "ui", "qa"})

    def test_batch_then_mark_advances_status(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "standard")
            self.assertEqual(
                self.run_script(root, "plan", "--kind", "software", "--brief", "x", "--skip-prototype").returncode, 0
            )
            batch = self.run_script(root, "batch", "--number", "1")
            self.assertEqual(batch.returncode, 0, batch.stderr)
            self.assertIn("BATCH 1", batch.stdout)
            self.assertIn("subagent", batch.stdout)
            state = json.loads((root / "production/ai-team/state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["batches"][0]["status"], "IN_PROGRESS")
            for sector in state["batches"][0]["sectors"]:
                mark = self.run_script(
                    root, "mark", "--sector", sector, "--status", "COMPLETE",
                    "--result", f"production/ai-team/results/{sector}.md",
                )
                self.assertEqual(mark.returncode, 0, mark.stderr)
            state = json.loads((root / "production/ai-team/state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["batches"][0]["status"], "COMPLETE")
            report = self.run_script(root, "report")
            self.assertIn("Batches:", report.stdout)

    def test_empty_workspace_uses_defaults_and_packaged_map(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-empty-") as tmp:
            root = pathlib.Path(tmp)
            result = self.run_script(root, "plan", "--kind", "game", "--brief", "a fishing game", "--skip-prototype")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Workspace defaults applied", result.stdout)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(plan["rigor"], "minimal")
            self.assertTrue(all(len(b["sectors"]) <= 2 for b in plan["batches"]))

    def test_unmatched_keyword_falls_back_to_a_subagent(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            result = self.run_script(
                root, "plan", "--kind", "game",
                "--brief", "A game with strong localization and RTL support",
                "--skip-prototype",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            by_id = {s["id"]: s for s in plan["sectors"]}
            self.assertIn("sa-localization", by_id)
            self.assertIsNone(by_id["sa-localization"]["team_skill"])
            self.assertEqual(by_id["sa-localization"]["lead_agent"], "localization-lead")
            self.assertIn(
                "fallback subagent",
                plan["selection"]["selectedReasons"]["sa-localization"],
            )
            explicit = self.run_script(root, "plan", "--kind", "game", "--brief", "x",
                                       "--sectors", "sa-localization", "--skip-prototype")
            self.assertEqual(explicit.returncode, 0, explicit.stderr)
            batch = self.run_script(root, "batch", "--number", "1")
            self.assertIn("No team skill matched", batch.stdout)
            self.assertIn("localization-lead", batch.stdout)

    def test_auto_selection_skips_negated_sectors(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "full")
            result = self.run_script(
                root, "plan", "--kind", "game",
                "--brief", "A calm fishing game with no combat and a simple interface",
                "--skip-prototype",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            selected = {s["id"] for s in plan["sectors"]}
            self.assertIn("qa", selected)
            self.assertIn("ui", selected)
            self.assertNotIn("combat", selected)

    def test_plan_requires_approved_prototype(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-proto-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            result = self.run_script(root, "plan", "--kind", "game", "--brief", "x")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("PROTOTYPE_REQUIRED", result.stdout + result.stderr)

    def test_prototype_creates_and_proceed_allows_plan(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-proto-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            prof = self.run_script(
                root, "profile", "--kind", "game",
                "--idea", "a calm fishing game at dusk",
                "--orientation", "vertical",
                "--type", "Small / jam game", "--style", "Pixel / retro",
                "--genre", "Puzzle / strategy", "--platform", "Browser",
                "--engine", "Web / none yet",
            )
            self.assertEqual(prof.returncode, 0, prof.stderr)
            proto = self.run_script(
                root, "prototype", "--kind", "game", "--idea", "a calm fishing game at dusk"
            )
            self.assertEqual(proto.returncode, 0, proto.stderr)
            self.assertIn("PROTOTYPE_CREATED", proto.stdout)
            verdict = self.run_script(
                root, "prototype-verdict", "PROCEED"
            )
            self.assertEqual(verdict.returncode, 0, verdict.stderr)
            self.assertIn("PROTOTYPE_VERDICT — v1: PROCEED", verdict.stdout)
            plan = self.run_script(root, "plan", "--kind", "game", "--brief", "Test brief")
            self.assertEqual(plan.returncode, 0, plan.stderr)
            data = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(data["kind"], "game")

    def test_prototype_pivot_archives_old_version(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-pivot-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            proto1 = self.run_script(
                root, "prototype", "--kind", "game", "--idea", "fishing game v1"
            )
            self.assertEqual(proto1.returncode, 0, proto1.stderr)
            v1_dir = root / "production/ai-team" / "prototypes" / "v1"
            self.assertTrue(v1_dir.is_dir(), "v1 prototype directory should exist")
            pivot = self.run_script(
                root, "prototype-verdict", "PIVOT"
            )
            self.assertEqual(pivot.returncode, 0, pivot.stderr)
            proto2 = self.run_script(
                root, "prototype", "--kind", "game", "--idea", "fishing game v2"
            )
            self.assertEqual(proto2.returncode, 0, proto2.stderr)
            state = json.loads((root / "production/ai-team" / "prototype-state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["version"], 2)
            self.assertTrue(v1_dir.is_dir(), "v1 prototype directory should exist after pivot")
            self.assertTrue((root / "production/ai-team" / "prototypes" / "v2").is_dir())

    def test_prototype_kill_stops_plan(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-kill-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "minimal")
            proto = self.run_script(
                root, "prototype", "--kind", "game", "--idea", "fishing game"
            )
            self.assertEqual(proto.returncode, 0, proto.stderr)
            kill = self.run_script(root, "prototype-verdict", "KILL")
            self.assertEqual(kill.returncode, 0, kill.stderr)
            self.assertIn("PROTOTYPE_VERDICT — v1: KILL", kill.stdout)
            plan = self.run_script(root, "plan", "--kind", "game", "--brief", "x")
            self.assertEqual(plan.returncode, 1, plan.stderr)
            self.assertIn("PROTOTYPE_REQUIRED", plan.stdout + plan.stderr)


class AiTeamRootTests(unittest.TestCase):
    """Prototypes must land in the project, never beside the installed script."""

    def make_project(self, root: pathlib.Path) -> None:
        (root / ".opencode").mkdir(parents=True)
        shutil.copytree(ROOT / ".opencode/config", root / ".opencode/config")
        (root / "project.yaml").write_text("schema_version: 1\n", encoding="utf-8")

    def run_script(self, script: pathlib.Path, cwd: pathlib.Path, *args: str,
                   env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=str(cwd), env=env or dict(os.environ),
            capture_output=True, text=True, timeout=30,
        )

    def test_explicit_root_after_subcommand_writes_inside_the_project(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-root-") as tmp:
            base = pathlib.Path(tmp)
            project = base / "project"
            elsewhere = base / "elsewhere"
            project.mkdir()
            elsewhere.mkdir()
            self.make_project(project)
            result = self.run_script(
                SCRIPT, elsewhere,
                "prototype", "--kind", "game", "--idea", "fishing game",
                "--root", str(project),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((project / "production/ai-team/prototype-state.json").is_file())
            self.assertTrue((project / "production/ai-team/prototypes/v1/index.html").is_file())
            self.assertFalse((elsewhere / "production").exists())

    def test_installed_copy_without_root_follows_the_cwd_project(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-installed-") as tmp:
            base = pathlib.Path(tmp)
            project = base / "project"
            installed = base / "system" / "scripts"
            project.mkdir()
            installed.mkdir(parents=True)
            self.make_project(project)
            copied = installed / "ai-team.py"
            shutil.copy2(SCRIPT, copied)
            env = dict(os.environ)
            env.pop("CCGS_PROJECT_DIR", None)
            result = self.run_script(
                copied, project,
                "prototype", "--kind", "game", "--idea", "fishing game",
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((project / "production/ai-team/prototype-state.json").is_file())
            package_root = installed.parents[1]
            self.assertFalse((package_root / "production").exists(),
                             "artifacts must not be written beside the script")


if __name__ == "__main__":
    unittest.main()
