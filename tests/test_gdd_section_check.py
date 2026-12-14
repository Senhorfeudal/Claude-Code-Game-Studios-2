"""GDD section and content checks for /design-system Phase 5.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_gdd_section_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/gdd-section-check.py"

CLEAN = """# Combat

## Summary

Combat resolves hits.

## Overview

Combat resolves hits between actors.

## Player Fantasy

Every hit lands with weight.

## Detailed Design

### Core Rules

Damage is `damage = base * multiplier`.

## Formulas

The damage formula is defined as:

`damage = base * multiplier`

| Variable | Type | Range | Source | Description |
|----------|------|-------|--------|-------------|
| damage | float | 1–100 | calculated | final damage |
| base | float | 1–50 | data file | base damage |
| multiplier | float | 1–2 | data file | combo multiplier |

## Edge Cases

- **If base is 0**: damage is 0 and no hit feedback plays.

## Dependencies

- `design/gdd/movement.md`

## Tuning Knobs

| Knob | Default | Range | Notes |
|------|---------|-------|-------|
| combo_window | 0.4 | 0.1–1.0 | seconds to chain |

## Cross-References

| Element | Target |
|---------|--------|
| `combo_window` | `design/gdd/movement.md` |

## Acceptance Criteria

- **GIVEN** a hit, **WHEN** base is 10 and multiplier is 2, **THEN** damage is 20.
"""


class GddSectionCheckTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        (self.root / "design/gdd").mkdir(parents=True)
        (self.root / "design/gdd/movement.md").write_text(
            "# Movement\n\ncombo_window: 0.4\n", encoding="utf-8"
        )
        self.write_gdd(CLEAN)

    def tearDown(self):
        self._temporary.cleanup()

    def write_gdd(self, text: str) -> Path:
        path = self.root / "design/gdd/combat.md"
        path.write_text(text, encoding="utf-8")
        return path

    def run_check(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--gdd",
                str(self.root / "design/gdd/combat.md"),
                "--root",
                str(self.root),
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_clean_gdd_passes_strict(self):
        result = self.run_check("--tier", "full", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("ERROR", result.stdout)

        as_json = self.run_check("--tier", "full", "--json")
        self.assertEqual(as_json.returncode, 0, as_json.stderr)
        data = json.loads(as_json.stdout)
        self.assertEqual(data["counts"], {"error": 0, "warning": 0, "info": 0})
        self.assertEqual(data["problems"], [])

    def test_missing_required_section(self):
        text = CLEAN.split("## Dependencies")[0] + "## Acceptance Criteria\n\n- damage is 20\n"
        self.write_gdd(text)
        result = self.run_check("--tier", "full", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("required-section", result.stdout)
        self.assertIn("Dependencies", result.stdout)
        # Without --strict the same errors are reported but do not fail the run.
        self.assertEqual(self.run_check("--tier", "full").returncode, 0)

    def test_placeholder_left_in_required_section(self):
        text = CLEAN.replace("Combat resolves hits between actors.", "[To be designed]")
        self.write_gdd(text)
        result = self.run_check("--tier", "full", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR", result.stdout)
        self.assertIn("placeholder", result.stdout)
        self.assertIn("Overview", result.stdout)
        self.assertIn("combat.md:", result.stdout)

    def test_undefined_formula_variable(self):
        text = CLEAN.replace(
            "`damage = base * multiplier`\n\n| Variable",
            "`damage = base * combo_bonus`\n\n| Variable",
        )
        self.write_gdd(text)
        result = self.run_check("--tier", "full", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("formula-variable", result.stdout)
        self.assertIn("combo_bonus", result.stdout)

    def test_untestable_acceptance_criterion(self):
        text = CLEAN.replace(
            "- **GIVEN** a hit, **WHEN** base is 10 and multiplier is 2, **THEN** damage is 20.",
            "- The combat feels fun.",
        )
        self.write_gdd(text)
        result = self.run_check("--tier", "full", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("acceptance-criteria", result.stdout)
        self.assertIn("feels", result.stdout)

    def test_missing_dependency(self):
        text = CLEAN.replace(
            "- `design/gdd/movement.md`\n\n## Tuning Knobs",
            "- `design/gdd/missing.md`\n\n## Tuning Knobs",
        )
        self.write_gdd(text)
        result = self.run_check("--tier", "full", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("dependency-missing", result.stdout)
        self.assertIn("missing.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
