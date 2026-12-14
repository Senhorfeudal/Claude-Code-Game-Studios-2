"""ADR ledger: scan, diff and status over docs/architecture/adr-*.md.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-ledger.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def adr(
    number: str,
    title: str,
    status: str = "Proposed",
    last_verified: str = "2026-12-01",
    depends: str = "None",
    tr: str = "TR-combat-001",
    layer: str = "Foundation",
) -> str:
    return f"""# ADR-{number}: {title}

## Status
{status}

## Date
2026-01-02

## Last Verified
{last_verified}

## Engine Compatibility

| Field | Value |
|-------|-------|
| **Engine** | Web |
| **Layer** | {layer} |

## ADR Dependencies

| Field | Value |
|-------|-------|
| **Depends On** | {depends} |
| **Enables** | None |
| **Blocks** | None |

## GDD Requirements Addressed

| GDD System | Requirement | How This ADR Addresses It |
|------------|-------------|--------------------------|
| combat.md | {tr} | hitbox |
"""


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(cwd) if cwd else None,
    )


def run_json(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(*args, "--json", "--root", str(root))
    return result, json.loads(result.stdout or "{}")


class AdrLedgerTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        write(
            root, "docs/architecture/adr-0001-event-bus.md",
            adr("0001", "Event bus", status="Accepted", last_verified="2000-01-01"),
        )
        write(
            root, "docs/architecture/adr-0002-inventory.md",
            adr("0002", "Inventory", status="Proposed", tr="TR-inventory-001"),
        )
        write(
            root, "docs/architecture/adr-0002-inventory-dup.md",
            adr("0002", "Inventory again", status="Proposed"),
        )
        write(
            root, "docs/architecture/adr-0005-missing-status.md",
            adr("0005", "No status", status="", depends="ADR-0001 (must be Accepted)"),
        )
        write(
            root, "docs/architecture/adr-0006-superseded.md",
            adr("0006", "Superseded", status="Superseded by ADR-0005"),
        )
        write(
            root, "docs/architecture/adr-0007-orphan.md",
            adr("0007", "Orphan", status="Superseded"),
        )

    def test_scan_builds_the_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result, data = run_json(root, "scan")
            self.assertEqual(result.returncode, 0, result.stderr)
            entries = data["adrs"]
            self.assertEqual(
                [entry["id"] for entry in entries],
                ["ADR-0001", "ADR-0002", "ADR-0002", "ADR-0005", "ADR-0006", "ADR-0007"],
            )
            first = entries[0]
            self.assertEqual(first["file"], "docs/architecture/adr-0001-event-bus.md")
            self.assertEqual(first["title"], "Event bus")
            self.assertEqual(first["status"], "Accepted")
            self.assertEqual(first["date"], "2026-01-02")
            self.assertEqual(first["last_verified"], "2000-01-01")
            self.assertEqual(first["layer"], "Foundation")
            self.assertEqual(first["depends_on"], [])
            self.assertIsNone(first["supersedes"])
            self.assertEqual(first["requirements"], ["TR-combat-001"])
            missing_status = entries[3]
            self.assertEqual(missing_status["status"], "")
            self.assertEqual(missing_status["depends_on"], ["ADR-0001"])
            self.assertEqual(missing_status["supersedes"], "ADR-0006")
            self.assertIsNone(entries[4]["supersedes"])

    def test_status_reports_proposed_missing_duplicates_gaps_and_stale(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            result, data = run_json(root, "status")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["adrs"], 6)
            self.assertIn("ADR-0002", data["proposed"])
            self.assertIn("ADR-0005", data["no_status"])
            self.assertIn("ADR-0001", [item["id"] for item in data["stale"]])
            self.assertEqual(
                data["duplicates"],
                {
                    "ADR-0002": [
                        "docs/architecture/adr-0002-inventory-dup.md",
                        "docs/architecture/adr-0002-inventory.md",
                    ]
                },
            )
            self.assertEqual(data["gaps"], ["ADR-0003", "ADR-0004"])
            self.assertEqual(data["superseded_without_successor"], ["ADR-0007"])

    def test_scan_write_saves_the_same_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            _, data = run_json(root, "scan")
            written = run("scan", "--write", "--root", str(root))
            self.assertEqual(written.returncode, 0, written.stderr)
            saved = json.loads(
                (root / "docs/architecture/adr-ledger.json").read_text(encoding="utf-8")
            )
            self.assertEqual(saved, data)
            self.assertIn("Wrote docs/architecture/adr-ledger.json", written.stdout)

    def test_diff_classifies_status_change_stale_removed_and_new(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root, "docs/architecture/adr-0001-event-bus.md",
                adr("0001", "Event bus", status="Accepted", last_verified="2000-01-01"),
            )
            write(
                root, "docs/architecture/adr-0002-inventory.md",
                adr("0002", "Inventory", status="Proposed"),
            )
            write(
                root, "docs/architecture/adr-0009-old.md",
                adr("0009", "Old", status="Deprecated"),
            )
            self.assertEqual(run("scan", "--write", "--root", str(root)).returncode, 0)
            write(
                root, "docs/architecture/adr-0002-inventory.md",
                adr("0002", "Inventory", status="Accepted"),
            )
            (root / "docs/architecture/adr-0009-old.md").unlink()
            write(
                root, "docs/architecture/adr-0008-new.md",
                adr("0008", "New", status="Proposed"),
            )
            scan = run("scan", "--json", "--root", str(root))
            new_path = write(root, "adr-ledger-new.json", scan.stdout)
            previous = root / "docs/architecture/adr-ledger.json"
            diff = run(
                "diff", str(new_path), "--previous", str(previous), "--json"
            )
            self.assertEqual(diff.returncode, 0, diff.stderr)
            data = json.loads(diff.stdout)
            rows = {row["id"]: row for row in data["entries"]}
            self.assertEqual(rows["ADR-0002"]["transition"], "status-changed")
            self.assertEqual(rows["ADR-0002"]["previous_status"], "Proposed")
            self.assertEqual(rows["ADR-0002"]["status"], "Accepted")
            self.assertEqual(rows["ADR-0001"]["transition"], "stale")
            self.assertEqual(rows["ADR-0008"]["transition"], "new")
            self.assertEqual(rows["ADR-0009"]["transition"], "removed")
            self.assertEqual(data["ledger"]["counts"]["status-changed"], 1)
            markdown = run("diff", str(new_path), "--previous", str(previous))
            self.assertIn("STATUS-CHANGED", markdown.stdout)
            self.assertIn("Proposed → Accepted", markdown.stdout)
            self.assertIn("REMOVED", markdown.stdout)


if __name__ == "__main__":
    unittest.main()
