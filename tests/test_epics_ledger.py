"""Epic ledger diff, status and index check for /create-epics.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_epics_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/epics-ledger.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_ledger(root: Path, slug: str, date: str, requirements: list[dict], **extra) -> Path:
    payload = {
        "epic": slug,
        "layer": "Core",
        "system": slug.title(),
        "gdd": f"design/gdd/{slug}.md",
        "status": "Ready",
        "adrs": [],
        "requirements": requirements,
        "stories": 0,
        "date": date,
        "verdict": "COMPLETE",
        **extra,
    }
    return write(root, f"production/epics/{slug}/epic-ledger.json", json.dumps(payload))


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(*args: str) -> dict:
    result = run(*args, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class EpicsLedgerTests(unittest.TestCase):
    def test_diff_classifies_covered_and_untraced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write_ledger(
                root,
                "combat",
                "2026-12-01",
                [
                    {"tr": "TR-combat-001", "status": "covered", "adr": "ADR-0003", "first_seen": "2026-11-01"},
                    {"tr": "TR-combat-002", "status": "untraced", "runs_open": 2, "first_seen": "2026-11-05"},
                    {"tr": "TR-combat-003", "status": "covered", "adr": "ADR-0003"},
                    {"tr": "TR-combat-004", "status": "untraced", "runs_open": 1},
                ],
            )
            new = write(
                root,
                "production/epics/combat/epic-ledger-next.json",
                json.dumps(
                    {
                        "epic": "combat",
                        "date": "2026-12-14",
                        "requirements": [
                            {"tr": "TR-combat-001", "status": "untraced", "reason": "ADR-0003 superseded"},
                            {"tr": "TR-combat-002", "status": "covered", "adr": "ADR-0007"},
                            {"tr": "TR-combat-003", "status": "covered", "adr": "ADR-0003"},
                            {"tr": "TR-combat-005", "status": "untraced", "reason": "no ADR"},
                        ],
                    }
                ),
            )

            data = run_json("diff", str(new), "--previous", str(previous))
            transitions = {item["tr"]: item["transition"] for item in data["requirements"]}
            self.assertEqual(transitions["TR-combat-001"], "reopened")
            self.assertEqual(transitions["TR-combat-002"], "resolved")
            self.assertEqual(transitions["TR-combat-003"], "unchanged")
            self.assertEqual(transitions["TR-combat-005"], "new")
            self.assertEqual(data["counts"]["reopened"], 1)
            self.assertEqual(data["counts"]["new"], 1)
            self.assertEqual(data["counts"]["resolved"], 2)

            written = run("diff", str(new), "--previous", str(previous), "--write")
            self.assertEqual(written.returncode, 0, written.stderr)
            enriched = json.loads(new.read_text(encoding="utf-8"))
            by_tr = {item["tr"]: item for item in enriched["requirements"]}
            self.assertEqual(by_tr["TR-combat-001"]["first_seen"], "2026-11-01")
            self.assertEqual(by_tr["TR-combat-001"]["runs_open"], 1)
            self.assertEqual(by_tr["TR-combat-002"]["first_seen"], "2026-11-05")
            self.assertEqual(by_tr["TR-combat-002"]["runs_open"], 0)
            self.assertEqual(by_tr["TR-combat-005"]["runs_open"], 1)
            resolved = {entry["tr"] for entry in enriched.get("resolved", [])}
            self.assertIn("TR-combat-004", resolved)

    def test_status_lists_untraced_requirements(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root,
                "combat",
                "2026-12-14",
                [
                    {"tr": "TR-combat-001", "status": "covered", "adr": "ADR-0003"},
                    {"tr": "TR-combat-002", "status": "untraced", "reason": "no ADR"},
                ],
            )
            write_ledger(
                root,
                "ui",
                "2026-12-14",
                [{"tr": "TR-ui-001", "status": "covered", "adr": "ADR-0004"}],
            )

            data = run_json("status", "--root", str(root))
            epics = {row["epic"]: row["untraced"] for row in data["epics"]}
            self.assertEqual(epics, {"combat": ["TR-combat-002"]})
            self.assertEqual(data["total_untraced"], 1)

            text = run("status", "--root", str(root)).stdout
            self.assertIn("TR-combat-002", text)
            self.assertNotIn("TR-ui-001", text)

    def test_index_check_flags_missing_and_duplicate_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "production/epics/combat/EPIC.md", "# Epic: Combat\n")
            write(root, "production/epics/combat/story-001-hit.md", "# Story\n")
            write(root, "production/epics/ui/EPIC.md", "# Epic: UI\n")
            write(
                root,
                "production/epics/index.md",
                "\n".join(
                    [
                        "# Epics Index",
                        "",
                        "| Epic | Layer | System | GDD | Stories | Status |",
                        "|------|-------|--------|-----|---------|--------|",
                        "| combat | Core | Combat | design/gdd/combat.md | 2 stories | Ready |",
                        "| combat | Core | Combat | design/gdd/combat.md | 2 stories | Ready |",
                        "| ghost | Core | Ghost | design/gdd/ghost.md | Not yet created | Ready |",
                        "",
                    ]
                ),
            )

            data = run_json("check-index", "--root", str(root))
            checks = {problem["check"] for problem in data["problems"]}
            self.assertIn("missing-row", checks)
            self.assertIn("duplicate-row", checks)
            self.assertIn("missing-folder", checks)
            self.assertIn("stories-mismatch", checks)
            missing = [problem for problem in data["problems"] if problem["check"] == "missing-row"]
            self.assertEqual([problem["epic"] for problem in missing], ["ui"])

    def test_index_check_accepts_matching_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "production/epics/combat/EPIC.md", "# Epic: Combat\n")
            write(
                root,
                "production/epics/index.md",
                "\n".join(
                    [
                        "# Epics Index",
                        "",
                        "| Epic | Layer | System | GDD | Stories | Status |",
                        "|------|-------|--------|-----|---------|--------|",
                        "| combat | Core | Combat | design/gdd/combat.md | Not yet created | Ready |",
                        "",
                    ]
                ),
            )

            data = run_json("check-index", "--root", str(root))
            self.assertEqual(data["problems"], [])
            self.assertEqual(data["rows"], 1)
            self.assertEqual(data["folders"], 1)


    def test_scan_builds_the_ledger_from_the_epic(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "docs/architecture/adr-0003-combat.md", "# ADR-0003\n\n## Status\nAccepted\n")
            write(root, "docs/architecture/adr-0004-ai.md", "# ADR-0004\n\n## Status\nProposed\n")
            write(root, "production/epics/combat/story-001.md", "# story\n")
            write(
                root,
                "production/epics/combat/EPIC.md",
                "# Epic: Combat\n\n"
                "> **Layer**: Core\n"
                "> **GDD**: design/gdd/combat.md\n"
                "> **Status**: Ready\n"
                "> **Stories**: 1\n\n"
                "## Governing ADRs\n"
                "| ADR | Decision Summary | Engine Risk |\n"
                "|---|---|---|\n"
                "| ADR-0003: hitbox | one line | LOW |\n\n"
                "## GDD Requirements\n"
                "| TR-ID | Requirement | ADR Coverage |\n"
                "|-------|-------------|--------------|\n"
                "| TR-combat-001 | hitbox | ADR-0003 ✅ |\n"
                "| TR-combat-002 | aim | ❌ No ADR (ADR-0004 Proposed) |\n",
            )
            result = run("scan", "--root", str(root), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            ledger = json.loads(
                (root / "production/epics/combat/epic-ledger.json").read_text(encoding="utf-8")
            )
            self.assertEqual(ledger["epic"], "combat")
            self.assertEqual(ledger["system"], "Combat")
            self.assertEqual(ledger["stories"], 1)
            self.assertIn("ADR-0003", ledger["adrs"])
            statuses = {item["tr"]: item["status"] for item in ledger["requirements"]}
            self.assertEqual(
                statuses, {"TR-combat-001": "covered", "TR-combat-002": "untraced"}
            )

    def test_scan_without_epics_is_not_assessed(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = run("scan", "--root", temporary)
            self.assertEqual(result.returncode, 2)
            self.assertIn("NOT ASSESSED", result.stdout)


if __name__ == "__main__":
    unittest.main()
