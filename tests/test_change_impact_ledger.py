"""Change impact ledger for /propagate-design-change.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_change_impact_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/change-impact-ledger.py"
GDD = "design/gdd/combat-system.md"


def write_json(root: Path, name: str, data: dict) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def row(adr: str, status: str = "needs-review", **extra) -> dict:
    return {
        "adr": adr,
        "title": f"{adr} title",
        "status": status,
        "action": "update",
        "resolved": "no",
        **extra,
    }


def scan(date: str, adrs: list[dict], gdd: str = GDD) -> dict:
    return {"gdd": gdd, "date": date, "adrs": adrs}


def ledger(root: Path, *scans: dict) -> Path:
    return write_json(root, "docs/architecture/change-impact-ledger.json", {"scans": list(scans)})


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )


def diff_json(root: Path, new: Path, *args: str) -> dict:
    result = run(root, "diff", str(new), "--json", *args)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class ChangeImpactLedgerTests(unittest.TestCase):
    def test_new_rows_start_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            new = write_json(
                root,
                "scan.json",
                scan("2026-12-14", [row("ADR-0001"), row("ADR-0002", status="still-valid")]),
            )
            data = diff_json(root, new)
            rows = {item["adr"]: item for item in data["scan"]["adrs"]}
            self.assertEqual(data["counts"]["new"], 2)
            self.assertEqual(rows["ADR-0001"]["scans_open"], 1)
            self.assertEqual(rows["ADR-0002"]["scans_open"], 0)
            self.assertEqual(rows["ADR-0001"]["first_seen"], "2026-12-14")

    def test_recurring_increments_scans_open_and_keeps_first_seen(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(root, scan("2026-12-01", [row("ADR-0001", first_seen="2026-11-01", scans_open=2)]))
            new = write_json(root, "scan.json", scan("2026-12-14", [row("ADR-0001")]))
            data = diff_json(root, new)
            item = data["scan"]["adrs"][0]
            self.assertEqual(data["counts"]["recurring"], 1)
            self.assertEqual(item["scans_open"], 3)
            self.assertEqual(item["first_seen"], "2026-11-01")

    def test_reopened_from_still_valid_or_resolved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                scan(
                    "2026-12-01",
                    [
                        row("ADR-0001", status="still-valid"),
                        row("ADR-0002", resolved="yes"),
                    ],
                ),
            )
            new = write_json(root, "scan.json", scan("2026-12-14", [row("ADR-0001"), row("ADR-0002")]))
            data = diff_json(root, new)
            self.assertEqual(data["counts"]["reopened"], 2)
            self.assertEqual({item["scans_open"] for item in data["scan"]["adrs"]}, {1})

    def test_resolved_explicit_and_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                scan(
                    "2026-12-01",
                    [row("ADR-0001"), row("ADR-0002", status="likely-superseded")],
                ),
            )
            new = write_json(root, "scan.json", scan("2026-12-14", [row("ADR-0001", resolved="yes")]))
            data = diff_json(root, new)
            rows = {item["adr"]: item for item in data["scan"]["adrs"]}
            self.assertEqual(data["counts"]["resolved"], 2)
            self.assertEqual(rows["ADR-0001"]["scans_open"], 0)
            self.assertEqual(rows["ADR-0002"]["resolved"], "yes")
            self.assertEqual(rows["ADR-0002"]["resolved_in"], "2026-12-14")
            self.assertEqual(rows["ADR-0002"]["scans_open"], 0)

    def test_write_merges_the_scan_into_the_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                scan(
                    "2026-12-01",
                    [row("ADR-0001", first_seen="2026-11-01", scans_open=1)],
                ),
            )
            new = write_json(root, "scan.json", scan("2026-12-14", [row("ADR-0001", status="still-valid")]))
            result = run(root, "diff", str(new), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Wrote", result.stdout)
            stored = json.loads((root / "docs/architecture/change-impact-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(len(stored["scans"]), 2)
            item = stored["scans"][-1]["adrs"][0]
            self.assertEqual(item["transition"], "resolved")
            self.assertEqual(item["first_seen"], "2026-11-01")
            self.assertEqual(item["scans_open"], 0)

    def test_diff_accepts_the_ledger_itself(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = ledger(
                root,
                scan("2026-12-01", [row("ADR-0001", scans_open=1)]),
                scan("2026-12-14", [row("ADR-0001")]),
            )
            result = run(root, "diff", str(path), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(stored["scans"][-1]["adrs"][0]["transition"], "recurring")
            self.assertEqual(stored["scans"][-1]["adrs"][0]["scans_open"], 2)

    def test_status_lists_unresolved_rows_across_scans(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                scan("2026-12-01", [row("ADR-0001", scans_open=1), row("ADR-0002", scans_open=1)]),
                scan(
                    "2026-12-14",
                    [
                        row("ADR-0001", scans_open=2),
                        row("ADR-0002", resolved="yes"),
                        row("ADR-0003", status="still-valid"),
                    ],
                ),
            )
            result = run(root, "status", "--json", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual([item["adr"] for item in data["open"]], ["ADR-0001"])
            self.assertEqual(data["open"][0]["gdd"], GDD)
            self.assertEqual(data["open"][0]["scans_open"], 2)
            human = run(root, "status", "--root", str(root))
            self.assertIn("1 unresolved", human.stdout)
            self.assertIn("ADR-0001", human.stdout)
            self.assertIn(GDD, human.stdout)


if __name__ == "__main__":
    unittest.main()
