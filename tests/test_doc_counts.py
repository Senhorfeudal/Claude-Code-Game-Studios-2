"""Keep the counts quoted in the docs in line with the actual layer.

Run: python3 -m unittest discover -s tests -p test_doc_counts.py -v
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
PORT = ROOT / ".opencode/OPENCODE-PORT.md"


def counts() -> tuple[int, int, int]:
    skills = len(list((ROOT / ".claude/skills").glob("*/SKILL.md")))
    agents = len(list((ROOT / ".claude/agents").glob("*.md")))
    commands = len(list((ROOT / ".opencode/commands").glob("*.md")))
    return skills, agents, commands


class DocumentedCountTests(unittest.TestCase):
    def test_readme_current_state_matches_the_layer(self):
        skills, agents, commands = counts()
        readme = README.read_text(encoding="utf-8")
        self.assertIn("Current state", readme)
        block = readme.split("Current state", 1)[1][:600]
        self.assertIn(f"{agents} agents", block)
        self.assertIn(f"{skills} skills", block)
        self.assertIn(f"{commands} commands", block)

    def test_port_layout_matches_the_layer(self):
        skills, agents, _ = counts()
        port = PORT.read_text(encoding="utf-8")
        self.assertIn(f"{skills} upstream skills", port)
        self.assertIn(f"{skills} slash commands", port)
        self.assertIn(f"{agents} subagents", port)


if __name__ == "__main__":
    unittest.main()
