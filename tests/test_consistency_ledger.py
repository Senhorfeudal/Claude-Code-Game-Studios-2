"""Consistency ledger for /consistency-check.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_consistency_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/consistency-ledger.py"
LEDGER = "design/registry/consistency-ledger.json"
COMBAT = "design/gdd/combat.md"
ECONOMY = "design/gdd/economy.md"


def conflict(
    entity: str,
    kind: str = "value-mismatch",
    gdds: list[str] | None = None,
    severity: str = "warning",
    status: str = "open",
    **extra,
) -> dict:
    return {
        "entity": entity,
        "kind": kind,
        "gdds": gdds or [COMBAT, ECONOMY],
        "values": {},
        "severity": severity,
        "status": status,
        "resolution": "",
        **extra,
    }


def write_json(root: Path, name: str, data: dict) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def ledger(root: Path, date: str, *conflicts: dict) -> Path:
    return write_json(root, LEDGER, {"date": date, "conflicts": list(conflicts)})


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


class ConsistencyLedgerTests(unittest.TestCase):
    def test_new_conflicts_start_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            new = write_json(
                root,
                "run.json",
                {
                    "date": "2026-12-14",
                    "conflicts": [
                        conflict("goblin", severity="blocking"),
                        conflict("potion", kind="duplicate", status="resolved"),
                    ],
                },
            )
            data = diff_json(root, new)
            rows = {row["entity"]: row for row in data["conflicts"]}
            self.assertEqual(data["counts"]["new"], 2)
            self.assertEqual(rows["goblin"]["runs_open"], 1)
            self.assertEqual(rows["goblin"]["first_seen"], "2026-12-14")
            self.assertEqual(rows["potion"]["runs_open"], 0)
            self.assertEqual(data["open"], {"blocking": 1, "warning": 0})

    def test_recurring_increments_runs_open_and_keeps_first_seen(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                "2026-12-01",
                conflict("goblin", first_seen="2026-11-01", runs_open=2),
            )
            new = write_json(
                root, "run.json", {"date": "2026-12-14", "conflicts": [conflict("goblin")]}
            )
            data = diff_json(root, new)
            row = data["conflicts"][0]
            self.assertEqual(data["counts"]["recurring"], 1)
            self.assertEqual(row["runs_open"], 3)
            self.assertEqual(row["first_seen"], "2026-11-01")

    def test_reopened_from_resolved_or_waived(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                "2026-12-01",
                conflict("goblin", status="resolved"),
                conflict("potion", status="waived", runs_open=0),
            )
            new = write_json(
                root,
                "run.json",
                {
                    "date": "2026-12-14",
                    "conflicts": [conflict("goblin"), conflict("potion")],
                },
            )
            data = diff_json(root, new)
            self.assertEqual(data["counts"]["reopened"], 2)
            self.assertEqual({row["runs_open"] for row in data["conflicts"]}, {1})

    def test_resolved_explicit_and_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                "2026-12-01",
                conflict("goblin", first_seen="2026-11-20", runs_open=2),
                conflict("potion", kind="stale-reference", runs_open=1),
            )
            new = write_json(
                root,
                "run.json",
                {
                    "date": "2026-12-14",
                    "conflicts": [conflict("goblin", status="resolved")],
                },
            )
            data = diff_json(root, new)
            rows = {row["entity"]: row for row in data["conflicts"]}
            self.assertEqual(data["counts"]["resolved"], 2)
            self.assertEqual(rows["goblin"]["runs_open"], 0)
            self.assertEqual(rows["potion"]["status"], "resolved")
            self.assertIn("2026-12-14", rows["potion"]["resolution"])
            self.assertEqual(rows["potion"]["first_seen"], "2026-12-01")

    def test_write_persists_the_enriched_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(root, "2026-12-01", conflict("goblin", runs_open=1))
            new = write_json(
                root,
                "design/registry/consistency-ledger.next.json",
                {"date": "2026-12-14", "conflicts": [conflict("goblin")]},
            )
            result = run(root, "diff", str(new), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RECURRING 1", result.stdout)
            self.assertIn("Wrote", result.stdout)
            stored = json.loads((root / LEDGER).read_text(encoding="utf-8"))
            self.assertEqual(stored["conflicts"][0]["transition"], "recurring")
            self.assertEqual(stored["conflicts"][0]["runs_open"], 2)
            enriched = json.loads(new.read_text(encoding="utf-8"))
            self.assertEqual(enriched["conflicts"][0]["transition"], "recurring")

    def test_status_lists_blocking_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger(
                root,
                "2026-12-14",
                conflict("potion", severity="warning", runs_open=5),
                conflict("goblin", severity="blocking", runs_open=1, first_seen="2026-12-01"),
                conflict("slime", severity="blocking", status="resolved"),
            )
            result = run(root, "status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual([row["entity"] for row in data["open"]], ["goblin", "potion"])
            self.assertEqual(data["blocking"], 1)
            self.assertEqual(data["open"][0]["age_days"], 13)
            human = run(root, "status", "--root", str(root))
            self.assertIn("2 open: 1 blocking, 1 warning", human.stdout)
            self.assertLess(human.stdout.index("goblin"), human.stdout.index("potion"))
            self.assertIn("age 13 day(s)", human.stdout)


if __name__ == "__main__":
    unittest.main()
