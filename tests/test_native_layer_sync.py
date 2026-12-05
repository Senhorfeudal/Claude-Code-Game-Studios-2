"""Guardrails for mirroring the studio layer into both native OpenCode configs.

Run: python3 -m unittest discover -s tests -p test_native_layer_sync.py -v
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SYNC = ROOT / ".opencode/scripts/sync-system-layer.py"
VERIFY = ROOT / ".opencode/scripts/verify-port.py"


class NativeLayerSourceTests(unittest.TestCase):
    def test_sync_script_mirrors_the_runtime_config_dir(self):
        text = SYNC.read_text(encoding="utf-8")
        for token in (
            'OPENCODE_RUNTIME_DIR',
            'OPENCODE_CONFIG_DIR',
            'def sync_runtime_layer(',
            'runtime_agents, runtime_skills, runtime_commands, runtime_plugins',
            'runtime agent drift',
            'runtime mirror:',
            'opencode.json',
            'Path("agents")',
            'Path("skills")',
            'Path("commands")',
            '.claude/hooks',
            '.ccgs-manifest.json',
        ):
            self.assertIn(token, text, f"sync script lost: {token}")

    def test_verify_port_retries_stale_discovery(self):
        text = VERIFY.read_text(encoding="utf-8")
        for token in (
            'import time',
            'def api_data(',
            'min_items: int = 1, attempts: int = 12',
            'time.sleep(0.5)',
            'len(payload.get("data", [])) >= min_items',
            'payload = api_data("/api/skill", min_items=len(expected))',
            'payload = api_data("/api/command", min_items=len(expected_cmds))',
            'payload = api_data("/api/agent", min_items=len(expected_agents))',
            'payload = api_data("/api/plugin", min_items=3)',
        ):
            self.assertIn(token, text, f"verify-port lost: {token}")


class SyncBehaviourTests(unittest.TestCase):
    def test_both_destinations_end_up_with_the_same_counts(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-sync-") as tmp:
            base = pathlib.Path(tmp)
            system = base / "system"
            runtime = base / "runtime"
            tools = system / "tools"
            tools.mkdir(parents=True)
            runtime.mkdir(parents=True)

            # The system generator only needs to materialise the agent files so
            # main()'s guardrail check can run.
            (tools / "generate-native-layer.py").write_text(
                "from pathlib import Path\n"
                "import shutil\n"
                "root = Path(__file__).resolve().parents[1]\n"
                "src = root / 'source/agents'\n"
                "dst = root / 'agents'\n"
                "dst.mkdir(exist_ok=True)\n"
                "for path in src.glob('*.md'):\n"
                "    shutil.copy2(path, dst / path.name)\n",
                encoding="utf-8",
            )

            sentinel = {"mcp": {"servers": {"oc-ui": {"disabled": False}}}}
            (runtime / "opencode.json").write_text(
                json.dumps(sentinel), encoding="utf-8"
            )

            # A user-owned skill and a stale file from a previous install: the
            # merge-based sync must keep the former and remove only the latter.
            user_skill = runtime / "skills" / "user-owned"
            user_skill.mkdir(parents=True)
            (user_skill / "SKILL.md").write_text("user content", encoding="utf-8")
            stale = runtime / "skills" / "stale-from-us"
            stale.mkdir()
            (stale / "SKILL.md").write_text("stale", encoding="utf-8")
            (runtime / ".ccgs-manifest.json").write_text(
                json.dumps(["skills/stale-from-us/SKILL.md"]), encoding="utf-8"
            )

            env = dict(os.environ)
            env["OPENCODE_SYSTEM_DIR"] = str(system)
            env["OPENCODE_RUNTIME_DIR"] = str(runtime)
            result = subprocess.run(
                [sys.executable, str(SYNC)], env=env,
                capture_output=True, text=True, timeout=180,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("runtime mirror:", result.stdout)

            expected_agents = sorted(p.name for p in (ROOT / ".claude/agents").glob("*.md"))
            expected_skills = sorted(p.parent.name for p in (ROOT / ".claude/skills").glob("*/SKILL.md"))
            expected_commands = sorted(p.stem for p in (ROOT / ".opencode/commands").glob("*.md"))
            # The user-owned skill created above stays next to the studio ones.
            expected_runtime_skills = sorted(expected_skills + ["user-owned"])

            # The system dir keeps upstream skills under `.claude/skills` and
            # source commands under `source/commands`; the runtime dir keeps
            # plain copies directly under `skills/` and `commands/`.
            system_agents = sorted(p.name for p in (system / "agents").glob("*.md"))
            system_skills = sorted(p.parent.name for p in (system / ".claude/skills").glob("*/SKILL.md"))
            system_commands = sorted(p.stem for p in (system / "source/commands").glob("*.md"))
            runtime_agents = sorted(p.name for p in (runtime / "agents").glob("*.md"))
            runtime_skills = sorted(p.parent.name for p in (runtime / "skills").glob("*/SKILL.md"))
            runtime_commands = sorted(p.stem for p in (runtime / "commands").glob("*.md"))

            for label, agents, skills, commands, want_skills in (
                ("system", system_agents, system_skills, system_commands, expected_skills),
                ("runtime", runtime_agents, runtime_skills, runtime_commands, expected_runtime_skills),
            ):
                self.assertEqual(agents, expected_agents, f"{label}: agent drift")
                self.assertEqual(skills, want_skills, f"{label}: skill drift")
                self.assertEqual(commands, expected_commands, f"{label}: command drift")

            self.assertEqual(
                json.loads((runtime / "opencode.json").read_text(encoding="utf-8")),
                sentinel,
                "the app's own config must not be overwritten",
            )
            self.assertTrue(
                (user_skill / "SKILL.md").is_file(),
                "a user-owned skill must survive the sync",
            )
            self.assertFalse(stale.exists(), "a stale file listed in the manifest must be removed")
            self.assertTrue(
                (runtime / ".claude" / "hooks").is_dir(),
                "ccgs-bridge needs the hooks in the runtime config",
            )


if __name__ == "__main__":
    unittest.main()
