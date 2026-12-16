"""Coverage matrix across TR registry, epics, ADRs and stories for /create-epics.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_epic_coverage.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/epic-coverage.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(
    root: Path,
    *,
    registry_entries=(("TR-combat-001", "combat"),),
    epic_rows=None,
    adrs=None,
) -> None:
    if registry_entries is not None:
        text = "requirements:\n" + "".join(
            f"  - id: {tr}\n    system: {system}\n    requirement: \"Requirement for {tr}\"\n"
            for tr, system in registry_entries
        )
        write(root, "docs/architecture/tr-registry.yaml", text)
    if adrs is None:
        adrs = {"adr-0003-hitbox.md": ("ADR-0003", "Accepted", ["TR-combat-001"])}
    for name, (adr, status, trs) in adrs.items():
        body = "\n".join(trs)
        write(root, f"docs/architecture/{name}", f"# {adr}\n\n## Status\n{status}\n\n{body}\n")
    if epic_rows is None:
        epic_rows = ["| TR-combat-001 | Hitbox | ADR-0003 ✅ |"]
    rows = "\n".join(epic_rows)
    write(
        root,
        "production/epics/combat/EPIC.md",
        "# Epic: Combat\n\n## GDD Requirements\n\n"
        "| TR-ID | Requirement | ADR Coverage |\n"
        "|-------|-------------|--------------|\n"
        f"{rows}\n",
    )


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(*args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(*args, "--json")
    return result, json.loads(result.stdout)


def row_for(data: dict, tr: str) -> dict:
    return next(row for row in data["rows"] if row["tr"] == tr)


def checks(data: dict) -> dict[str, str]:
    return {issue["check"]: issue["message"] for issue in data["issues"]}


class EpicCoverageTests(unittest.TestCase):
    def test_fully_covered_tr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            write(root, "production/epics/combat/story-001-hit.md", "# Story\n\nTR-combat-001\n")
            result, data = run_json("--root", str(root), "--strict")
            self.assertEqual(result.returncode, 0, data)
            row = row_for(data, "TR-combat-001")
            self.assertEqual(row["state"], "covered")
            self.assertEqual(row["adrs"], [{"adr": "ADR-0003", "status": "Accepted"}])
            self.assertEqual(row["stories"], ["production/epics/combat/story-001-hit.md"])
            self.assertEqual(data["issues"], [])

    def test_registry_tr_with_no_epic(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root, registry_entries=(("TR-combat-001", "combat"), ("TR-ui-001", "ui")))
            result, data = run_json("--root", str(root), "--strict")
            self.assertEqual(result.returncode, 0, data)
            self.assertEqual(row_for(data, "TR-ui-001")["state"], "orphan (no epic)")
            self.assertEqual(data["summary"]["warnings"], 1)
            self.assertIn("registry-tr-orphan", checks(data))
            self.assertIn("TR-ui-001", checks(data)["registry-tr-orphan"])

    def test_epic_tr_not_in_registry_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root, epic_rows=["| TR-combat-002 | Storage | ADR-0003 ✅ |"])
            result, data = run_json("--root", str(root), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertEqual(data["summary"]["errors"], 1)
            self.assertIn("epic-tr-not-registered", checks(data))
            self.assertIn("TR-combat-002", checks(data)["epic-tr-not-registered"])
            self.assertEqual(row_for(data, "TR-combat-002")["state"], "no-registry")

    def test_proposed_only_adr_is_blocked(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(
                root,
                registry_entries=(("TR-combat-002", "combat"),),
                epic_rows=["| TR-combat-002 | Storage | ADR-0005 ❌ (ADR-0005 Proposed) |"],
                adrs={"adr-0005-storage.md": ("ADR-0005", "Proposed", ["TR-combat-002"])},
            )
            result, data = run_json("--root", str(root), "--strict")
            self.assertEqual(result.returncode, 0, data)
            row = row_for(data, "TR-combat-002")
            self.assertEqual(row["state"], "blocked (Proposed)")
            self.assertEqual(row["adrs"], [{"adr": "ADR-0005", "status": "Proposed"}])
            self.assertIn("adr-not-accepted", checks(data))
            self.assertIn("ADR-0005 (Proposed)", checks(data)["adr-not-accepted"])

    def test_absent_registry_is_skipped_not_covered(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root, registry_entries=None)
            result, data = run_json("--root", str(root))
            self.assertEqual(result.returncode, 0, data)
            self.assertIsNone(data["registry"])
            self.assertEqual({row["state"] for row in data["rows"]}, {"no-registry"})
            self.assertEqual(data["summary"]["states"]["covered"], 0)
            text = run("--root", str(root)).stdout
            self.assertIn("no registry: cross-check skipped", text)

    def test_empty_registry_is_not_assessed_and_strict_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root, registry_entries=(), epic_rows=[])
            _, data = run_json("--root", str(root))
            self.assertEqual(data["verdict"]["verdict"], "NOT ASSESSED")
            strict = run("--root", str(root), "--strict")
            self.assertEqual(strict.returncode, 1)
            self.assertIn("VERDICT: NOT ASSESSED", strict.stdout)

    def test_covered_fixture_is_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            _, data = run_json("--root", str(root))
            self.assertEqual(data["verdict"]["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
