"""Contract check for the stage record and the stage report.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_stage_report_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/stage-report-check.py"
RECORD = "production/session-state/project-stage.json"
PROJECT_YAML = "project:\n  stage: Technical Setup\n"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def evidence() -> list[dict]:
    return [
        {"artifact": "design/gdd/game-concept.md", "exists": True, "supports_stage": "Concept"},
        {"artifact": "design/gdd/systems-index.md", "exists": True, "supports_stage": "Systems Design"},
        {"artifact": "docs/architecture/architecture.md", "exists": True, "supports_stage": "Technical Setup"},
        {"artifact": "production/epics/**/story-*.md", "exists": False, "supports_stage": "Pre-Production"},
    ]


def record(**overrides) -> dict:
    data = {
        "schema": 1,
        "stage": "Technical Setup",
        "observed_stage": "Technical Setup",
        "next_stage": "Pre-Production",
        "configured": {"stage": "Technical Setup", "source": "project.yaml", "agrees": True},
        "confidence": "high",
        "evidence": evidence(),
        "contradictions": [],
        "gaps_to_next": [],
    }
    data.update(overrides)
    return data


def run(root: Path, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root), "--json"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, json.loads(result.stdout or "{}")


def checks(data: dict, level: str | None = None) -> list[str]:
    return [
        item["check"]
        for item in data.get("findings", [])
        if level is None or item["level"] == level
    ]


class StageReportCheckTests(unittest.TestCase):
    def test_coherent_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", PROJECT_YAML)
            write(root, RECORD, json.dumps(record(), indent=2))
            result, data = run(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data["findings"], [])
            self.assertEqual(data["summary"], {"errors": 0, "warnings": 0})

    def test_confidence_mismatch_is_a_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", PROJECT_YAML)
            only_one = [{"artifact": "design/gdd/game-concept.md", "exists": True, "supports_stage": "Concept"}]
            write(root, RECORD, json.dumps(record(confidence="high", evidence=only_one), indent=2))
            _, data = run(root)
            self.assertIn("confidence", checks(data, "warning"))
            warning = next(item for item in data["findings"] if item["check"] == "confidence")
            self.assertIn("1 supporting row", warning["message"])

    def test_unexplained_contradiction_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", PROJECT_YAML)
            write(
                root,
                RECORD,
                json.dumps(record(contradictions=[{"artifact": "production/epics/**/story-*.md"}]), indent=2),
            )
            _, data = run(root)
            self.assertIn("contradiction", checks(data, "error"))

    def test_next_stage_out_of_order_is_an_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "project:\n  stage: Concept\n")
            write(
                root,
                RECORD,
                json.dumps(
                    record(stage="Concept", observed_stage="Concept", next_stage="Production"),
                    indent=2,
                ),
            )
            _, data = run(root)
            self.assertIn("next-stage", checks(data, "error"))

    def test_configured_divergence_must_be_named(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", "project:\n  stage: Production\n")
            unnamed = record(stage="Concept", observed_stage="Concept", next_stage="Systems Design")
            unnamed.pop("configured")
            write(root, RECORD, json.dumps(unnamed, indent=2))
            _, data = run(root)
            self.assertIn("configured", checks(data, "error"))

            named = dict(unnamed)
            named["configured"] = {"stage": "Production", "source": "project.yaml", "agrees": False}
            write(root, RECORD, json.dumps(named, indent=2))
            _, data = run(root)
            self.assertNotIn("configured", checks(data))

    def test_not_assessed_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root, "project.yaml", PROJECT_YAML)
            row = {"artifact": "design/gdd/systems-index.md", "exists": None, "supports_stage": "Systems Design"}
            write(root, RECORD, json.dumps(record(confidence="medium", evidence=[row]), indent=2))
            _, data = run(root)
            self.assertIn("evidence", checks(data, "error"))

            row["reason"] = "index unreadable"
            write(root, RECORD, json.dumps(record(confidence="medium", evidence=[row]), indent=2))
            _, data = run(root)
            self.assertNotIn("evidence", checks(data, "error"))

    def test_coherent_report(self):
        report = """# Project Stage Analysis

**Date**: 2026-12-15
**Stage**: Technical Setup
**Stage Confidence**: PASS

## Completeness Overview
- Design: 67% (4 docs, 2 gaps)
- Code: 50% (40 files, 3 systems)
- Architecture: 75% (3 ADRs, 1 gaps)
- Production: 50% (2 stories in progress)
- Tests: 40% (12 test files)

## Stage Classification Rationale
**Configured stage**: `project.yaml` says Technical Setup
**Observed stage**: Technical Setup
- `design/gdd/game-concept.md` is present
"""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write(root, "production/project-stage-report.md", report)
            _, data = run(root, "--report", str(path))
            self.assertEqual(data["findings"], [])

    def test_report_numbers_and_evidence(self):
        report = """# Project Stage Analysis

**Stage**: Technical Setup

## Completeness Overview
- Design: 90% (4 docs, 2 gaps)
- Code: 50% (40 files, 3 systems)
- Architecture: 75% (3 ADRs, 1 gaps)
- Production: 50% (2 stories in progress)
- Tests: 40% (12 test files)

## Stage Classification Rationale
**Observed stage**: Technical Setup
"""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write(root, "production/project-stage-report.md", report)
            result, data = run(root, "--report", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("completeness", checks(data, "warning"))
            self.assertIn("stage-evidence", checks(data, "error"))
            strict, _ = run(root, "--report", str(path), "--strict")
            self.assertEqual(strict.returncode, 1)


if __name__ == "__main__":
    unittest.main()
