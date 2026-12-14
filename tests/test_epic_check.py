"""EPIC.md template validation for /create-epics.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_epic_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/epic-check.py"

EPIC_TEMPLATE = """# Epic: Combat

> **Layer**: Core
> **GDD**: design/gdd/combat.md
> **Architecture Module**: Combat System
> **Status**: Ready
> **Stories**: Not yet created — run `/create-stories combat`

## Overview

Combat.

## Governing ADRs

| ADR | Decision Summary | Engine Risk |
|-----|------------------|-------------|
{governing}

## GDD Requirements

| TR-ID | Requirement | ADR Coverage |
|-------|-------------|--------------|
{requirement}

## Definition of Done

- done
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(
    root: Path,
    *,
    requirement: str = "| TR-combat-001 | Hitbox window | ADR-0003 ✅ |",
    governing: str = "| ADR-0003: Hitbox | Damage window | LOW |",
    index_row: bool = True,
) -> Path:
    write(root, "design/gdd/combat.md", "# Combat\n")
    write(root, "docs/architecture/adr-0003-hitbox.md", "# ADR-0003\n\n## Status\nAccepted\n")
    write(root, "docs/architecture/adr-0005-storage.md", "# ADR-0005\n\n## Status\nProposed\n")
    write(root, "docs/architecture/architecture.md", "# Architecture\n\n## Modules\n\n- Combat System\n")
    write(
        root,
        "docs/architecture/tr-registry.yaml",
        "requirements:\n  - id: TR-combat-001\n    system: combat\n",
    )
    epic = write(
        root,
        "production/epics/combat/EPIC.md",
        EPIC_TEMPLATE.format(requirement=requirement, governing=governing),
    )
    rows = [
        "# Epics Index",
        "",
        "| Epic | Layer | System | GDD | Stories | Status |",
        "|------|-------|--------|-----|---------|--------|",
    ]
    if index_row:
        rows.append("| combat | Core | Combat | design/gdd/combat.md | Not yet created | Ready |")
    write(root, "production/epics/index.md", "\n".join(rows) + "\n")
    return epic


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


def errors(data: dict) -> str:
    return " ".join(
        finding["message"] for finding in data["findings"] if finding["severity"] == "ERROR"
    )


class EpicCheckTests(unittest.TestCase):
    def test_clean_epic_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epic = fixture(root)
            result, data = run_json("--epic", str(epic), "--root", str(root), "--strict")
            self.assertEqual(result.returncode, 0, data)
            self.assertEqual(data["findings"], [])
            self.assertEqual(data["errors"], 0)

    def test_covered_by_proposed_adr_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epic = fixture(
                root,
                requirement="| TR-combat-001 | Hitbox window | ADR-0005 ✅ |",
                governing="| ADR-0005: Storage | Save format | LOW |",
            )
            result, data = run_json("--epic", str(epic), "--root", str(root), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertGreaterEqual(data["errors"], 1)
            self.assertIn("requires an Accepted ADR", errors(data))
            self.assertIn("ADR-0005 Proposed", errors(data))

    def test_missing_adr_file_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epic = fixture(
                root,
                requirement="| TR-combat-001 | Hitbox window | ADR-0009 ✅ |",
                governing="| ADR-0009: Ghost | Not written | LOW |",
            )
            result, data = run_json("--epic", str(epic), "--root", str(root), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("ADR-0009 does not exist", errors(data))

    def test_tr_not_in_registry_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epic = fixture(root, requirement="| TR-combat-002 | Combo window | ADR-0003 ✅ |")
            result, data = run_json("--epic", str(epic), "--root", str(root), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("TR-combat-002 is not in docs/architecture/tr-registry.yaml", errors(data))

    def test_missing_index_row_is_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epic = fixture(root, index_row=False)
            result, data = run_json("--epic", str(epic), "--root", str(root), "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("no row for epic 'combat'", errors(data))


if __name__ == "__main__":
    unittest.main()
