"""Guardrails for the AI TEAM sector-chat system."""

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
    def test_script_exposes_the_expected_commands(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for token in ("def cmd_plan", "def cmd_run", "def cmd_report", "def cmd_status"):
            self.assertIn(token, text)
        for token in ("/api/session", "/command", "/wait", "/message", "OPENCODE_SESSION_ID"):
            self.assertIn(token, text)
        for token in ("select_sectors", "max_sectors", "pause_seconds", "skipped"):
            self.assertIn(token, text)
        self.assertIn('modes.rigor=full', text)

    def test_skill_is_full_rigor_and_president_led(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn("modes.rigor` is missing or not `full`", text)
        self.assertIn("OPENCODE_SESSION_ID", text)
        self.assertIn(".opencode/config/ai-team-sectors.json", text)
        self.assertIn(".claude/agents/president.md", text)
        self.assertIn("May I create these sector sessions and run them?", text)

    def test_president_has_the_consolidation_contract(self):
        text = PRESIDENT.read_text(encoding="utf-8")
        for section in (
            "Run", "Sector results", "Decisions needed", "Conflicts",
            "NOT ASSESSED", "Next steps", "Verdict",
        ):
            self.assertIn(section, text)
        self.assertIn("production/ai-team/results/", text)
        self.assertIn("## Error-Prevention Rules (non-negotiable)", text)

    def test_every_team_skill_has_the_delegation_exception(self):
        self.assertEqual(len(TEAM_SKILLS), 9)
        for path in TEAM_SKILLS:
            text = path.read_text(encoding="utf-8")
            self.assertIn("AI TEAM delegation exception", text, path.name)
            self.assertIn("subagent", text, path.name)
            self.assertIn("subagent exception outside AI TEAM sector mode", text, path.name)

    def test_catalog_registers_skill_and_agent(self):
        catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
        skills = {entry["name"] for entry in catalog["skills"]}
        agents = {entry["name"] for entry in catalog["agents"]}
        self.assertIn("ai-team", skills)
        self.assertIn("president", agents)

    def test_sector_config_has_both_kinds(self):
        config = json.loads(SECTORS.read_text(encoding="utf-8"))
        self.assertEqual(config["requires_rigor"], "full")
        self.assertEqual(config["selection"]["max_sectors"], 3)
        self.assertIn("game", config["kinds"])
        self.assertIn("software", config["kinds"])
        self.assertEqual(len(config["kinds"]["game"]), 9)
        self.assertEqual(len(config["kinds"]["software"]), 5)
        self.assertIn("qa", config["selection"]["game"]["always"])
        self.assertIn("quality", config["selection"]["software"]["always"])


class AiTeamPlanTests(unittest.TestCase):
    def make_project(self, root: pathlib.Path, rigor: str) -> None:
        (root / ".opencode").mkdir(parents=True)
        (root / "production").mkdir()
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

    def test_plan_and_dry_run(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "full")
            result = self.run_script(
                root, "plan", "--kind", "game", "--sectors", "combat,qa",
                "--brief", "Test brief",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual([s["id"] for s in plan["sectors"]], ["combat", "qa"])
            self.assertEqual(plan["rigor"], "full")
            dry = self.run_script(root, "run", "--dry-run")
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("DRY-RUN combat", dry.stdout)
            self.assertIn("DRY-RUN qa", dry.stdout)

    def test_plan_refuses_lower_rigor(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "standard")
            result = self.run_script(root, "plan", "--kind", "software", "--brief", "x")
            self.assertEqual(result.returncode, 1)
            self.assertIn("modes.rigor=full", result.stderr)

    def test_auto_selection_skips_negated_and_unneeded_sectors(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "full")
            result = self.run_script(
                root, "plan", "--kind", "game",
                "--brief", "A calm fishing game with no combat and a simple interface",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            selection = plan["selection"]
            self.assertEqual(selection["mode"], "auto")
            self.assertLessEqual(len(plan["sectors"]), 3)
            selected = {s["id"] for s in plan["sectors"]}
            self.assertIn("qa", selected)
            self.assertIn("ui", selected)
            self.assertNotIn("combat", selected)
            skipped = {s["id"]: s["reason"] for s in selection["skipped"]}
            self.assertIn("combat", skipped)
            self.assertIn("not selected", skipped["combat"])

    def test_auto_selection_respects_device_cap(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "full")
            result = self.run_script(
                root, "plan", "--kind", "game",
                "--brief", "combat story audio level performance release and tests",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(len(plan["sectors"]), 3)
            reasons = " ".join(s["reason"] for s in plan["selection"]["skipped"])
            self.assertIn("device cap", reasons)

    def test_explicit_all_can_override_the_cap(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-") as tmp:
            root = pathlib.Path(tmp)
            self.make_project(root, "full")
            result = self.run_script(
                root, "plan", "--kind", "software", "--sectors", "all",
                "--max-sectors", "9", "--brief", "anything",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads((root / "production/ai-team/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(len(plan["sectors"]), 5)
            self.assertEqual(plan["selection"]["mode"], "explicit")


if __name__ == "__main__":
    unittest.main()
