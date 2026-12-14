"""ADR gap planner for /architecture-review.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_gap_plan.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-gap-plan.py"

REGISTRY_HEADER = "version: 1\nlast_updated: \"\"\n\nrequirements:\n"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def registry(root: Path, entries: list[tuple[str, str, str, str]]) -> None:
    text = REGISTRY_HEADER
    for tr, system, gdd, requirement in entries:
        text += (
            f"  - id: {tr}\n"
            f"    system: {system}\n"
            f"    gdd: {gdd}\n"
            f'    requirement: "{requirement}"\n'
            "    status: active\n"
        )
    write(root, "docs/architecture/tr-registry.yaml", text)


def adr(root: Path, number: int, status: str, trs: list[str]) -> None:
    rows = "\n".join(f"| combat.md | {tr} | addressed |" for tr in trs)
    write(
        root,
        f"docs/architecture/adr-{number:04d}-decision.md",
        f"# ADR-{number:04d}: Decision\n\n## Status\n{status}\n\n"
        "## GDD Requirements Addressed\n\n"
        "| GDD System | Requirement | How This ADR Addresses It |\n"
        "|---|---|---|\n"
        f"{rows}\n",
    )


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, json.loads(result.stdout or "{}")


class AdrGapPlanTests(unittest.TestCase):
    def test_two_uncovered_trs_in_one_system_make_one_adr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry(
                root,
                [
                    ("TR-combat-001", "combat", "design/gdd/combat.md", "Hitbox under one frame"),
                    ("TR-combat-002", "combat", "design/gdd/combat.md", "Combo window timing"),
                ],
            )
            write(root, "design/gdd/combat.md", "# Combat\n\nTR-combat-001\nTR-combat-002\n")
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["groups"]), 1)
            group = data["groups"][0]
            self.assertEqual(group["priority"], "blocking")
            self.assertEqual(
                [requirement["tr"] for requirement in group["requirements"]],
                ["TR-combat-001", "TR-combat-002"],
            )
            self.assertEqual(group["dependencies"], [])
            self.assertIn("design/gdd/combat.md:3", group["requirements"][0]["evidence"])

    def test_layers_order_the_plan(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry(
                root,
                [
                    ("TR-hud-001", "hud", "design/gdd/hud.md", "Crosshair follows aim"),
                    ("TR-engine-001", "engine-core", "design/gdd/engine.md", "Boot order"),
                ],
            )
            write(root, "design/gdd/hud.md", "# HUD\n\nTR-hud-001\n")
            write(root, "design/gdd/engine.md", "# Engine\n\nTR-engine-001\n")
            write(
                root,
                "design/gdd/systems-index.md",
                "# Systems Index\n\n"
                "## Dependency Map\n\n"
                "### Foundation Layer (no dependencies)\n\n"
                "1. Engine Core — boots everything\n\n"
                "### Presentation Layer (depends on features)\n\n"
                "1. HUD — draws the overlay\n",
            )
            _, data = run(root)
            self.assertEqual(
                [group["layer"] for group in data["groups"]],
                ["Foundation", "Presentation"],
            )
            self.assertEqual(
                [group["priority"] for group in data["groups"]],
                ["blocking", "medium"],
            )

    def test_covered_tr_is_excluded_and_its_adr_is_a_dependency(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry(
                root,
                [
                    ("TR-combat-001", "combat", "design/gdd/combat.md", "Hitbox under one frame"),
                    ("TR-combat-002", "combat", "design/gdd/combat-ai.md", "Enemy telegraph"),
                ],
            )
            write(root, "design/gdd/combat.md", "# Combat\n\nTR-combat-001\n")
            write(root, "design/gdd/combat-ai.md", "# Combat AI\n\nTR-combat-002\n")
            adr(root, 3, "Accepted", ["TR-combat-001"])
            _, data = run(root)
            self.assertEqual(len(data["groups"]), 1)
            group = data["groups"][0]
            self.assertEqual(
                [requirement["tr"] for requirement in group["requirements"]],
                ["TR-combat-002"],
            )
            self.assertEqual(group["dependencies"], ["ADR-0003"])

    def test_absent_registry_is_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["message"], "no TR registry: cross-check skipped")
            text = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("no TR registry: cross-check skipped", text.stdout)

    def test_out_writes_the_plan(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry(
                root,
                [("TR-combat-001", "combat", "design/gdd/combat.md", "Hitbox under one frame")],
            )
            write(root, "design/gdd/combat.md", "# Combat\n\nTR-combat-001\n")
            out = root / "plan.md"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--out", str(out)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            written = out.read_text(encoding="utf-8")
            self.assertIn("### Required ADRs", written)
            self.assertIn("TR-combat-001", written)


if __name__ == "__main__":
    unittest.main()
