"""Contract checks for the /propagate-design-change impact report.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_propagate_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/propagate-check.py"
GDD = "design/gdd/combat-system.md"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def fixture(root: Path) -> None:
    write(root, GDD, "# Combat\n\nDamage is 5 per hit.\n")
    write(root, "docs/architecture/adr-0001-hitbox.md", "# ADR-0001\n")
    write(root, "docs/architecture/adr-0002-damage.md", "# ADR-0002\n")
    write(root, "docs/architecture/adr-0003-turn-order.md", "# ADR-0003\n")


def block(
    adr: str,
    status: str,
    title: str = "Title",
    assumed: str | None = '"old rule"',
    now: str | None = '"new rule"',
    action: str | None = "Review and update",
) -> str:
    lines = [f"### {adr}: {title}", f"Status: {status}", ""]
    if assumed is not None:
        lines += ["What the ADR assumed about this GDD:", f"  {assumed}", ""]
    if now is not None:
        lines += ["What the GDD now says:", f"  {now}", ""]
    lines += ["Assessment:", "  the decision is assessed", ""]
    if action is not None:
        lines += ["Recommended action:", f"  {action}", ""]
    return "\n".join(lines)


def build(
    m: int,
    still_valid: tuple[str, ...] = (),
    needs_review: tuple[str, ...] = (),
    likely: tuple[str, ...] = (),
    nr_count: int | None = None,
    ls_count: int | None = None,
    verdict: str | None = None,
    extra: tuple[str, ...] = (),
) -> str:
    nr_count = len(needs_review) if nr_count is None else nr_count
    ls_count = len(likely) if ls_count is None else ls_count
    parts = [
        "## Design Change Impact Report",
        f"GDD: {GDD}",
        "Date: 2026-12-14",
        "Changes detected: 1 sections changed",
        f"ADRs referencing this GDD: {m}",
        "",
        "### Not Affected",
        *still_valid,
        "",
        f"### Needs Review ({nr_count})",
        *needs_review,
        "",
        f"### Likely Superseded ({ls_count})",
        *likely,
        "",
        *extra,
    ]
    if verdict is not None:
        parts.append(f"Verdict: {verdict}")
    return "\n".join(parts) + "\n"


def check(root: Path, text: str, *args: str) -> subprocess.CompletedProcess:
    report = write(root, "report.md", text)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report), "--doc", GDD, "--root", str(root), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )


class PropagateCheckTests(unittest.TestCase):
    def test_clean_report_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(
                3,
                still_valid=(block("ADR-0001", "Still Valid", action="Keep as-is"),),
                needs_review=(block("ADR-0002", "Needs Review"),),
                likely=(block("ADR-0003", "Likely Superseded", action="Mark Superseded and write a new ADR"),),
                verdict="COMPLETE",
            )
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("0 error", result.stdout)

    def test_m_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(
                3,
                needs_review=(block("ADR-0001", "Needs Review"), block("ADR-0002", "Needs Review")),
                nr_count=2,
            )
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("m-count", result.stdout)
            self.assertIn("declares 3", result.stdout)
            self.assertIn("report.md:5", result.stdout)

    def test_duplicate_adr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(
                2,
                needs_review=(block("ADR-0001", "Needs Review"), block("ADR-0001", "Needs Review")),
                nr_count=2,
            )
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("duplicate-adr", result.stdout)
            self.assertIn("first at line", result.stdout)

    def test_needs_review_without_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(1, needs_review=(block("ADR-0001", "Needs Review", action=None),), nr_count=1)
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("recommended-action", result.stdout)

    def test_still_valid_without_quotes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(1, still_valid=(block("ADR-0001", "Still Valid", now=None),))
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("quote", result.stdout)
            self.assertIn("what the gdd now says", result.stdout)

    def test_missing_adr_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(1, needs_review=(block("ADR-0009", "Needs Review"),), nr_count=1)
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("adr-file", result.stdout)
            self.assertIn("ADR-0009", result.stdout)

    def test_group_heading_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(1, needs_review=(block("ADR-0001", "Needs Review"),), nr_count=2)
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("group-count", result.stdout)
            self.assertIn("'### Needs Review (2)' but 1 block(s)", result.stdout)

    def test_verdict_blocked_needs_reason(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(1, needs_review=(block("ADR-0001", "Needs Review"),), nr_count=1, verdict="BLOCKED")
            result = check(root, text, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("Verdict: BLOCKED without a reason", result.stdout)

    def test_not_assessed_names_missing_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            bare = build(
                1,
                needs_review=(block("ADR-0001", "Needs Review"),),
                nr_count=1,
                extra=("TD-CHANGE-IMPACT: NOT ASSESSED",),
            )
            result = check(root, bare, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("not-assessed", result.stdout)
            named = build(
                1,
                needs_review=(block("ADR-0001", "Needs Review"),),
                nr_count=1,
                extra=("TD-CHANGE-IMPACT: NOT ASSESSED — playtest data",),
            )
            result = check(root, named, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture(root)
            text = build(1, needs_review=(block("ADR-0001", "Needs Review"),), nr_count=1)
            result = check(root, text, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["counts"]["error"], 0)
            self.assertEqual(data["blocks"], 1)


if __name__ == "__main__":
    unittest.main()
