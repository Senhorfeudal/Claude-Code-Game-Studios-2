"""ADR validation for /architecture-decision.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_adr_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/adr-check.py"
TEMPLATE = (
    Path(__file__).resolve().parents[1]
    / ".claude/docs/templates/architecture-decision-record.md"
)
REGISTRY = """version: 1
requirements:
  - id: TR-combat-001
    system: combat
    gdd: design/gdd/combat.md
    requirement: "Hitbox resolves combat"
    status: active
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def adr_text(
    status: str = "Proposed",
    depends: str = "None",
    tr: str = "TR-combat-001",
    gdd: str = "combat.md",
    date_value: str = "2020-01-02",
    last_verified: str = "2020-02-03",
    include_risks: bool = True,
    heading: str = "# ADR-0003: Hitbox",
) -> str:
    risks = "## Risks\n- Missed hits: add tests.\n\n" if include_risks else ""
    return f"""{heading}

## Status
{status}

## Date
{date_value}

## Last Verified
{last_verified}

## Decision Makers
Game designer

## Summary
Hitboxes resolve combat. They are authored per attack.

## Engine Compatibility

| Field | Value |
|-------|-------|
| **Engine** | Web |
| **Domain** | Physics |
| **Layer** | Foundation |
| **Knowledge Risk** | LOW |
| **References Consulted** | docs/engine-reference/web/modules/physics.md |
| **Post-Cutoff APIs Used** | None |
| **Verification Required** | None |

## ADR Dependencies

| Field | Value |
|-------|-------|
| **Depends On** | {depends} |
| **Enables** | None |
| **Blocks** | None |
| **Ordering Note** | None |

## Context

### Problem Statement
Hitboxes are undefined.

## Decision

Use circles.

## Alternatives Considered

### Alternative 1: Boxes
- **Description**: boxes
- **Pros**: simple
- **Cons**: no
- **Estimated Effort**: less
- **Rejection Reason**: wrong shape

## Consequences

### Positive
- hits land

### Negative
- none

### Neutral
- none

{risks}## GDD Requirements Addressed

| GDD System | Requirement | How This ADR Addresses It |
|------------|-------------|--------------------------|
| {gdd} | {tr} hitbox | circles |

## Performance Implications
- **CPU**: low
- **Memory**: low
- **Load Time**: low
- **Network**: none

## Migration Plan
None.

## Validation Criteria
Hits match.

## Related
- None
"""


def run(root: Path, adr: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--adr", str(adr), "--root", str(root), "--json", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def problems(result: subprocess.CompletedProcess) -> list[dict]:
    return json.loads(result.stdout or "{}").get("problems", [])


class AdrCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        write(
            self.root,
            ".claude/docs/templates/architecture-decision-record.md",
            TEMPLATE.read_text(encoding="utf-8"),
        )
        write(self.root, "design/gdd/combat.md", "# Combat\n")
        write(self.root, "docs/architecture/tr-registry.yaml", REGISTRY)

    def check(self, text: str, *args: str) -> subprocess.CompletedProcess:
        path = write(self.root, "docs/architecture/adr-0003-hitbox.md", text)
        return run(self.root, path, *args)

    def test_clean_adr_passes_strict(self):
        result = self.check(adr_text(), "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        counts = json.loads(result.stdout)["counts"]
        self.assertEqual(counts["error"], 0)
        self.assertEqual(counts["warning"], 0)

    def test_placeholder_status_is_an_error(self):
        result = self.check(
            adr_text(status="[Proposed | Accepted | Deprecated | Superseded by ADR-XXXX]")
        )
        checks = {item["check"] for item in problems(result)}
        self.assertIn("placeholder", checks)

    def test_missing_required_section(self):
        result = self.check(adr_text(include_risks=False))
        entries = [item for item in problems(result) if item["check"] == "required-section"]
        self.assertTrue(entries)
        self.assertIn("Risks", entries[0]["message"])

    def test_missing_dependency_adr(self):
        result = self.check(adr_text(depends="ADR-0099"))
        entries = [item for item in problems(result) if item["check"] == "dependency-exists"]
        self.assertTrue(entries)
        self.assertIn("ADR-0099", entries[0]["message"])

    def test_tr_not_in_registry(self):
        result = self.check(adr_text(tr="TR-combat-999"))
        checks = {item["check"] for item in problems(result)}
        self.assertIn("tr-registry", checks)

    def test_missing_gdd_path(self):
        result = self.check(adr_text(gdd="missing.md"))
        entries = [item for item in problems(result) if item["check"] == "gdd-path"]
        self.assertTrue(entries)
        self.assertIn("missing.md", entries[0]["message"])

    def test_superseded_without_successor(self):
        result = self.check(adr_text(status="Superseded"))
        checks = {item["check"] for item in problems(result)}
        self.assertIn("status-successor", checks)

    def test_accepted_depending_on_proposed_is_a_warning(self):
        write(
            self.root,
            "docs/architecture/adr-0002-inventory.md",
            "# ADR-0002: Inventory\n\n## Status\nProposed\n",
        )
        result = self.check(adr_text(status="Accepted", depends="ADR-0002"), "--strict")
        entries = [item for item in problems(result) if item["check"] == "dependency-status"]
        self.assertTrue(entries)
        self.assertEqual(entries[0]["severity"], "warning")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_heading_number_must_match_file_name(self):
        result = self.check(adr_text(heading="# ADR-0007: Hitbox"))
        checks = {item["check"] for item in problems(result)}
        self.assertIn("heading-number", checks)


if __name__ == "__main__":
    unittest.main()
