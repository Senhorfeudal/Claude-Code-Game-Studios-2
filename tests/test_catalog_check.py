"""Catalog cross-check for the studio template.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_catalog_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/catalog-check.py"

CATALOG = """version: 2
last_updated: ""
skills:
  - name: alpha
    spec: studio-tests/skills/alpha.md
  - name: beta
    spec: studio-tests/skills/beta.md
agents:
  - name: agent-one
  - name: agent-two
"""

ROUTING = """# Agent routing

| Step id / action | Command | Crew (owner first) | Why |
|------------------|---------|--------------------|-----|
| `alpha` | `/alpha` | `agent-one`, `agent-two` | Do alpha |
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(root: Path) -> None:
    write(root, "studio-tests/catalog.yaml", CATALOG)
    write(root, ".claude/skills/next-step/references/agent-routing.md", ROUTING)
    for skill in ("alpha", "beta"):
        write(root, f".claude/skills/{skill}/SKILL.md", f"---\nname: {skill}\n---\n")
        write(root, f".opencode/commands/{skill}.md", f"@{skill}\n")
    for agent in ("agent-one", "agent-two"):
        write(root, f".claude/agents/{agent}.md", f"# {agent}\n")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class CatalogCheckTests(unittest.TestCase):
    def test_clean_catalog_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("OK: 2 skill(s), 2 agent(s)", result.stdout)

    def test_skill_on_disk_missing_from_catalog(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, ".claude/skills/gamma/SKILL.md", "---\nname: gamma\n---\n")
            write(root, ".opencode/commands/gamma.md", "@gamma\n")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("ERROR   skill-not-in-catalog: gamma is on disk but not in", result.stdout)

    def test_legacy_alias_is_info_not_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, ".claude/skills/help/SKILL.md", "---\nname: help\n---\n")
            write(root, ".opencode/commands/help.md", "@help\n")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("INFO    skill-not-in-catalog: help", result.stdout)

    def test_catalog_entry_without_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, "studio-tests/catalog.yaml", CATALOG.replace("agents:\n", "  - name: ghost\nagents:\n"))
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn(
                "catalog-skill-missing: ghost is in studio-tests/catalog.yaml "
                "but .claude/skills/ghost/SKILL.md does not exist",
                result.stdout,
            )

    def test_routing_names_missing_agent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(
                root,
                ".claude/skills/next-step/references/agent-routing.md",
                ROUTING.replace("`agent-two`", "`agent-ghost`"),
            )
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("routing-agent-missing", result.stdout)
            self.assertIn("agent-ghost", result.stdout)

    def test_agent_never_routed_is_info(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(
                root,
                ".claude/skills/next-step/references/agent-routing.md",
                ROUTING.replace(", `agent-two`", ""),
            )
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("INFO    agent-never-routed: agent-two", result.stdout)

    def test_missing_catalog_exits_two(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            (root / "studio-tests/catalog.yaml").unlink()
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 2)
            self.assertIn("missing or empty", result.stderr)
            self.assertNotIn("OK:", result.stdout)

    def test_empty_catalog_exits_two(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, "studio-tests/catalog.yaml", "version: 2\nskills:\nagents:\n")
            result = run(root)
            self.assertEqual(result.returncode, 2)
            self.assertIn("missing or empty", result.stderr)

    def test_duplicate_catalog_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, "studio-tests/catalog.yaml", CATALOG.replace("agents:\n", "  - name: alpha\nagents:\n"))
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("duplicate skill name in catalog: alpha (2 entries)", result.stdout)

    def test_missing_command_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            (root / ".opencode/commands/beta.md").unlink()
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("WARNING command-missing", result.stdout)
            self.assertIn("generate-opencode-layer.py", result.stdout)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["skills"], {"disk": 2, "catalog": 2})
            self.assertEqual(data["agents"], {"disk": 2, "catalog": 2})
            self.assertEqual(data["counts"], {"error": 0, "warning": 0, "info": 0})


if __name__ == "__main__":
    unittest.main()
