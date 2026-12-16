"""Systems order observer for /map-systems: order, waves, critical path.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_systems_order.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/systems-order.py"


def document(rows: list[tuple[str, str]], layers: dict[str, list[str]]) -> str:
    lines = [
        "# Systems Index: Test Game",
        "",
        "> **Status**: Draft",
        "> **Created**: 2026-12-14",
        "> **Last Updated**: 2026-12-14",
        "> **Source Concept**: design/gdd/game-concept.md",
        "",
        "## Systems Enumeration",
        "",
        "| # | System Name | Category | Priority | Status | Design Doc | Depends On |",
        "|---|-------------|----------|----------|--------|------------|------------|",
    ]
    for number, (name, depends) in enumerate(rows, 1):
        lines.append(f"| {number} | {name} | Core | MVP | Not Started | — | {depends} |")
    lines += ["", "## Dependency Map", ""]
    for layer, names in layers.items():
        lines.append(f"### {layer} Layer")
        lines.append("")
        for number, name in enumerate(names, 1):
            lines.append(f"{number}. {name}")
        lines.append("")
    return "\n".join(lines) + "\n"


def write_index(root: Path, text: str) -> Path:
    path = root / "design/gdd/systems-index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


class SystemsOrderTests(unittest.TestCase):
    def observe(self, text: str) -> dict:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root, text)
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_linear_chain_critical_path(self):
        data = self.observe(
            document(
                [("A", "—"), ("B", "A"), ("C", "B")],
                {"Foundation": ["A"], "Core": ["B"], "Feature": ["C"]},
            )
        )
        self.assertEqual(data["topological_order"], ["A", "B", "C"])
        self.assertTrue(data["topological_complete"])
        self.assertEqual(data["waves"], [["A"], ["B"], ["C"]])
        self.assertEqual(
            data["critical_path"], {"path": ["A", "B", "C"], "length": 3, "complete": True}
        )
        self.assertEqual(data["cycles"], [])

    def test_diamond_forms_a_parallel_wave(self):
        data = self.observe(
            document(
                [("A", "—"), ("B", "A"), ("C", "A"), ("D", "B, C")],
                {"Foundation": ["A"], "Core": ["B", "C"], "Presentation": ["D"]},
            )
        )
        self.assertEqual(data["topological_order"], ["A", "B", "C", "D"])
        self.assertEqual(data["waves"], [["A"], ["B", "C"], ["D"]])
        self.assertEqual(data["critical_path"]["path"], ["A", "B", "D"])
        self.assertEqual(data["critical_path"]["length"], 3)

    def test_cycle_is_reported_and_no_order_is_claimed_past_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(
                root,
                document(
                    [("A", "B"), ("B", "A"), ("C", "—")],
                    {"Foundation": ["A", "B"], "Core": ["C"]},
                ),
            )
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertFalse(data["topological_complete"])
            self.assertEqual(data["topological_order"], ["C"])
            self.assertEqual(data["cycles"], [["A", "B"]])
            self.assertEqual(data["unordered"], ["A", "B"])
            self.assertFalse(data["critical_path"]["complete"])

            text = run(root).stdout
            self.assertIn("TOPOLOGICAL ORDER (INCOMPLETE)", text)
            self.assertIn("CYCLE: A, B", text)
            self.assertIn("UNRESOLVED (not ordered): A, B", text)

    def test_layer_ordering_wins_and_topology_breaks_ties(self):
        data = self.observe(
            document(
                [("C", "—"), ("A1", "A0"), ("B", "—"), ("A0", "—")],
                {
                    "Foundation": ["A0", "A1"],
                    "Core": ["B"],
                    "Feature": ["C"],
                },
            )
        )
        self.assertEqual(data["topological_order"], ["C", "B", "A0", "A1"])
        self.assertEqual(
            [entry["name"] for entry in data["suggested_design_order"]],
            ["A0", "A1", "B", "C"],
        )
        self.assertEqual(
            [entry["layer"] for entry in data["suggested_design_order"]],
            ["Foundation", "Foundation", "Core", "Feature"],
        )

    def test_missing_index_exits_zero(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(root)
            self.assertEqual(result.returncode, 0)
            self.assertIn("not found", result.stdout)
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0)
            self.assertTrue(json.loads(result.stdout)["missing"])


if __name__ == "__main__":
    unittest.main()
