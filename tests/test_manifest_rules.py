"""Candidate rule extraction for /create-control-manifest.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_manifest_rules.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/manifest-rules.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def adr(
    number: int,
    layer: str = "Foundation",
    status: str = "Accepted",
    decision: str = "Use circles.",
    alternatives: str = "",
    performance: str = "",
    engine_apis: str = "None",
) -> str:
    return f"""# ADR-{number:04d}: Fixture {number}

## Status
{status}

## Engine Compatibility

| Field | Value |
|-------|-------|
| **Engine** | Godot 4.7 |
| **Domain** | Core |
| **Layer** | {layer} |
| **Knowledge Risk** | LOW |
| **Post-Cutoff APIs Used** | {engine_apis} |
| **Verification Required** | None |

## Decision

{decision}

## Alternatives Considered

{alternatives}

## Performance Implications

{performance}
"""


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_json(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = run(root, *args, "--json")
    return result, json.loads(result.stdout or "{}")


class ManifestRulesTests(unittest.TestCase):
    def test_must_line_is_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "docs/architecture/adr-0001-save.md",
                adr(1, layer="Core", decision="The save service must serialize through the event bus."),
            )
            result, data = run_json(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(data["rules"]), 1)
            rule = data["rules"][0]
            self.assertEqual(rule["kind"], "required")
            self.assertEqual(rule["layer"], "Core")
            self.assertEqual(rule["source"], "ADR-0001")
            self.assertIn("must serialize", rule["rule"])

    def test_never_line_is_forbidden(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "docs/architecture/adr-0002-ecs.md",
                adr(2, alternatives="Never mutate a component owned by another system."),
            )
            _, data = run_json(root)
            self.assertEqual(data["rules"][0]["kind"], "forbidden")
            self.assertIn("Never mutate", data["rules"][0]["rule"])

    def test_performance_budget_is_guardrail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "docs/architecture/adr-0003-frame.md",
                adr(3, layer="Presentation", performance="Frame budget: max 16 ms per frame."),
            )
            _, data = run_json(root)
            self.assertEqual(data["rules"][0]["kind"], "guardrail")
            self.assertEqual(data["rules"][0]["layer"], "Presentation")

    def test_engine_api_constraint(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "docs/architecture/adr-0004-physics.md",
                adr(4, engine_apis="`PhysicsServer3D.body_test_motion`"),
            )
            _, data = run_json(root)
            self.assertEqual(data["rules"][0]["kind"], "engine")
            self.assertIn("PhysicsServer3D", data["rules"][0]["rule"])
            self.assertEqual(data["rules"][0]["section"], "Engine Compatibility")

    def test_repeated_rule_is_deduplicated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            same = "The event bus must deliver in order."
            write(root, "docs/architecture/adr-0001-bus.md", adr(1, decision=same))
            write(root, "docs/architecture/adr-0002-bus.md", adr(2, decision=same))
            _, data = run_json(root)
            self.assertEqual(data["summary"]["duplicates_removed"], 1)
            self.assertEqual(len(data["rules"]), 1)
            self.assertEqual(data["rules"][0]["source"], "ADR-0001")

    def test_adr_without_rules_is_listed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "docs/architecture/adr-0005-plain.md", adr(5))
            result = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("no extractable rules", result.stdout)
            self.assertIn("ADR-0005", result.stdout)

    def test_proposed_adr_is_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "docs/architecture/adr-0006-proposed.md",
                adr(6, status="Proposed", decision="The loader must stream assets."),
            )
            _, data = run_json(root)
            self.assertEqual(data["summary"]["accepted"], 0)
            self.assertEqual(data["rules"], [])
            self.assertEqual(data["summary"]["skipped"], [{"id": "ADR-0006", "status": "Proposed"}])

    def test_missing_section_is_noted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root,
                "docs/architecture/adr-0007-short.md",
                "# ADR-0007: Short\n\n## Status\nAccepted\n\n## Decision\n\nThe router must preload scenes.\n",
            )
            result = run(root)
            self.assertIn("missing section(s):", result.stdout)
            self.assertIn("Engine Compatibility", result.stdout)

    def test_out_writes_a_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "docs/architecture/adr-0001-save.md", adr(1, decision="The save service must flush."))
            out = root / "scratch/rules.md"
            result = run(root, "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(out.read_text(encoding="utf-8"), result.stdout)

    def test_out_refuses_the_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "docs/architecture/adr-0001-save.md", adr(1, decision="The save service must flush."))
            out = root / "docs/architecture/control-manifest.md"
            result = run(root, "--out", str(out))
            self.assertEqual(result.returncode, 2)
            self.assertIn("control manifest", result.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
