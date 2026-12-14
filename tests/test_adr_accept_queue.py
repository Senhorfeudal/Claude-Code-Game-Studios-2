"""ADR acceptance queue for /architecture-decision.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_accept_queue.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-accept-queue.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def adr_text(
    number: str = "0003",
    title: str = "Hitbox",
    status: str = "Proposed",
    depends: str = "None",
    decision: str = "Use circles.",
    include_decision: bool = True,
    gdd: str = "combat.md",
    tr: str = "TR-combat-001",
    include_gdd: bool = True,
    validation: str = "- Hits match the animation frame.",
    include_validation: bool = True,
) -> str:
    decision_block = f"## Decision\n\n{decision}\n\n" if include_decision else ""
    gdd_block = (
        "## GDD Requirements Addressed\n\n"
        "| GDD System | Requirement | How This ADR Addresses It |\n"
        "|------------|-------------|--------------------------|\n"
        f"| {gdd} | {tr} | circles |\n\n"
        if include_gdd
        else ""
    )
    validation_block = f"## Validation Criteria\n{validation}\n" if include_validation else ""
    return f"""# ADR-{number}: {title}

## Status
{status}

## ADR Dependencies

| Field | Value |
|-------|-------|
| **Depends On** | {depends} |
| **Enables** | None |
| **Blocks** | None |

{decision_block}{gdd_block}{validation_block}"""


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(root, "--json", *args)
    return result, json.loads(result.stdout or "{}")


class AdrAcceptQueueTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def add_adr(self, text: str, number: str = "0003", slug: str = "hitbox") -> Path:
        return write(self.root, f"docs/architecture/adr-{number}-{slug}.md", text)

    def test_ready_adr_lists_blocked_stories(self):
        self.add_adr(adr_text())
        write(self.root, "production/epics/core/story-001.md", "# Story\n\nBlocked pending ADR-0003.\n")
        write(self.root, "production/epics/core/story-002.md", "# Story\n\nADR-0003 unblocks this.\n")
        write(self.root, "production/epics/core/story-003.md", "# Story\n\nNo architecture dependency.\n")
        result, data = run_json(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = data["queue"][0]
        self.assertEqual(entry["id"], "ADR-0003")
        self.assertEqual(entry["title"], "Hitbox")
        self.assertEqual(entry["state"], "READY TO ACCEPT")
        self.assertEqual(entry["story_count"], 2)
        self.assertEqual(entry["requirements"], ["TR-combat-001"])
        text = run(self.root).stdout
        self.assertIn("READY TO ACCEPT", text)
        self.assertIn("stories 2", text)

    def test_blocked_by_another_proposed_adr(self):
        self.add_adr(adr_text(number="0002", title="Inventory"), "0002", "inventory")
        self.add_adr(
            adr_text(number="0005", title="Storage", depends="ADR-0002"), "0005", "storage"
        )
        _, data = run_json(self.root)
        entry = next(item for item in data["queue"] if item["id"] == "ADR-0005")
        self.assertTrue(entry["state"].startswith("BLOCKED BY"), entry["state"])
        self.assertEqual(entry["blocked_by"], [{"id": "ADR-0002", "status": "Proposed"}])

    def test_incomplete_adr_names_the_missing_section(self):
        self.add_adr(adr_text(number="0007", title="Aim", include_decision=False), "0007", "aim")
        _, data = run_json(self.root)
        entry = next(item for item in data["queue"] if item["id"] == "ADR-0007")
        self.assertTrue(entry["state"].startswith("INCOMPLETE"), entry["state"])
        self.assertIn("Decision", entry["missing"])

    def test_accepted_adr_is_listed_after_the_queue(self):
        self.add_adr(
            adr_text(number="0001", title="Event bus", status="Accepted"), "0001", "event-bus"
        )
        _, data = run_json(self.root)
        self.assertEqual(data["queue"], [])
        self.assertEqual(data["accepted_adrs"], ["ADR-0001"])
        text = run(self.root).stdout
        self.assertIn("Accepted (1): ADR-0001 Event bus", text)

    def test_queue_orders_ready_by_stories_then_blocked_then_incomplete(self):
        self.add_adr(adr_text(number="0003", title="Hitbox"), "0003", "hitbox")
        write(self.root, "production/epics/story-003.md", "# Story\n\nADR-0003\n")
        self.add_adr(adr_text(number="0004", title="Aim"), "0004", "aim")
        write(self.root, "production/epics/story-004a.md", "# Story\n\nADR-0004\n")
        write(self.root, "production/epics/story-004b.md", "# Story\n\nADR-0004\n")
        self.add_adr(adr_text(number="0002", title="Inventory"), "0002", "inventory")
        self.add_adr(
            adr_text(number="0005", title="Storage", depends="ADR-0002"), "0005", "storage"
        )
        self.add_adr(adr_text(number="0007", title="Aim", include_decision=False), "0007", "aim")
        _, data = run_json(self.root)
        self.assertEqual(
            [entry["id"] for entry in data["queue"]],
            ["ADR-0004", "ADR-0003", "ADR-0002", "ADR-0005", "ADR-0007"],
        )

    def test_strict_fails_only_a_ready_adr_without_validation_criteria(self):
        self.add_adr(adr_text(include_validation=False))
        strict, data = run_json(self.root, "--strict")
        self.assertEqual(strict.returncode, 1, strict.stdout)
        entry = data["queue"][0]
        self.assertEqual(entry["state"], "READY TO ACCEPT")
        self.assertEqual(entry["validation_criteria"], 0)
        self.assertTrue(data["strict_errors"])
        relaxed = run(self.root, "--json")
        self.assertEqual(relaxed.returncode, 0, relaxed.stdout)
        self.assertTrue(json.loads(relaxed.stdout)["strict_errors"])


if __name__ == "__main__":
    unittest.main()
