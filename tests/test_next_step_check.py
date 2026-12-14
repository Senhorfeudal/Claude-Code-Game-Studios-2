"""Menu checker for /next-step's Step 7b option list.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_next_step_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/next-step-check.py"

ROUTING = """# Agent routing for `/next-step`

| Step id / action | Command | Crew (owner first) | Why |
|------------------|---------|--------------------|-----|
| `dev-story` | `/dev-story` | `gameplay-programmer`, `qa-tester` | Implement the story |
| `gate-check` | `/gate-check` | `producer`, `qa-lead` | Stage readiness |
"""

CLEAN_OPTIONS = """### → Next up
- `/dev-story production/epics/core/story-002.md` (recommended)
  Crew: gameplay-programmer, qa-tester

### ~ Also available
- `/gate-check`
  Crew: producer, qa-lead"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(root: Path) -> None:
    write(root, ".claude/skills/next-step/references/agent-routing.md", ROUTING)
    for skill in ("dev-story", "gate-check"):
        write(root, f".claude/skills/{skill}/SKILL.md", f"---\nname: {skill}\n---\n")
    for agent in ("gameplay-programmer", "qa-tester", "producer", "qa-lead", "spy"):
        write(root, f".claude/agents/{agent}.md", f"# {agent}\n")


def menu(
    options: str,
    gate: str = "close",
    warning: bool = True,
    stage: str = "Production",
) -> str:
    text = f"## Where You Are: {stage}\nGate: {gate}\n\n{options}\n"
    if warning:
        text += (
            "\n---\nApproaching the **Production → Polish** stage gate → "
            "run `/gate-check` when ready.\n"
        )
    return text


def run(root: Path, text: str, *args: str) -> subprocess.CompletedProcess:
    report = write(root, "menu.md", text)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


class NextStepCheckTests(unittest.TestCase):
    def test_clean_menu_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, menu(CLEAN_OPTIONS), "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("OK: 2 option(s)", result.stdout)

    def test_option_that_is_not_a_skill(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            options = CLEAN_OPTIONS.replace(
                "- `/dev-story production/epics/core/story-002.md` (recommended)",
                "- `/not-a-skill` (recommended)",
            )
            result = run(root, menu(options), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("unknown action: /not-a-skill", result.stdout)
            self.assertRegex(result.stdout, r"ERROR\s+5\b")

    def test_duplicate_options(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            options = """### → Next up
- `/dev-story story.md` (recommended)
  Crew: gameplay-programmer

### ~ Also available
- `/dev-story story.md`
  Crew: qa-tester"""
            result = run(root, menu(options), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("duplicate option: /dev-story story.md (first at line 5)", result.stdout)

    def test_no_recommended_option(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, menu(CLEAN_OPTIONS.replace(" (recommended)", "")), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("no option is marked (recommended)", result.stdout)

    def test_crew_agent_not_in_routing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            options = CLEAN_OPTIONS.replace(
                "Crew: gameplay-programmer, qa-tester",
                "Crew: gameplay-programmer, spy",
            )
            result = run(root, menu(options), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("crew agent spy is not listed in references/agent-routing.md", result.stdout)

    def test_crew_agent_that_is_not_an_agent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            options = CLEAN_OPTIONS.replace(
                "Crew: gameplay-programmer, qa-tester",
                "Crew: gameplay-programmer, ghost-agent",
            )
            result = run(root, menu(options), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("crew agent ghost-agent is not in .claude/agents/", result.stdout)

    def test_missing_gate_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, menu(CLEAN_OPTIONS, warning=False), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("warning line is missing", result.stdout)

    def test_gate_far_needs_no_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, menu(CLEAN_OPTIONS, gate="far", warning=False), "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)

    def test_template_placeholder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, menu(CLEAN_OPTIONS, stage="[Phase Label]"), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("template placeholder left in: [Phase Label]", result.stdout)

    def test_two_recommended_options(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            options = CLEAN_OPTIONS.replace("- `/gate-check`", "- `/gate-check` (recommended)")
            result = run(root, menu(options), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("more than one option is marked (recommended)", result.stdout)

    def test_errors_without_strict_exit_zero(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, menu(CLEAN_OPTIONS, warning=False))
            self.assertEqual(result.returncode, 0)
            self.assertIn("ERROR", result.stdout)

    def test_json_output_keeps_line_numbers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            options = CLEAN_OPTIONS.replace(
                "- `/gate-check`", "- `/gate-check` (recommended)"
            )
            result = run(root, menu(options), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["stage"], "Production")
            lines = [item["line"] for item in data["findings"]]
            self.assertIn(9, lines)

    def test_report_from_stdin(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--report", "-", "--root", str(root), "--strict"],
                input=menu(CLEAN_OPTIONS),
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("<stdin>", result.stdout)


if __name__ == "__main__":
    unittest.main()
