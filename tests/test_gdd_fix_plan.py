"""Cross-GDD fix planner for /review-all-gdds Phase 7.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_gdd_fix_plan.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/gdd-fix-plan.py"

INVENTORY_GDD = """# Inventory System

## Detailed Design
### Capacity Rules
Inventory capacity is 20 slots.

## Dependencies
None.

## Acceptance Criteria
- Capacity is 20 slots.
"""

COMBAT_GDD = """# Combat System

## Detailed Design
### Damage Rules
Damage floor is 1.

## Dependencies
- inventory.md

## Acceptance Criteria
- A hit never deals less than 1 damage.
"""

CRAFTING_GDD = """# Crafting System

## Detailed Design
### Recipe Rules
A recipe consumes its inputs.

## Dependencies
- combat.md

## Acceptance Criteria
- A recipe consumes its inputs.
"""


def write_gdd(root: Path, name: str, text: str) -> Path:
    path = root / "design/gdd" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_ledger(
    root: Path, findings: list[dict], dependencies: dict | None = None
) -> Path:
    payload = {
        "review_id": "GCR-2026-12-14",
        "date": "2026-12-14",
        "verdict": "FAIL",
        "findings": findings,
    }
    if dependencies is not None:
        payload["dependencies"] = dependencies
    path = root / "design/gdd/gdd-cross-review-2026-12-14.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def plan(root: Path, ledger: Path, *args: str) -> dict:
    result = run("--ledger", str(ledger), "--root", str(root), "--json", *args)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class GddFixPlanTests(unittest.TestCase):
    def test_dependent_gdds_order_upstream_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "inventory.md", INVENTORY_GDD)
            write_gdd(root, "combat.md", COMBAT_GDD)
            ledger = write_ledger(
                root,
                [
                    {
                        "id": "F01",
                        "check": "2b",
                        "severity": "blocking",
                        "title": "Damage floor disagrees with the inventory rule",
                        "gdds": ["combat.md", "inventory.md"],
                        "anchors": [{"file": "combat.md", "line": 5, "quote": "Damage floor is 1."}],
                        "status": "open",
                    },
                    {
                        "id": "F02",
                        "check": "2c",
                        "severity": "warning",
                        "title": "Stale capacity reference",
                        "gdds": ["inventory.md"],
                        "anchors": [
                            {"file": "inventory.md", "line": 5, "quote": "Inventory capacity is 20 slots."}
                        ],
                        "status": "open",
                    },
                ],
                dependencies={"combat.md": ["inventory.md"]},
            )
            data = plan(root, ledger)
            self.assertEqual(data["fix_order"], ["inventory.md", "combat.md"])
            self.assertEqual(data["groups"][0]["gdd"], "inventory.md")
            self.assertEqual(data["groups"][0]["depended_on_by"], ["combat.md"])
            self.assertEqual(data["groups"][1]["depends_on"], ["inventory.md"])
            self.assertTrue(data["groups"][1]["items"][0]["re_run"].startswith("2b "))

            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLess(
                result.stdout.index("## 1. inventory.md"),
                result.stdout.index("## 2. combat.md"),
            )

    def test_resolved_and_fixed_findings_are_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "inventory.md", INVENTORY_GDD)
            write_gdd(root, "combat.md", COMBAT_GDD)
            ledger = write_ledger(
                root,
                [
                    {"id": "F01", "severity": "blocking", "title": "Already resolved", "status": "resolved"},
                    {"id": "F02", "severity": "blocking", "title": "Already fixed", "status": "fixed"},
                    {
                        "id": "F03",
                        "severity": "warning",
                        "title": "Still open",
                        "gdds": ["combat.md"],
                        "status": "open",
                    },
                ]
            )
            data = plan(root, ledger)
            self.assertEqual(data["counts"]["open"], 1)
            self.assertEqual(data["counts"]["skipped"], 2)
            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Already resolved", result.stdout)
            self.assertNotIn("Already fixed", result.stdout)
            self.assertIn("Still open", result.stdout)

    def test_related_gdds_fall_back_to_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "inventory.md", INVENTORY_GDD)
            write_gdd(root, "combat.md", COMBAT_GDD)
            ledger = write_ledger(
                root,
                [
                    {
                        "id": "F01",
                        "severity": "blocking",
                        "title": "Damage floor is undefined at zero",
                        "gdds": ["combat.md"],
                        "anchors": [{"file": "combat.md", "line": 5, "quote": "Damage floor is 1."}],
                        "status": "open",
                    }
                ],
                dependencies={"combat.md": ["inventory.md"]},
            )
            data = plan(root, ledger)
            self.assertEqual(data["groups"][0]["gdd"], "combat.md")
            self.assertEqual(data["groups"][0]["items"][0]["related_gdds"], ["inventory.md"])

    def test_empty_plan_says_nothing_to_fix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "combat.md", COMBAT_GDD)
            ledger = write_ledger(
                root,
                [
                    {"id": "F01", "severity": "blocking", "title": "Done", "status": "fixed"},
                    {"id": "F02", "severity": "warning", "title": "Resolved too", "status": "resolved"},
                ],
            )
            data = plan(root, ledger)
            self.assertEqual(data["groups"], [])
            self.assertEqual(data["fix_order"], [])
            self.assertIn("Nothing to fix", data["message"])
            result = run("--ledger", str(ledger), "--root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Nothing to fix", result.stdout)
            self.assertNotIn("## 1.", result.stdout)

    def test_dependencies_are_derived_from_gdds_when_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "inventory.md", INVENTORY_GDD)
            write_gdd(root, "combat.md", COMBAT_GDD)
            write_gdd(root, "crafting.md", CRAFTING_GDD)
            ledger = write_ledger(
                root,
                [
                    {
                        "id": "F01",
                        "severity": "blocking",
                        "title": "Recipe output conflicts with combat",
                        "gdds": ["crafting.md"],
                        "status": "open",
                    },
                    {
                        "id": "F02",
                        "severity": "warning",
                        "title": "Capacity is never consumed",
                        "gdds": ["inventory.md"],
                        "status": "open",
                    },
                ]
            )
            data = plan(root, ledger)
            self.assertEqual(data["dependencies_source"], "gdds")
            self.assertEqual(data["dependencies"]["combat.md"], ["inventory.md"])
            self.assertEqual(data["dependencies"]["crafting.md"], ["combat.md"])
            self.assertEqual(data["fix_order"], ["inventory.md", "crafting.md"])

    def test_out_refuses_to_overwrite_a_gdd(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd = write_gdd(root, "combat.md", COMBAT_GDD)
            ledger = write_ledger(
                root,
                [{"id": "F01", "severity": "blocking", "title": "Still open", "gdds": ["combat.md"]}],
            )
            result = run("--ledger", str(ledger), "--root", str(root), "--out", str(gdd))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("refusing to overwrite", result.stderr)
            self.assertEqual(gdd.read_text(encoding="utf-8"), COMBAT_GDD)


if __name__ == "__main__":
    unittest.main()
