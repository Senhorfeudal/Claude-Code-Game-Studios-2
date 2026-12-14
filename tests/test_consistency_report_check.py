"""Consistency report contract for /consistency-check Phase 5.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_consistency_report_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/consistency-report-check.py"


def conflict(
    entity: str = "goblin",
    severity: str = "blocking",
    sources: list[tuple[str, int, str, str]] | None = None,
    resolution: str = "→ Resolution needed: update economy.md to 40",
) -> str:
    mark = "🔴" if severity == "blocking" else "⚠️"
    lines = [f"{mark} {entity} ({severity})"]
    if sources is None:
        sources = [
            ("design/gdd/combat.md", 42, "health = 40", " (source)"),
            ("design/gdd/economy.md", 118, "health = 55", ""),
        ]
    for path, line, value, tag in sources:
        lines.append(f"   {path}:{line}{tag}: {value}")
    if resolution:
        lines.append(f"   {resolution}")
    return "\n".join(lines)


def report(
    conflicts: str = "",
    counts: str = "Conflicts: 0 total (0 blocking, 0 warning)",
    verdict: str = "PASS",
    corrections: str = "",
) -> str:
    return f"""## Consistency Check Report
Date: 2026-12-14
Registry entries checked: 1 entities, 0 items, 0 formulas, 0 constants
GDDs scanned: 2 (combat.md, economy.md)
Scope: all GDD sections
{counts}

---

### Conflicts Found (must resolve before architecture)

{conflicts}

---

{corrections}

Verdict: {verdict}
"""


def write_gdd(root: Path, name: str, lines: int) -> None:
    path = root / "design/gdd" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(f"line {number}" for number in range(1, lines + 1)), encoding="utf-8")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )


def check(root: Path, text: str, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    path = root / "report.md"
    path.write_text(text, encoding="utf-8")
    result = run(root, "--report", str(path), "--root", str(root), "--json", *args)
    return result, json.loads(result.stdout)


def errors(data: dict) -> list[dict]:
    return [problem for problem in data["problems"] if problem["severity"] == "error"]


class ConsistencyReportCheckTests(unittest.TestCase):
    def test_single_source_conflict_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = report(
                conflict(sources=[("design/gdd/combat.md", 42, "health = 40", " (source)")]),
                counts="Conflicts: 1 total (1 blocking, 0 warning)",
                verdict="CONFLICTS FOUND",
            )
            result, data = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            found = [problem for problem in errors(data) if problem["check"] == "conflict-sources"]
            self.assertEqual(len(found), 1)
            self.assertIn("only one GDD source", found[0]["message"])

    def test_summary_counts_must_match_the_blocks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = report(
                conflict(),
                counts="Conflicts: 3 total (2 blocking, 1 warning)",
                verdict="CONFLICTS FOUND",
            )
            _, data = check(root, text)
            mismatches = [problem for problem in errors(data) if problem["check"] == "summary-count"]
            self.assertEqual(len(mismatches), 3)
            self.assertTrue(any("3 total" in problem["message"] for problem in mismatches))

    def test_source_without_a_value_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = report(
                conflict(
                    sources=[
                        ("design/gdd/combat.md", 42, "health = 40", " (source)"),
                        ("design/gdd/economy.md", 118, "health", ""),
                    ]
                ),
                counts="Conflicts: 1 total (1 blocking, 0 warning)",
                verdict="CONFLICTS FOUND",
            )
            _, data = check(root, text)
            found = [problem for problem in errors(data) if problem["check"] == "source-value"]
            self.assertEqual(len(found), 1)
            self.assertIn("design/gdd/economy.md:118", found[0]["message"])

    def test_orphan_correction_row_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            corrections = (
                "### Registry Corrections\n\n"
                "| Entity | Field | Registry value | Corrected value |\n"
                "|---|---|---|---|\n"
                "| slime | health | 10 | 12 |\n"
            )
            text = report(
                conflict(),
                counts="Conflicts: 1 total (1 blocking, 0 warning)",
                verdict="CONFLICTS FOUND",
                corrections=corrections,
            )
            _, data = check(root, text)
            found = [problem for problem in errors(data) if problem["check"] == "correction-orphan"]
            self.assertEqual(len(found), 1)
            self.assertIn("slime", found[0]["message"])

    def test_clean_report_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_gdd(root, "combat.md", 60)
            write_gdd(root, "economy.md", 130)
            corrections = (
                "### Registry Corrections\n\n"
                "| Entity | Field | Registry value | Corrected value |\n"
                "|---|---|---|---|\n"
                "| goblin | health | 40 | 55 |\n"
            )
            text = report(
                conflict(),
                counts="Conflicts: 1 total (1 blocking, 0 warning)",
                verdict="CONFLICTS FOUND",
                corrections=corrections,
            )
            result, data = check(root, text, "--strict")
            self.assertEqual(result.returncode, 0, data["problems"])
            self.assertEqual(data["counts"]["error"], 0)
            self.assertEqual(data["counts"]["warning"], 0)
            self.assertEqual(data["conflicts"], {"total": 1, "blocking": 1, "warning": 0})

    def test_registry_correction_needed_but_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = report(
                conflict(resolution="→ Update the registry entry for goblin to 40"),
                counts="Conflicts: 1 total (1 blocking, 0 warning)",
                verdict="CONFLICTS FOUND",
            )
            _, data = check(root, text)
            found = [problem for problem in errors(data) if problem["check"] == "correction-missing"]
            self.assertEqual(len(found), 1)
            self.assertIn("goblin", found[0]["message"])

    def test_placeholder_and_unknown_verdict(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = report(
                conflict(entity="[Entity]"),
                counts="Conflicts: 1 total (1 blocking, 0 warning)",
                verdict="DONE",
            )
            _, data = check(root, text)
            checks = {problem["check"] for problem in errors(data)}
            self.assertIn("placeholder", checks)
            self.assertIn("verdict", checks)


if __name__ == "__main__":
    unittest.main()
