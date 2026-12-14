"""Systems index checker for /map-systems: template, drift and graph errors.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_systems_index_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/systems-index-check.py"

Row = tuple[str, str, str, str, str, str]

CLEAN_ROWS: list[Row] = [
    (
        "Player Controller",
        "Core",
        "MVP",
        "Approved",
        "design/gdd/player-controller.md",
        "Input System, Physics",
    ),
    ("Input System", "Core", "MVP", "In Design", "design/gdd/input.md", "—"),
    ("Physics", "Core", "MVP", "Not Started", "—", "—"),
]


def metrics_for(rows: list[Row]) -> dict[str, str]:
    mvp = [row for row in rows if row[2] == "MVP"]
    vertical = [row for row in rows if row[2] == "Vertical Slice"]
    return {
        "Total systems identified": str(len(rows)),
        "Design docs started": str(sum(1 for row in rows if row[4] != "—")),
        "Design docs reviewed": str(
            sum(1 for row in rows if row[3] in ("In Review", "Approved", "Implemented"))
        ),
        "Design docs approved": str(
            sum(1 for row in rows if row[3] in ("Approved", "Implemented"))
        ),
        "MVP systems designed": f"{sum(1 for row in mvp if row[4] != '—')}/{len(mvp)}",
        "Vertical Slice systems designed": (
            f"{sum(1 for row in vertical if row[4] != '—')}/{len(vertical)}"
        ),
    }


def document(
    rows: list[Row] | None = None,
    numbers: list[int] | None = None,
    metrics: dict[str, str] | None = None,
    title: str = "Test Game",
) -> str:
    rows = list(CLEAN_ROWS if rows is None else rows)
    numbers = list(numbers or range(1, len(rows) + 1))
    metrics = metrics_for(rows) if metrics is None else metrics
    lines = [
        f"# Systems Index: {title}",
        "",
        "> **Status**: Draft",
        "> **Created**: 2026-12-14",
        "> **Last Updated**: 2026-12-14",
        "> **Source Concept**: design/gdd/game-concept.md",
        "",
        "---",
        "",
        "## Overview",
        "",
        "A small test game with three systems.",
        "",
        "---",
        "",
        "## Systems Enumeration",
        "",
        "| # | System Name | Category | Priority | Status | Design Doc | Depends On |",
        "|---|-------------|----------|----------|--------|------------|------------|",
    ]
    for number, (name, category, priority, status, gdd, depends) in zip(numbers, rows, strict=True):
        lines.append(
            f"| {number} | {name} | {category} | {priority} | {status} | {gdd} | {depends} |"
        )
    lines += [
        "",
        "---",
        "",
        "## Dependency Map",
        "",
        "### Foundation Layer (no dependencies)",
        "",
        "1. Input System",
        "2. Physics",
        "",
        "### Core Layer (depends on foundation)",
        "",
        "1. Player Controller",
        "",
        "---",
        "",
        "## Recommended Design Order",
        "",
        "| Order | System | Priority | Layer | Agent(s) | Est. Effort |",
        "|-------|--------|----------|-------|----------|-------------|",
    ]
    for order, (name, *_rest) in enumerate(rows, 1):
        lines.append(f"| {order} | {name} | MVP | Foundation | game-designer | S |")
    lines += [
        "",
        "---",
        "",
        "## Circular Dependencies",
        "",
        "- None found",
        "",
        "---",
        "",
        "## High-Risk Systems",
        "",
        "| System | Risk Type | Risk Description | Mitigation |",
        "|--------|-----------|------------------|------------|",
        "| Player Controller | Technical | Input latency | Prototype early |",
        "",
        "---",
        "",
        "## Progress Tracker",
        "",
        "| Metric | Count |",
        "|--------|-------|",
    ]
    for label, value in metrics.items():
        lines.append(f"| {label} | {value} |")
    lines += [
        "",
        "---",
        "",
        "## Next Steps",
        "",
        "- [ ] Review and approve this systems enumeration",
    ]
    return "\n".join(lines) + "\n"


def write_index(root: Path, text: str) -> Path:
    path = root / "design/gdd/systems-index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_gdd(root: Path, name: str) -> None:
    path = root / "design/gdd" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {name}\n", encoding="utf-8")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def checks(result: subprocess.CompletedProcess) -> set[str]:
    return {entry["check"] for entry in json.loads(result.stdout)["issues"]}


class SystemsIndexCheckTests(unittest.TestCase):
    def test_clean_index_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            write_index(root, document())
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["summary"], {"rows": 3, "errors": 0, "warnings": 0})
            self.assertEqual(data["issues"], [])
            text = run(root, "--strict").stdout
            self.assertEqual(text.count("- line "), 3)
            self.assertIn("OK: the index matches the template.", text)

    def test_duplicate_system_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            write_gdd(root, "physics.md")
            rows = [*CLEAN_ROWS, ("Physics", "Core", "MVP", "Not Started", "design/gdd/physics.md", "—")]
            write_index(root, document(rows))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            self.assertIn("duplicate-name", checks(result))

    def test_gap_in_design_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            write_index(root, document(numbers=[1, 4, 3]))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            data = json.loads(result.stdout)
            gaps = [entry for entry in data["issues"] if entry["check"] == "design-order-gap"]
            self.assertEqual(len(gaps), 1)
            self.assertIn("missing: 2", gaps[0]["message"])
            self.assertIn("unexpected: 4", gaps[0]["message"])

    def test_dangling_dependency(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            rows = [
                ("Player Controller", "Core", "MVP", "Approved",
                 "design/gdd/player-controller.md", "Input System, Ghost System"),
                CLEAN_ROWS[1],
                CLEAN_ROWS[2],
            ]
            write_index(root, document(rows))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            data = json.loads(result.stdout)
            dangling = [entry for entry in data["issues"] if entry["check"] == "dangling-dependency"]
            self.assertEqual(len(dangling), 1)
            self.assertIn("Ghost System", dangling[0]["message"])

    def test_dependency_cycle(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            rows = [
                CLEAN_ROWS[0],
                ("Input System", "Core", "MVP", "In Design", "design/gdd/input.md", "Player Controller"),
                CLEAN_ROWS[2],
            ]
            write_index(root, document(rows))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            data = json.loads(result.stdout)
            cycles = [entry for entry in data["issues"] if entry["check"] == "dependency-cycle"]
            self.assertEqual(len(cycles), 1)
            self.assertIn("Input System, Player Controller", cycles[0]["message"])

    def test_template_placeholder_left(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            write_index(root, document(title="[Game Title]"))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            data = json.loads(result.stdout)
            placeholders = [
                entry for entry in data["issues"] if entry["check"] == "template-placeholder"
            ]
            self.assertEqual(len(placeholders), 1)
            self.assertEqual(placeholders[0]["line"], 1)
            self.assertIn("[Game Title]", placeholders[0]["message"])

    def test_row_without_gdd_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            rows = [
                CLEAN_ROWS[0],
                ("Input System", "Core", "MVP", "In Design", "design/gdd/missing.md", "—"),
                CLEAN_ROWS[2],
            ]
            write_index(root, document(rows))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            found = checks(result)
            self.assertIn("gdd-missing", found)
            self.assertIn("gdd-without-row", found)

    def test_summary_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            metrics = {**metrics_for(CLEAN_ROWS), "Total systems identified": "99"}
            write_index(root, document(metrics=metrics))
            result = run(root, "--strict", "--json")
            self.assertEqual(result.returncode, 1)
            mismatches = [
                entry
                for entry in json.loads(result.stdout)["issues"]
                if entry["check"] == "summary-mismatch"
            ]
            self.assertEqual(len(mismatches), 1)
            self.assertIn("99", mismatches[0]["message"])
            self.assertIn("3", mismatches[0]["message"])

    def test_strict_controls_the_exit_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "player-controller.md")
            write_gdd(root, "input.md")
            write_index(root, document(title="[Game Title]"))
            self.assertEqual(run(root).returncode, 0)
            self.assertEqual(run(root, "--strict").returncode, 1)


if __name__ == "__main__":
    unittest.main()
