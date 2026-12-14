"""Batch triage for /story-readiness: which stories can start now.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_story_triage.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/story-triage.py"
EPIC = "production/epics/core"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def add_story(
    root: Path,
    name: str,
    status: str = "Ready",
    depends: str = "None",
    adr: str = "ADR-0001",
    estimate: str = "S",
    story_type: str = "Logic",
) -> str:
    path = f"{EPIC}/{name}.md"
    write(
        root,
        path,
        f"""# Story: {name}

> **Status**: {status}
> **Type**: {story_type}
> **Estimate**: {estimate}

## Context

**ADR Governing Implementation**: {adr}

## Dependencies

- Depends on: {depends}
""",
    )
    return path


def add_adr(root: Path, number: int, status: str = "Accepted") -> None:
    write(
        root,
        f"docs/architecture/adr-{number:04d}-test.md",
        f"# ADR-{number:04d}: test\n\n## Status\n\n{status}\n",
    )


def add_plan(root: Path, must: list[str], should: list[str]) -> None:
    lines = ["# Sprint 1", "", "## Tasks", "", "### Must Have (Critical Path)"]
    lines += ["| ID | Task | Owner |", "|---|---|---|"]
    lines += [f"| 1-{index} | [{Path(path).stem}]({path}) | programmer |"
              for index, path in enumerate(must, 1)]
    lines += ["", "### Should Have"]
    lines += ["| ID | Task | Owner |", "|---|---|---|"]
    lines += [f"| 2-{index} | {path} | programmer |"
              for index, path in enumerate(should, 1)]
    write(root, "production/sprints/sprint-001.md", "\n".join(lines) + "\n")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_text(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def payload(result: subprocess.CompletedProcess) -> dict:
    return json.loads(result.stdout or "{}")


class StoryTriageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        add_adr(self.root, 1, "Accepted")

    def tearDown(self):
        self.temporary.cleanup()

    def triage(self, *args: str) -> dict:
        result = run(self.root, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return payload(result)

    def test_ready_story_starts_now(self):
        story = add_story(self.root, "story-001-ready")
        data = self.triage()
        self.assertEqual([entry["story"] for entry in data["start_now"]], [story])
        self.assertEqual(data["wait"], [])
        self.assertIn("no unfinished dependencies", data["start_now"][0]["reason"])

    def test_unfinished_dependency_waits_with_the_unblocking_action(self):
        dependency = add_story(self.root, "story-001-dep", status="In Progress")
        story = add_story(self.root, "story-002-waiting", depends=dependency)
        data = self.triage()
        self.assertEqual(data["start_now"], [])
        waiting = next(entry for entry in data["wait"] if entry["story"] == story)
        self.assertIn("dependency", waiting["reason"])
        self.assertIn(dependency, waiting["reason"])
        self.assertIn("In Progress", waiting["reason"])
        self.assertIn("finish", waiting["blockers"][0]["unblock"])

    def test_proposed_adr_waits_with_the_accept_action(self):
        add_adr(self.root, 4, "Proposed")
        story = add_story(self.root, "story-001-adr", adr="ADR-0004")
        data = self.triage()
        self.assertEqual(data["start_now"], [])
        waiting = next(entry for entry in data["wait"] if entry["story"] == story)
        self.assertIn("ADR-0004 (Proposed)", waiting["reason"])
        self.assertEqual(
            waiting["blockers"][0]["unblock"],
            "/architecture-decision accept ADR-0004 once decided",
        )

    def test_newly_unblocked_since_the_previous_run(self):
        dependency = add_story(self.root, "story-001-dep", status="Complete")
        story = add_story(self.root, "story-002-newly", depends=dependency)
        write(
            self.root,
            "production/session-state/story-triage.json",
            json.dumps(
                {
                    "date": "2026-12-13",
                    "scope": "all",
                    "stories": {
                        story: {
                            "status": "ready",
                            "startable": False,
                            "dependencies": {dependency: "in_progress"},
                            "adr_block": "",
                        }
                    },
                }
            ),
        )
        data = self.triage()
        self.assertEqual([entry["story"] for entry in data["start_now"]], [story])
        self.assertEqual(len(data["newly_ready"]), 1)
        self.assertEqual(data["newly_ready"][0]["story"], story)
        self.assertIn(dependency, data["newly_ready"][0]["reason"])
        self.assertIn("Complete", data["newly_ready"][0]["reason"])

    def test_empty_scope_is_a_message_not_a_clean_table(self):
        result = run_text(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no stories in scope", result.stdout)
        self.assertIn("production/epics/", result.stdout)
        self.assertNotIn("START NOW 0", result.stdout)
        self.assertNotIn("|", result.stdout)

    def test_ledger_adr_item_decides_instead_of_the_story_adr_field(self):
        add_adr(self.root, 4, "Proposed")
        story = add_story(self.root, "story-001-ledger", adr="ADR-0004")
        write(
            self.root,
            "production/story-readiness/story-001-ledger.json",
            json.dumps(
                {
                    "story": story,
                    "date": "2026-12-14",
                    "verdict": "READY",
                    "items": [
                        {
                            "group": "Architecture Completeness",
                            "check": "ADR status",
                            "status": "pass",
                            "evidence": "ADR-0004 Accepted",
                            "fix": "",
                        }
                    ],
                }
            ),
        )
        data = self.triage()
        self.assertEqual([entry["story"] for entry in data["start_now"]], [story])
        self.assertEqual(data["wait"], [])

    def test_must_have_sorts_before_should_have(self):
        should = add_story(self.root, "story-001-should")
        must = add_story(self.root, "story-002-must")
        add_plan(self.root, [must], [should])
        data = self.triage("--scope", "sprint")
        self.assertEqual(
            [entry["story"] for entry in data["start_now"]], [must, should]
        )
        self.assertEqual(data["start_now"][0]["priority"], "must-have")
        self.assertEqual(data["start_now"][1]["priority"], "should-have")

    def test_sprint_status_done_excludes_story(self):
        story = add_story(self.root, "story-001-machine", status="Not Started")
        write(
            self.root,
            "production/sprint-status.yaml",
            "sprint: 1\n"
            "stories:\n"
            f"  - file: \"{story}\"\n"
            "    priority: must-have\n"
            "    status: done\n",
        )
        data = self.triage()
        self.assertEqual(data["start_now"], [])
        self.assertEqual([entry["story"] for entry in data["done_in_review"]], [story])
        self.assertEqual(data["counts"]["done"], 1)

    def test_run_keeps_its_state_for_the_next_triage(self):
        add_story(self.root, "story-001-ready")
        data = self.triage()
        state = json.loads(
            (self.root / "production/session-state/story-triage.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(data["state"], "production/session-state/story-triage.json")
        self.assertTrue(
            state["stories"]["production/epics/core/story-001-ready.md"]["startable"]
        )


if __name__ == "__main__":
    unittest.main()
