"""Guardrails for the shared anti-error contract across both OpenCode layers."""

import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SYSTEM = pathlib.Path(os.environ.get("OPENCODE_SYSTEM_DIR", "/etc/opencode"))
MARKER = "## Error-Prevention Rules (non-negotiable)"
REQUIRED = (
    "UNVERIFIED",
    "NOT ASSESSED",
    "No silent guesses",
    "Respect domain boundaries",
    "Honest build/test reporting",
    "Return decisions, not questions",
)
ROUTING_FILES = (
    ".claude/skills/next-step/references/agent-routing.md",
    ".claude/skills/brainstorm/SKILL.md",
    ".claude/skills/prototype/SKILL.md",
)


class SharedErrorPreventionTests(unittest.TestCase):
    def assert_layer(self, directory: pathlib.Path, expected: int) -> None:
        paths = sorted(directory.glob("*.md"))
        self.assertEqual(len(paths), expected, f"agent count drifted in {directory}")
        offenders = []
        for path in paths:
            text = path.read_text(encoding="utf-8")
            if MARKER not in text:
                offenders.append(f"{path.name}: missing canonical heading")
                continue
            for token in REQUIRED:
                if token not in text:
                    offenders.append(f"{path.name}: missing {token!r}")
        self.assertEqual(offenders, [], "\n".join(offenders[:20]))

    def test_repository_claude_agents(self):
        self.assert_layer(ROOT / ".claude/agents", 91)

    def test_repository_opencode_agents(self):
        self.assert_layer(ROOT / ".opencode/agents", 91)

    @unittest.skipUnless(SYSTEM.is_dir(), "system OpenCode layer not present")
    def test_system_sources_and_generated_agents(self):
        self.assert_layer(SYSTEM / "source/agents", 91)
        self.assert_layer(SYSTEM / "agents", 91)

    def test_generator_keeps_the_contract(self):
        source = (ROOT / "tools/import_flatlogic_agents.py").read_text(encoding="utf-8")
        template = (ROOT / ".opencode/templates/error-prevention.md").read_text(encoding="utf-8")
        self.assertIn(MARKER, template)
        self.assertIn("ERROR_PREVENTION", source)
        self.assertIn(".opencode/templates/error-prevention.md", source)
        self.assertIn("{ERROR_PREVENTION}", source)

    def test_software_specs_assert_the_contract(self):
        specs = sorted((ROOT / "studio-tests/agents/software").glob("sw-*.md"))
        self.assertEqual(len(specs), 38, "software spec count drifted")
        needle = f"Canonical `{MARKER}` clause is present"
        missing = [p.name for p in specs if needle not in p.read_text(encoding="utf-8")]
        self.assertEqual(missing, [], f"specs missing guardrail assertion: {missing[:5]}")

    def test_web_android_routes_are_declared(self):
        missing = []
        for rel in ROUTING_FILES:
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"missing routing file: {rel}")
            if "web-android-specialist" not in path.read_text(encoding="utf-8"):
                missing.append(rel)
        self.assertEqual(missing, [], f"routing files without web/android specialist: {missing}")


if __name__ == "__main__":
    unittest.main()
