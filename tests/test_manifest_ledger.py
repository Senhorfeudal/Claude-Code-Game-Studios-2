"""Control manifest ledger for /create-control-manifest.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_manifest_ledger.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/manifest-ledger.py"


def write_json(root: Path, name: str, rules: list[dict], date: str = "2026-12-14") -> Path:
    path = root / "docs/architecture" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "manifest_version": date,
                "date": date,
                "engine": "Godot 4.4",
                "adrs_covered": sorted(
                    {rule.get("source", "") for rule in rules if str(rule.get("source", "")).startswith("ADR-")}
                ),
                "rules": rules,
            }
        ),
        encoding="utf-8",
    )
    return path


def write_adr(root: Path, number: int, status: str) -> None:
    path = root / "docs/architecture" / f"adr-{number:04d}-test.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# ADR-{number:04d}\n\n## Status\n{status}\n", encoding="utf-8")


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ManifestLedgerTests(unittest.TestCase):
    def test_diff_classifies_new_changed_persisting_and_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_json(
                root,
                "control-manifest-ledger.json",
                [
                    {"id": "FOUND-REQ-01", "layer": "foundation", "kind": "required",
                     "text": "Use the router.", "source": "ADR-0001"},
                    {"id": "CORE-REQ-01", "layer": "core", "kind": "required",
                     "text": "Pool bullets.", "source": "ADR-0002"},
                    {"id": "CORE-FORB-01", "layer": "core", "kind": "forbidden",
                     "text": "Never block the main thread.", "source": "ADR-0002"},
                ],
                date="2026-11-01",
            )
            new = write_json(
                root,
                "control-manifest-ledger.next.json",
                [
                    {"id": "FOUND-REQ-01", "layer": "foundation", "kind": "required",
                     "text": "Load scenes through SceneRouter.", "source": "ADR-0001"},
                    {"id": "CORE-REQ-01", "layer": "core", "kind": "required",
                     "text": "Pool bullets.", "source": "ADR-0002"},
                    {"id": "PRES-API-01", "layer": "presentation", "kind": "api",
                     "text": "Verify the render API.", "source": "deprecated-apis.md"},
                ],
            )
            result = run("diff", str(new), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["counts"]["new"], 1)
            self.assertEqual(data["counts"]["changed"], 1)
            self.assertEqual(data["counts"]["persisting"], 1)
            self.assertEqual(data["counts"]["removed"], 1)
            self.assertEqual(data["removed"]["unexplained"], 1)
            self.assertEqual(data["layers"]["core"]["removed"], 1)
            self.assertEqual(data["layers"]["presentation"]["new"], 1)
            transitions = {rule["id"]: rule["transition"] for rule in data["rules"]}
            self.assertEqual(transitions["FOUND-REQ-01"], "changed")
            self.assertEqual(transitions["CORE-REQ-01"], "persisting")
            self.assertEqual(transitions["PRES-API-01"], "new")
            self.assertEqual(transitions["CORE-FORB-01"], "removed")

    def test_removed_rules_distinguish_superseded_source_from_unexplained(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write_json(
                root,
                "control-manifest-ledger.json",
                [
                    {"id": "FOUND-REQ-01", "layer": "foundation", "kind": "required",
                     "text": "Old router.", "source": "ADR-0001"},
                    {"id": "CORE-REQ-01", "layer": "core", "kind": "required",
                     "text": "Old loop.", "source": "ADR-0002"},
                    {"id": "GLOBAL-API-01", "layer": "global", "kind": "api",
                     "text": "Old API.", "source": "deprecated-apis.md"},
                    {"id": "PRES-REQ-01", "layer": "presentation", "kind": "required",
                     "text": "Old shader.", "source": "ADR-0003"},
                ],
            )
            write_adr(root, 1, "Superseded by ADR-0009")
            write_adr(root, 2, "Deprecated")
            write_adr(root, 3, "Accepted")
            new = write_json(root, "control-manifest-ledger.next.json", [])
            result = run("diff", str(new), "--previous", str(previous))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("REMOVED (source superseded)", result.stdout)
            self.assertIn("REMOVED (unexplained)", result.stdout)
            superseded_lines = [
                line for line in result.stdout.splitlines() if "REMOVED (source superseded)" in line
            ]
            self.assertEqual(len(superseded_lines), 2)
            self.assertTrue(any("FOUND-REQ-01" in line for line in superseded_lines))
            self.assertTrue(any("CORE-REQ-01" in line for line in superseded_lines))

            json_result = run("diff", str(new), "--previous", str(previous), "--json")
            data = json.loads(json_result.stdout)
            self.assertEqual(data["removed"]["source superseded"], 2)
            self.assertEqual(data["removed"]["unexplained"], 2)
            reasons = {
                rule["id"]: rule["removed_reason"]
                for rule in data["rules"]
                if rule["transition"] == "removed"
            }
            self.assertEqual(reasons["FOUND-REQ-01"], "source superseded")
            self.assertEqual(reasons["CORE-REQ-01"], "source superseded")
            self.assertEqual(reasons["GLOBAL-API-01"], "unexplained")
            self.assertEqual(reasons["PRES-REQ-01"], "unexplained")

    def test_write_marks_removed_and_carries_first_seen(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous = write_json(
                root,
                "control-manifest-ledger.json",
                [
                    {"id": "CORE-REQ-01", "layer": "core", "kind": "required",
                     "text": "Pool bullets.", "source": "ADR-0002", "first_seen": "2026-11-01"},
                    {"id": "CORE-FORB-01", "layer": "core", "kind": "forbidden",
                     "text": "Never block.", "source": "ADR-0002"},
                ],
                date="2026-11-01",
            )
            new = write_json(
                root,
                "control-manifest-ledger.next.json",
                [
                    {"id": "CORE-REQ-01", "layer": "core", "kind": "required",
                     "text": "Pool bullets.", "source": "ADR-0002"},
                ],
            )
            result = run("diff", str(new), "--previous", str(previous), "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Wrote", result.stdout)
            rules = {rule["id"]: rule for rule in load(new)["rules"]}
            self.assertEqual(rules["CORE-REQ-01"]["first_seen"], "2026-11-01")
            self.assertEqual(rules["CORE-REQ-01"]["transition"], "persisting")
            self.assertEqual(rules["CORE-REQ-01"]["status"], "active")
            self.assertEqual(rules["CORE-FORB-01"]["status"], "removed")
            self.assertEqual(rules["CORE-FORB-01"]["transition"], "removed")
            self.assertEqual(rules["CORE-FORB-01"]["removed_reason"], "unexplained")

    def test_status_sums_active_rules_per_layer_and_lists_unexplained_removals(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_json(
                root,
                "control-manifest-ledger.json",
                [
                    {"id": "FOUND-REQ-01", "layer": "foundation", "kind": "required",
                     "text": "A", "source": "ADR-0001"},
                    {"id": "FOUND-REQ-02", "layer": "foundation", "kind": "required",
                     "text": "B", "source": "ADR-0001"},
                    {"id": "CORE-REQ-01", "layer": "core", "kind": "required",
                     "text": "C", "source": "ADR-0002"},
                    {"id": "CORE-FORB-01", "layer": "core", "kind": "forbidden",
                     "text": "D", "source": "ADR-0002", "status": "removed"},
                    {"id": "GLOBAL-API-01", "layer": "global", "kind": "api",
                     "text": "E", "source": "deprecated-apis.md", "status": "removed"},
                ],
            )
            write_adr(root, 2, "Superseded")
            result = run("status", "--root", str(root), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["layers"]["foundation"], 2)
            self.assertEqual(data["layers"]["core"], 1)
            self.assertEqual(data["active"], 3)
            self.assertEqual(data["removed"]["source superseded"], ["CORE-FORB-01"])
            self.assertEqual(data["removed"]["unexplained"], ["GLOBAL-API-01"])

            text = run("status", "--root", str(root))
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("foundation: 2", text.stdout)
            self.assertIn("REMOVED (unexplained): 1", text.stdout)
            self.assertIn("GLOBAL-API-01", text.stdout)
            self.assertNotIn("CORE-FORB-01", text.stdout)


if __name__ == "__main__":
    unittest.main()
