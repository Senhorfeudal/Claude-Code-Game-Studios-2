"""MVP slicer for /map-systems Phase 4: core set, closure, stubs and holes.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_mvp_slice.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/mvp-slice.py"


def index_document(
    rows: list[tuple[str, str, str]], layers: dict[str, list[str]]
) -> str:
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
    for number, (name, priority, depends) in enumerate(rows, 1):
        lines.append(
            f"| {number} | {name} | Core | {priority} | Not Started | — | {depends} |"
        )
    lines += ["", "## Dependency Map", ""]
    for layer, names in layers.items():
        lines.append(f"### {layer} Layer")
        lines.append("")
        for number, name in enumerate(names, 1):
            lines.append(f"{number}. {name}")
        lines.append("")
    return "\n".join(lines) + "\n"


def write_index(root: Path, text: str) -> None:
    path = root / "design/gdd/systems-index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def tier(data: dict, tier_id: str) -> dict:
    return next(entry for entry in data["tiers"] if entry["id"] == tier_id)


def names(entry: dict) -> list[str]:
    return [system["name"] for system in entry["systems"]]


class MvpSliceTests(unittest.TestCase):
    def slice_json(self, text: str, *args: str) -> dict:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root, text)
            result = run(root, "--json", *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_explicit_core_closes_over_two_dependencies(self):
        data = self.slice_json(
            index_document(
                [("A", "MVP", "B, C"), ("B", "MVP", "—"), ("C", "MVP", "—")],
                {"Foundation": ["B", "C"], "Core": ["A"]},
            ),
            "--core",
            "A",
        )
        self.assertEqual(data["core"]["source"], "explicit")
        self.assertEqual(data["core"]["systems"], ["A"])
        self.assertEqual(names(tier(data, "mvp")), ["A", "B", "C"])
        self.assertEqual(names(tier(data, "vertical-slice")), ["A", "B", "C"])
        self.assertEqual(tier(data, "vertical-slice")["stubbed"], [])
        self.assertEqual(tier(data, "mvp")["holes"], [])
        self.assertEqual(tier(data, "full")["count"], 0)
        self.assertEqual(data["summary"]["mvp"], 3)

    def test_stub_candidate_in_vertical_slice_and_hole_warning(self):
        document = index_document(
            [("A", "MVP", "B"), ("B", "MVP", "C"), ("C", "MVP", "—")],
            {"Foundation": ["B", "C"], "Core": ["A"]},
        )
        data = self.slice_json(document)
        self.assertEqual(data["core"]["source"], "inferred")
        self.assertEqual(data["core"]["systems"], ["A"])
        vertical = tier(data, "vertical-slice")
        self.assertEqual(names(vertical), ["A", "B"])
        self.assertEqual(vertical["stubbed"], ["C"])
        self.assertEqual(
            vertical["holes"], [{"system": "B", "dependency": "C", "in_index": True}]
        )
        mvp = tier(data, "mvp")
        self.assertEqual(names(mvp), ["A", "B", "C"])
        self.assertEqual(mvp["holes"], [])

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root, document)
            text = run(root).stdout
        self.assertIn("STUBBED: C", text)
        self.assertIn("HOLE: B depends on C", text)

    def test_inferred_core_set_is_the_core_layer(self):
        data = self.slice_json(
            index_document(
                [
                    ("Combat", "MVP", "Input"),
                    ("Movement", "MVP", "Combat"),
                    ("Input", "MVP", "—"),
                    ("UI", "Alpha", "Movement"),
                ],
                {"Foundation": ["Input"], "Core": ["Combat", "Movement"], "Feature": ["UI"]},
            )
        )
        self.assertEqual(data["core"]["source"], "inferred")
        self.assertEqual(data["core"]["systems"], ["Combat", "Movement"])
        self.assertNotIn("Input", data["core"]["systems"])
        self.assertEqual(names(tier(data, "mvp")), ["Combat", "Movement", "Input"])
        self.assertEqual(tier(data, "mvp")["unlocks"], ["UI"])
        full = tier(data, "full")
        self.assertEqual(names(full), ["UI"])
        self.assertEqual([group["layer"] for group in full["groups"]], ["Feature"])

    def test_core_inference_includes_paths_between_core_systems(self):
        data = self.slice_json(
            index_document(
                [
                    ("A", "MVP", "B"),
                    ("B", "MVP", "C"),
                    ("C", "MVP", "D"),
                    ("D", "MVP", "—"),
                ],
                {"Foundation": ["B", "D"], "Core": ["A", "C"]},
            )
        )
        self.assertEqual(data["core"]["systems"], ["A", "B", "C"])
        self.assertNotIn("D", data["core"]["systems"])

    def test_unknown_core_name_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root, index_document([("A", "MVP", "—")], {"Core": ["A"]}))
            result = run(root, "--core", "Ghost")
            self.assertEqual(result.returncode, 2)
            self.assertIn("Ghost", result.stderr)

    def test_missing_index_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(root)
            self.assertEqual(result.returncode, 2)
            self.assertIn("not found", result.stderr)


if __name__ == "__main__":
    unittest.main()
