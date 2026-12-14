"""Evidence checks for /gate-check artifacts.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_gate_evidence.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/gate-evidence.py"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, json.loads(result.stdout or "{}")


def findings(data: dict, check: str) -> list[dict]:
    return [item for item in data.get("findings", []) if item["check"] == check]


class GateEvidenceTests(unittest.TestCase):
    def test_smoke_claim_without_tests_is_blocking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n")
            (root / "src").mkdir()
            write(root, "production/qa/smoke-2026-12-01.md", "# Smoke\nDate: 2026-12-01\n24 passed, 0 failed\n")
            _, data = run(root)
            blocking = [item for item in findings(data, "smoke") if item["severity"] == "blocking"]
            self.assertEqual(len(blocking), 1, data)

    def test_smoke_claim_with_tests_is_not_blocking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n")
            write(root, "tests/unit/test_player.gd", "extends Node\n")
            write(root, "production/qa/smoke-2026-12-01.md", "# Smoke\nDate: 2026-12-01\n24 passed, 0 failed\n")
            _, data = run(root)
            blocking = [item for item in findings(data, "smoke") if item["severity"] == "blocking"]
            self.assertEqual(blocking, [], data)

    def test_cross_review_verdict_and_focus(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root, "design/gdd/gdd-cross-review-2026-12-12.md",
                "## Cross-GDD Review Report\n"
                "Focus: consistency only — design theory not run\n"
                "GDDs Reviewed: 2 of 5 present\n"
                "### Verdict: FAIL\n",
            )
            _, data = run(root)
            entries = findings(data, "cross-review")
            self.assertTrue(any(item["severity"] == "blocking" for item in entries))
            self.assertTrue(any("one pass only" in item["message"] for item in entries))
            self.assertTrue(any("2 of 5" in item["message"] for item in entries))

    def test_skeleton_gdd_is_not_assessed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "design/gdd/combat.md", "# Combat\n\n## Summary\n[To be designed]\n\n## Formulas\n[To be designed]\n")
            _, data = run(root)
            entries = findings(data, "gdd-placeholder")
            self.assertTrue(entries)
            self.assertTrue(all(item["severity"] == "not-assessed" for item in entries), entries)

    def test_adr_placeholder_status_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(
                root, "docs/architecture/adr-0001-core.md",
                "# ADR-0001: Core\n\n## Status\n[Proposed | Accepted]\n\n"
                "## Summary\nSomething.\n\n## Engine Compatibility\n\n## Context\n\n"
                "## Decision\n\n## Consequences\n",
            )
            _, data = run(root)
            entries = findings(data, "adr")
            self.assertTrue(any("template placeholder" in item["message"] for item in entries))
            self.assertFalse(any("1 Accepted" == item["message"] for item in entries))

    def test_strict_exit_codes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "engine:\n  name: Godot\n")
            (root / "src").mkdir()
            write(root, "production/qa/smoke-2026-12-01.md", "# Smoke\n24 passed\n")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--strict"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 1, result.stdout)


if __name__ == "__main__":
    unittest.main()
