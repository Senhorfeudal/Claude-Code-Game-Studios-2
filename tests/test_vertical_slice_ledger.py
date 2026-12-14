"""Vertical slice ledger for /vertical-slice.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_vertical_slice_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/vertical-slice-ledger.py"


def make_run(**fields) -> dict:
    run = {
        "slice": "combat-loop",
        "date": "2026-12-14",
        "validation_question": "Does a player experience the core fantasy in 5 minutes?",
        "scope_items": [],
        "built_items": [],
        "playtests": [],
        "verdict": "NOT ASSESSED",
        "mode": "full",
    }
    run.update(fields)
    return run


def write_ledger(root: Path, name: str, runs: list[dict]) -> Path:
    path = root / "production/vertical-slices" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"slice": name, "runs": runs}), encoding="utf-8")
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def bullets(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if line.startswith("- ")]


class VerticalSliceLedgerTests(unittest.TestCase):
    def test_verdict_change_is_reported_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root,
                "combat-loop",
                [
                    make_run(date="2026-11-01", verdict="PROCEED", scope_items=["combat"], built_items=["combat"]),
                    make_run(
                        date="2026-12-14",
                        verdict="PIVOT",
                        scope_items=["combat"],
                        built_items=["combat"],
                        playtests=[{"date": "2026-12-13", "findings": "boss too hard"}],
                    ),
                ],
            )
            result = run("diff", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = bullets(result.stdout)
            self.assertEqual(lines[0], "- VERDICT CHANGED: PROCEED → PIVOT (regressed)")
            self.assertTrue(any(line.startswith("- PLAYTEST ADDED: 2026-12-13") for line in lines))

    def test_scope_item_added_and_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root,
                "combat-loop",
                [
                    make_run(date="2026-11-01", scope_items=["combat", "hud"], built_items=["combat"]),
                    make_run(date="2026-12-14", scope_items=["combat", "stealth"], built_items=["stealth"]),
                ],
            )
            result = run("diff", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("- SCOPE REMOVED: hud", result.stdout)
            self.assertIn("- SCOPE ADDED: stealth (built)", result.stdout)
            self.assertIn("- NO LONGER BUILT: combat", result.stdout)

    def test_item_built_and_playtest_added(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root,
                "combat-loop",
                [
                    make_run(
                        date="2026-11-01",
                        scope_items=["combat", "enemy ai"],
                        built_items=["combat"],
                        playtests=[{"date": "2026-11-01", "findings": "first session"}],
                    ),
                    make_run(
                        date="2026-12-14",
                        scope_items=["combat", "enemy ai"],
                        built_items=["combat", "enemy ai"],
                        playtests=[
                            {"date": "2026-11-01", "findings": "first session"},
                            {"date": "2026-12-14", "findings": "second session"},
                        ],
                    ),
                ],
            )
            result = run("diff", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("- BUILT: enemy ai", result.stdout)
            self.assertIn("- PLAYTEST ADDED: 2026-12-14", result.stdout)
            self.assertNotIn("PLAYTEST ADDED: 2026-11-01", result.stdout)

    def test_unbuilt_item_carries_first_seen_and_runs_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_ledger(
                root,
                "combat-loop",
                [
                    make_run(date="2026-11-01", scope_items=["combat", "enemy ai"], built_items=["combat"]),
                    make_run(date="2026-11-15", scope_items=["combat", "enemy ai"], built_items=["combat"]),
                    make_run(date="2026-12-14", scope_items=["combat", "enemy ai"], built_items=["combat"]),
                ],
            )
            result = run("diff", str(path), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                data["runs"][-1]["unbuilt_items"],
                [{"item": "enemy ai", "first_seen": "2026-11-01", "runs_open": 3}],
            )
            self.assertIn("OPEN enemy ai (3 run(s), first seen 2026-11-01)", result.stdout)

    def test_write_merges_a_single_run_into_the_slice_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = write_ledger(
                root,
                "combat-loop",
                [make_run(date="2026-11-01", scope_items=["combat", "enemy ai"], built_items=["combat"])],
            )
            new_run = root / "production/vertical-slices/new-run.json"
            new_run.write_text(
                json.dumps(make_run(date="2026-12-14", verdict="PROCEED", scope_items=["combat", "enemy ai"], built_items=["combat", "enemy ai"])),
                encoding="utf-8",
            )
            result = run("diff", str(new_run), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(ledger.read_text(encoding="utf-8"))
            self.assertEqual(len(data["runs"]), 2)
            self.assertEqual(data["runs"][-1]["verdict"], "PROCEED")
            self.assertEqual(data["runs"][-1]["unbuilt_items"], [])

    def test_status_shows_latest_run_per_slice(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(
                root,
                "combat-loop",
                [
                    make_run(date="2026-11-01", verdict="PROCEED", scope_items=["combat"], built_items=["combat"]),
                    make_run(
                        date="2026-12-14",
                        verdict="PIVOT",
                        scope_items=["combat", "enemy ai"],
                        built_items=["combat"],
                        playtests=[{"date": "2026-12-13", "findings": "boss too hard"}],
                    ),
                ],
            )
            write_ledger(root, "stealth-loop", [make_run(slice="stealth-loop", date="2026-12-10", verdict="NOT ASSESSED")])
            result = run("status", "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("- combat-loop: PIVOT", result.stdout)
            self.assertIn("playtests 1", result.stdout)
            self.assertIn("enemy ai (open 1)", result.stdout)
            self.assertIn("- stealth-loop: NOT ASSESSED", result.stdout)
            self.assertNotIn("combat-loop: PROCEED", result.stdout)

    def test_status_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ledger(root, "combat-loop", [make_run(date="2026-12-14", verdict="KILL")])
            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(len(data["slices"]), 1)
            self.assertEqual(data["slices"][0]["slice"], "combat-loop")
            self.assertEqual(data["slices"][0]["verdict"], "KILL")
            self.assertEqual(data["slices"][0]["playtests"], 0)


if __name__ == "__main__":
    unittest.main()
