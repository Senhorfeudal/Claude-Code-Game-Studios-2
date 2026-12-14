"""Engine risk matrix for /architecture-review.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_engine_risk_matrix.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/engine-risk-matrix.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def project(root: Path, engine: str = "Godot") -> None:
    write(root, "project.yaml", f"engine:\n  name: {engine}\n")


def version_reference(root: Path) -> None:
    write(
        root,
        "docs/engine-reference/godot/VERSION.md",
        "# Godot Engine — Version Reference\n\n"
        "| Field | Value |\n"
        "|-------|-------|\n"
        "| **Engine Version** | Godot 4.7 |\n"
        "| **LLM Knowledge Cutoff** | May 2025 |\n\n"
        "## Knowledge Gap Warning\n\n"
        "May 2025 is a floor for every model the studio runs on.\n\n"
        "The LLM's training data likely covers Godot up to ~4.3; 4.5-4.7 are\n"
        "post-cutoff and must be cross-referenced.\n",
    )


def gdd(root: Path, system: str = "combat") -> None:
    write(root, f"design/gdd/{system}.md", f"# {system.title()}\n")


def adr(
    root: Path,
    number: int,
    *,
    systems: tuple[str, ...] = ("combat.md",),
    risk: str = "LOW",
    apis: str = "None",
    verification: str = "None",
    last_verified: str | None = None,
    domain: str = "Core",
) -> None:
    rows = "\n".join(f"| {system} | requirement | addressed |" for system in systems)
    verified = f"## Last Verified\n\n{last_verified}\n\n" if last_verified else ""
    write(
        root,
        f"docs/architecture/adr-{number:04d}-decision.md",
        f"# ADR-{number:04d}: Decision\n\n"
        "## Status\nAccepted\n\n"
        f"{verified}"
        "## Engine Compatibility\n\n"
        "| Field | Value |\n"
        "|-------|-------|\n"
        "| **Engine** | Godot 4.7 |\n"
        f"| **Domain** | {domain} |\n"
        "| **Layer** | Core |\n"
        f"| **Knowledge Risk** | {risk} |\n"
        f"| **Post-Cutoff APIs Used** | {apis} |\n"
        f"| **Verification Required** | {verification} |\n\n"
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


class EngineRiskMatrixTests(unittest.TestCase):
    def test_two_adrs_on_one_system_keep_the_max_risk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root)
            gdd(root)
            adr(root, 1, risk="LOW")
            adr(root, 2, risk="HIGH")
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["matrix"]), 1)
            row = data["matrix"][0]
            self.assertEqual(row["system"], "combat")
            self.assertEqual(row["adrs"], ["ADR-0001", "ADR-0002"])
            self.assertEqual(row["max_risk"], "HIGH")
            self.assertEqual(data["summary"]["by_risk"]["LOW"], 1)
            self.assertEqual(data["summary"]["by_risk"]["HIGH"], 1)
            self.assertEqual(data["summary"]["systems_by_risk"]["HIGH"], 1)
            self.assertEqual(data["high_items"][0]["adr"], "ADR-0002")

    def test_stale_high_adr_is_flagged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root)
            gdd(root)
            adr(root, 3, risk="HIGH", last_verified="2000-01-01")
            _, data = run(root)
            self.assertEqual(len(data["flags"]["stale"]), 1)
            stale = data["flags"]["stale"][0]
            self.assertEqual(stale["adr"], "ADR-0003")
            self.assertEqual(stale["risk"], "HIGH")
            self.assertEqual(stale["last_verified"], "2000-01-01")
            self.assertGreater(stale["days"], 90)

    def test_post_cutoff_api_without_verification_is_flagged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root)
            gdd(root)
            adr(
                root,
                4,
                risk="MEDIUM",
                apis="AreaLight3D, Compositor",
                verification="None",
                last_verified=date.today().isoformat(),
            )
            _, data = run(root)
            self.assertEqual(len(data["flags"]["unverified"]), 1)
            unverified = data["flags"]["unverified"][0]
            self.assertEqual(unverified["adr"], "ADR-0004")
            self.assertEqual(unverified["apis"], ["AreaLight3D", "Compositor"])
            self.assertEqual(data["matrix"][0]["post_cutoff_apis"], ["AreaLight3D", "Compositor"])
            self.assertIn("MISSING", data["matrix"][0]["verification_needed"])
            self.assertEqual(data["flags"]["stale"], [])

    def test_clean_set_has_no_flags(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root)
            version_reference(root)
            gdd(root)
            adr(root, 5, risk="LOW", last_verified=date.today().isoformat())
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["flags"], {"stale": [], "unverified": [], "orphan": []})
            self.assertEqual(data["summary"]["by_risk"]["LOW"], 1)
            self.assertEqual(data["engine"]["status"], "assessed")
            self.assertEqual(data["engine"]["version"], "Godot 4.7")
            self.assertEqual(data["engine"]["knowledge_cutoff"], "May 2025")
            self.assertIn("post-cutoff", data["engine"]["post_cutoff_note"])

    def test_no_engine_still_reports_declared_risks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gdd(root)
            adr(root, 6, risk="HIGH", apis="JoltPhysicsServer3D")
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["engine"]["status"], "not assessed")
            self.assertEqual(
                data["engine"]["message"], "no engine pinned: risk levels not assessed"
            )
            self.assertEqual(data["matrix"][0]["max_risk"], "HIGH")
            self.assertEqual(data["high_items"][0]["api"], "JoltPhysicsServer3D")
            text = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertIn("no engine pinned: risk levels not assessed", text.stdout)

    def test_adr_covering_a_system_with_no_gdd_is_orphan(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project(root)
            gdd(root, "combat")
            adr(root, 7, systems=("ghost.md",), last_verified=date.today().isoformat())
            _, data = run(root)
            self.assertEqual(data["flags"]["orphan"], [
                {
                    "adr": "ADR-0007",
                    "system": "ghost",
                    "file": "docs/architecture/adr-0007-decision.md",
                }
            ])


if __name__ == "__main__":
    unittest.main()
