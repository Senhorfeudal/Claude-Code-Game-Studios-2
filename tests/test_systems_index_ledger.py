"""Systems index ledger for /map-systems: rename, drift, cycles and status.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_systems_index_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/systems-index-ledger.py"
LEDGER = "design/gdd/systems-index-ledger.json"

HEADER = (
    "# Systems Index: Test Game\n\n"
    "## Systems Enumeration\n\n"
    "| # | System Name | Category | Priority | Status | Design Doc | Depends On |\n"
    "|---|-------------|----------|----------|--------|------------|------------|\n"
)


def row(
    name: str,
    gdd: str = "—",
    depends: str = "—",
    priority: str = "MVP",
    status: str = "Not Started",
    category: str = "Core",
) -> tuple[str, str, str, str, str, str]:
    return (name, category, priority, status, gdd, depends)


def write_index(
    root: Path,
    rows: list[tuple[str, str, str, str, str, str]],
    layers: dict[str, list[str]] | None = None,
) -> Path:
    lines = [HEADER]
    for number, (name, category, priority, status, gdd, depends) in enumerate(rows, 1):
        lines.append(
            f"| {number} | {name} | {category} | {priority} | {status} | {gdd} | {depends} |\n"
        )
    if layers:
        lines.append("\n## Dependency Map\n")
        for layer, names in layers.items():
            lines.append(f"\n### {layer} Layer\n")
            for number, name in enumerate(names, 1):
                lines.append(f"{number}. {name} — layer {layer}\n")
    path = root / "design/gdd/systems-index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")
    return path


def write_gdd(root: Path, name: str) -> None:
    path = root / "design/gdd" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {name}\n", encoding="utf-8")


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def read_ledger(root: Path) -> dict:
    return json.loads((root / LEDGER).read_text(encoding="utf-8"))


class SystemsIndexLedgerTests(unittest.TestCase):
    def test_rename_detected_by_gdd_and_by_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "combat.md")
            write_index(
                root,
                [row("Combat", "design/gdd/combat.md"), row("Camera")],
            )
            self.assertEqual(run("scan", "--root", str(root), "--write").returncode, 0)
            first_seen = read_ledger(root)["date"]

            write_index(
                root,
                [row("Combat System", "design/gdd/combat.md"), row("Camera Rig")],
            )
            self.assertEqual(run("scan", "--root", str(root), "--write").returncode, 0)
            result = run("diff", str(root / LEDGER), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledger"]["counts"]["renamed"], 2)
            self.assertEqual(data["ledger"]["counts"]["added"], 0)
            self.assertEqual(data["ledger"]["counts"]["removed"], 0)

            by_name = {system["name"]: system for system in read_ledger(root)["systems"]}
            self.assertEqual(by_name["Combat System"]["transition"], "renamed")
            self.assertEqual(by_name["Combat System"]["previous_name"], "Combat")
            self.assertEqual(by_name["Combat System"]["first_seen"], first_seen)
            self.assertEqual(by_name["Camera Rig"]["transition"], "renamed")
            self.assertEqual(by_name["Camera Rig"]["previous_name"], "Camera")
            self.assertIn("RENAMED  Combat -> Combat System", result.stdout)

    def test_dependency_and_priority_changes_are_classified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(
                root,
                [row("Combat", depends="Health System"), row("Health System")],
            )
            self.assertEqual(run("scan", "--root", str(root), "--write").returncode, 0)

            write_index(
                root,
                [
                    row("Combat", depends="Health System, Input System", priority="Alpha"),
                    row("Health System"),
                    row("Input System"),
                ],
            )
            self.assertEqual(run("scan", "--root", str(root), "--write").returncode, 0)
            result = run("diff", str(root / LEDGER), "--write", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledger"]["counts"]["changed"], 1)
            self.assertEqual(data["ledger"]["counts"]["added"], 1)
            self.assertEqual(data["ledger"]["counts"]["unchanged"], 1)

            by_name = {system["name"]: system for system in read_ledger(root)["systems"]}
            self.assertEqual(by_name["Combat"]["transition"], "changed")
            self.assertIn("priority: MVP -> Alpha", by_name["Combat"]["changes"])
            self.assertIn(
                "dependencies added: Input System", by_name["Combat"]["changes"]
            )
            self.assertEqual(by_name["Input System"]["transition"], "added")

    def test_dangling_dependency_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root, [row("Combat", depends="Ghost System")])
            result = run("scan", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            dangling = [
                issue for issue in data["issues"] if issue["check"] == "dangling-dependency"
            ]
            self.assertEqual(len(dangling), 1)
            self.assertEqual(dangling[0]["system"], "Combat")
            self.assertEqual(dangling[0]["dependency"], "Ghost System")
            self.assertIn("not in the index", dangling[0]["message"])

    def test_dependency_cycle_names_its_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(
                root,
                [
                    row("Combat", depends="Health System"),
                    row("Health System", depends="Combat"),
                    row("Audio", depends="Audio"),
                ],
            )
            result = run("scan", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            cycles = [
                issue for issue in data["issues"] if issue["check"] == "dependency-cycle"
            ]
            self.assertEqual(len(cycles), 2)
            self.assertEqual(cycles[0]["members"], ["Audio"])
            self.assertEqual(cycles[1]["members"], ["Combat", "Health System"])
            self.assertIn("Combat, Health System", cycles[1]["message"])

    def test_gdd_drift_is_reported_both_ways(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "combat.md")
            write_gdd(root, "orphan.md")
            write_index(
                root,
                [
                    row("Combat", "design/gdd/combat.md"),
                    row("Ghost", "design/gdd/missing.md"),
                ],
            )
            result = run("scan", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            issues = {(issue["check"], issue.get("gdd")) for issue in data["issues"]}
            self.assertIn(("gdd-without-row", "design/gdd/orphan.md"), issues)
            self.assertIn(("gdd-missing", "design/gdd/missing.md"), issues)

    def test_status_lists_systems_and_open_issues(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(
                root,
                [
                    row("Combat", status="In Design"),
                    row("Camera", status="Approved", priority="Alpha"),
                    row("Audio", depends="Ghost System"),
                ],
            )
            self.assertEqual(run("scan", "--root", str(root), "--write").returncode, 0)

            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["ledger"], LEDGER)
            self.assertEqual(data["counts"]["total"], 3)
            self.assertEqual(
                data["counts"]["by_status"],
                {"Approved": 1, "In Design": 1, "Not Started": 1},
            )
            self.assertEqual(
                [system["name"] for system in data["systems"]],
                ["Combat", "Camera", "Audio"],
            )
            self.assertIn(
                "dangling-dependency", {issue["check"] for issue in data["issues"]}
            )

            text = run("status", "--root", str(root)).stdout
            self.assertIn("[Approved] Camera", text)
            self.assertIn("ISSUE dangling-dependency", text)


if __name__ == "__main__":
    unittest.main()
