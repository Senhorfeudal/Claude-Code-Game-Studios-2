"""Guardrails for project-wide language matching.

Every agent and skill must detect the user's language and keep it for replies,
questions, options, reports and approval asks. Run with:

    python3 -m unittest discover -s tests -p test_language_matching.py -v
"""

import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SYSTEM = pathlib.Path(os.environ.get("OPENCODE_SYSTEM_DIR", "/etc/opencode"))

AGENT_HEADING = "### Language Matching (non-negotiable)"
AGENT_MARKERS = (
    "Detect the user's language",
    "translate only the surrounding prose",
    "if there is no signal, use Portuguese",
    "switch with them",
)
WRAPPER_HEADING = "## Language matching (non-negotiable)"
WRAPPER_MARKERS = (
    "Detect the user's language",
    "translate only the surrounding prose",
    "with no signal use Portuguese",
)


def assert_contract(test: unittest.TestCase, paths: list[pathlib.Path], heading: str,
                    markers: tuple[str, ...], expected: int) -> None:
    test.assertEqual(len(paths), expected, f"count drifted: {len(paths)} != {expected}")
    offenders = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        if heading not in text:
            offenders.append(f"{path.name}: missing {heading!r}")
            continue
        for marker in markers:
            if marker not in text:
                offenders.append(f"{path.name}: missing {marker!r}")
    test.assertEqual(offenders, [], "\n".join(offenders[:20]))


class SourceLanguageMatchingTests(unittest.TestCase):
    def test_every_claude_agent_declares_language_matching(self):
        assert_contract(
            self, sorted((ROOT / ".claude/agents").glob("*.md")),
            AGENT_HEADING, AGENT_MARKERS, 91,
        )

    def test_every_claude_skill_declares_language_matching(self):
        assert_contract(
            self, sorted((ROOT / ".claude/skills").glob("*/SKILL.md")),
            AGENT_HEADING, AGENT_MARKERS, 83,
        )

    def test_root_instructions_require_language_matching(self):
        claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        modes = (ROOT / ".claude/docs/automation-modes.md").read_text(encoding="utf-8")
        self.assertIn("## Language Matching", claude)
        self.assertIn("with no signal, use Portuguese", claude)
        self.assertIn("**Language matching**", agents)
        self.assertIn("### Language matching (all modes)", modes)
        self.assertIn("This rule sits above every mode below", modes)


class GeneratedLanguageMatchingTests(unittest.TestCase):
    def test_generated_opencode_agents_keep_the_clause(self):
        assert_contract(
            self, sorted((ROOT / ".opencode/agents").glob("*.md")),
            AGENT_HEADING, AGENT_MARKERS, 91,
        )

    def test_generated_wrappers_keep_the_clause(self):
        assert_contract(
            self, sorted((ROOT / ".opencode/skills").glob("*/SKILL.md")),
            WRAPPER_HEADING, WRAPPER_MARKERS, 83,
        )

    def test_generated_commands_are_only_the_skill_mention(self):
        # Commands carry no prompt of their own: the skill body (which keeps the
        # language-matching clause) is loaded through the @<id> mention.
        commands = sorted((ROOT / ".opencode/commands").glob("*.md"))
        self.assertEqual(len(commands), 83)
        offenders = []
        for path in commands:
            body = path.read_text(encoding="utf-8").rsplit("---", 1)[-1].strip()
            if body != f"@{path.stem} $ARGUMENTS":
                offenders.append(f"{path.name}: {body!r}")
        self.assertEqual(offenders, [], "\n".join(offenders[:20]))

    def test_generator_emits_the_clause(self):
        generator = (ROOT / ".opencode/scripts/generate-opencode-layer.py").read_text(encoding="utf-8")
        self.assertIn("LANGUAGE_MATCHING", generator)
        self.assertIn("lines += [TOOL_MAPPING, LANGUAGE_MATCHING]", generator)
        self.assertIn('f"@{skill_id} $ARGUMENTS"', generator)


class RuntimeLanguageMatchingTests(unittest.TestCase):
    @unittest.skipUnless(SYSTEM.is_dir(), "system OpenCode layer not present")
    def test_system_agents_and_skills_keep_the_clause(self):
        assert_contract(
            self, sorted((SYSTEM / ".claude/agents").glob("*.md")),
            AGENT_HEADING, AGENT_MARKERS, 91,
        )
        assert_contract(
            self, sorted((SYSTEM / ".claude/skills").glob("*/SKILL.md")),
            AGENT_HEADING, AGENT_MARKERS, 83,
        )
        assert_contract(
            self, sorted((SYSTEM / "agents").glob("*.md")),
            AGENT_HEADING, AGENT_MARKERS, 91,
        )

    def test_question_watchdog_injects_and_localizes(self):
        plugin = (ROOT / "plugins/question-watchdog/index.ts").read_text(encoding="utf-8")
        self.assertIn("Language matching:", plugin)
        self.assertIn("export const detectLanguage", plugin)
        self.assertIn("const FALLBACK_TEXT", plugin)
        self.assertIn("prefix ?? strings.prefix", plugin)


if __name__ == "__main__":
    unittest.main()
