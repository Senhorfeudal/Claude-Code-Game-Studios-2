"""Draft ADR revisions for /propagate-design-change.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_update_draft.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-update-draft.py"

GDD = "design/gdd/combat.md"
ADR_1 = "docs/architecture/adr-0001-hitbox.md"
ADR_2 = "docs/architecture/adr-0002-damage.md"
ADR_3 = "docs/architecture/adr-0003-turn-order.md"
REPORT = "report.md"

REPORT_TEXT = """## Design Change Impact Report
GDD: design/gdd/combat.md
Date: 2026-12-14
Changes detected: 2 sections changed
ADRs referencing this GDD: 3

### Not Affected
### ADR-0001: Hitbox model
Status: Still Valid
What the ADR assumed about this GDD:
  "one hitbox per attack"
What the GDD now says:
  "one hitbox per attack"
Assessment:
  the decision still holds
Recommended action:
  Keep as-is

### Needs Review (1)
### ADR-0002: Damage formula
Status: Needs Review
What the ADR assumed about this GDD:
  "Damage per hit is 10."
What the GDD now says:
  "Damage per hit is 25."
Assessment:
  the ADR cites the old value
Recommended action:
  Review and update

### Likely Superseded (1)
### ADR-0003: Turn order
Status: Likely Superseded
What the ADR assumed about this GDD:
  "Turn order is 3."
What the GDD now says:
  "Turn order is 4."
Assessment:
  the change contradicts the decision
Recommended action:
  Mark Superseded and write a new ADR
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(root: Path) -> None:
    write(root, GDD, "# Combat\n\n## Damage\n\nDamage per hit is 25.\n\n## Turn Order\n\nTurn order is 4.\n")
    write(root, REPORT, REPORT_TEXT)
    write(
        root,
        ADR_1,
        "# ADR-0001: Hitbox model\n\n## Status\n\nAccepted\n\n"
        "## Decision\n\nOne hitbox per attack.\n",
    )
    write(
        root,
        ADR_2,
        "# ADR-0002: Damage formula\n\n## Status\n\nAccepted\n\n"
        "## Context\n\nDamage per hit is 10 for the base attack.\n\n"
        "## Decision\n\nThe combat loop uses Damage per hit is 10. as the base value.\n\n"
        "## Consequences\n\nTuning keeps the 10 value.\n\n"
        "## ADR Dependencies\n\n| Field | Value |\n|-------|-------|\n| **Depends On** | None |\n\n"
        "## GDD Requirements Addressed\n\n"
        "| GDD System | Requirement | How This ADR Addresses It |\n"
        "|------------|-------------|--------------------------|\n"
        "| combat.md | Damage per hit is 10. | Uses the base value. |\n",
    )
    write(
        root,
        ADR_3,
        "# ADR-0003: Turn order\n\n## Status\n\nAccepted\n\n"
        "## Decision\n\nTurn order is 3 per round.\n\n"
        "## GDD Requirements Addressed\n\n"
        "| GDD System | Requirement | How This ADR Addresses It |\n"
        "|------------|-------------|--------------------------|\n"
        "| combat.md | Turn order is 3. | Round-based turns. |\n",
    )


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
    )


def draft(root: Path, *args: str) -> dict:
    result = run(root, "--report", REPORT, "--json", *args)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def by_adr(data: dict, adr: str) -> dict:
    return next(item for item in data["adrs"] if item["adr"] == adr)


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


class AdrUpdateDraftTests(unittest.TestCase):
    def test_needs_review_drafts_number_edits(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            data = draft(root, "--adr", ADR_2)
            self.assertEqual([item["adr"] for item in data["adrs"]], ["ADR-0002"])
            result = by_adr(data, "ADR-0002")
            self.assertEqual(result["status"], "Needs Review")
            self.assertTrue(result["rows"])
            lines = (root / ADR_2).read_text(encoding="utf-8").splitlines()
            for row in result["rows"]:
                self.assertEqual(lines[row["line"] - 1], row["before"])
                self.assertIn("25", row["after"])
                self.assertIn("10 → 25", row["why"])
            sections = {row["section"] for row in result["rows"]}
            self.assertIn("Context", sections)
            self.assertIn("GDD Requirements Addressed", sections)
            text = run(root, "--report", REPORT).stdout
            self.assertIn("| Section | Line | Before (quoted) | After (proposed) | Why |", text)

    def test_likely_superseded_includes_status_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            data = draft(root)
            result = by_adr(data, "ADR-0003")
            self.assertEqual(result["status"], "Likely Superseded")
            status_rows = [row for row in result["rows"] if row["section"] == "Status"]
            self.assertEqual(len(status_rows), 1)
            self.assertEqual(status_rows[0]["before"], "Accepted")
            self.assertEqual(status_rows[0]["after"], "Superseded by ADR-XXXX")
            number_rows = [row for row in result["rows"] if "3 → 4" in row["why"]]
            self.assertTrue(number_rows)

    def test_still_valid_is_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            data = draft(root)
            result = by_adr(data, "ADR-0001")
            self.assertEqual(result["status"], "Still Valid")
            self.assertEqual(result["rows"], [])
            self.assertEqual(result["message"], "no revision needed")
            text = run(root, "--report", REPORT).stdout
            self.assertIn("no revision needed", text)

    def test_out_to_adr_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            result = run(root, "--report", REPORT, "--out", ADR_2)
            self.assertEqual(result.returncode, 2)
            self.assertIn("--out", result.stderr)
            self.assertIn("ADR", result.stderr)
            self.assertFalse((root / ADR_2).read_text(encoding="utf-8").endswith("draft\n"))

    def test_adr_only_mode_uses_the_change_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            git(root, "init")
            git(root, "config", "user.email", "test@example.com")
            git(root, "config", "user.name", "ADR Draft Test")
            git(root, "config", "commit.gpgsign", "false")
            write(root, GDD, "# Combat\n\n## Damage\n\nDamage per hit is 10.\n")
            write(
                root,
                ADR_2,
                "# ADR-0002: Damage formula\n\n## Status\n\nAccepted\n\n"
                "## Decision\n\nDamage is 10 per hit.\n\n"
                "## GDD Requirements Addressed\n\n"
                "| GDD System | Requirement | How This ADR Addresses It |\n"
                "|------------|-------------|--------------------------|\n"
                "| combat.md | Damage per hit is 10. | Uses the base value. |\n",
            )
            git(root, "add", "-A")
            git(root, "commit", "-m", "one")
            write(root, GDD, "# Combat\n\n## Damage\n\nDamage per hit is 25.\n")
            git(root, "add", "-A")
            git(root, "commit", "-m", "two")
            result = run(root, "--adr", ADR_2, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            rows = data["adrs"][0]["rows"]
            self.assertTrue(rows)
            self.assertTrue(any("25" in row["after"] for row in rows))


if __name__ == "__main__":
    unittest.main()
