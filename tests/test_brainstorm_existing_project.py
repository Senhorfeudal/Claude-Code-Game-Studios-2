"""Guardrails for /brainstorm on a project that is already in progress."""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILL = ROOT / ".claude/skills/brainstorm/SKILL.md"
SPEC = ROOT / "studio-tests/skills/utility/brainstorm.md"
CHANGELOG = ROOT / "CHANGELOG.md"

GATE = "## 0. Project state gate — always first"
KIND_GATE = "## 1. Project-kind gate — new projects only"
NEW_IDEA = "What are we creating?"
OPTIONS = (
    "Refine the existing design",
    "Document what is built",
    "Change direction",
    "Start a separate project",
)


class BrainstormExistingProjectTests(unittest.TestCase):
    def test_state_gate_precedes_the_new_project_question(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn(GATE, text)
        self.assertIn(KIND_GATE, text)
        self.assertLess(text.index(GATE), text.index(KIND_GATE))
        self.assertLess(text.index(KIND_GATE), text.index(NEW_IDEA))

    def test_state_gate_never_asks_for_a_new_idea(self):
        text = SKILL.read_text(encoding="utf-8")
        gate = text[text.index(GATE):text.index(KIND_GATE)]
        prompt = gate[gate.index("> This project already"):gate.index("The question is the last thing")]
        for phrase in (NEW_IDEA, "Do you have an idea?", "Do you want an idea?"):
            self.assertNotIn(phrase, prompt, f"state gate still asks: {phrase}")
        self.assertIn("Never ask", gate)
        self.assertIn("already has work in progress", gate)
        self.assertIn("active.md", gate)
        self.assertIn("engine.code_root", gate)

    def test_state_gate_offers_the_four_actions(self):
        text = SKILL.read_text(encoding="utf-8")
        gate = text[text.index(GATE):text.index(KIND_GATE)]
        for option in OPTIONS:
            self.assertIn(option, gate)
        self.assertIn("/reverse-document design <code root>", gate)

    def test_spec_covers_the_existing_project_case(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("Existing project in progress — no new-idea questions", text)
        for option in OPTIONS:
            self.assertIn(option, text)
        self.assertIn("No \"What are we creating?\"", text)

    def test_change_is_recorded(self):
        text = CHANGELOG.read_text(encoding="utf-8")
        self.assertIn("existing project", text)
        self.assertIn("/brainstorm", text)


if __name__ == "__main__":
    unittest.main()
