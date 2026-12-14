"""Authoring state for /design-system: init, mark, status and diff.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_design_system_state.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/design-system-state.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


class DesignSystemStateTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        (self.root / "design/gdd").mkdir(parents=True)
        (self.root / "design/gdd/combat.md").write_text(
            "# Combat\n\n## Summary\n\nA short summary.\n", encoding="utf-8"
        )

    def tearDown(self):
        self._temporary.cleanup()

    def init(self, *extra: str) -> subprocess.CompletedProcess:
        result = run(
            self.root,
            "init",
            "--system",
            "combat",
            "--gdd",
            "design/gdd/combat.md",
            *extra,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def mark(self, section: str, status: str, *extra: str) -> subprocess.CompletedProcess:
        return run(
            self.root,
            "mark",
            "--system",
            "combat",
            "--section",
            section,
            "--status",
            status,
            *extra,
        )

    def status(self) -> dict:
        result = run(self.root, "status", "--system", "combat", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_init_mark_status_resume_point(self):
        self.init("--tier", "standard", "--sections", "Summary,Overview,Detailed Design")
        state_path = self.root / "production/session-state/design-system-combat.json"
        self.assertTrue(state_path.is_file())
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["tier"], "standard")
        self.assertEqual(state["current_section"], "Summary")
        # The state never lives under design/gdd/, which other skills glob.
        self.assertFalse((self.root / "design/gdd/design-system-combat.json").exists())

        result = self.mark("Summary", "approved")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.status()
        self.assertEqual(data["resume"], "Overview")
        self.assertEqual(data["counts"], {"pending": 2, "drafted": 0, "approved": 1})

        self.assertEqual(self.mark("Overview", "drafted").returncode, 0)
        data = self.status()
        # A drafted section still needs its approval, so it stays the resume point.
        self.assertEqual(data["resume"], "Overview")

        self.assertEqual(self.mark("Overview", "approved").returncode, 0)
        self.assertEqual(self.status()["resume"], "Detailed Design")

        self.assertEqual(self.mark("Detailed Design", "approved").returncode, 0)
        data = self.status()
        self.assertEqual(data["resume"], "")
        self.assertEqual(data["counts"], {"pending": 0, "drafted": 0, "approved": 3})

    def test_approved_section_hash_change_is_detected(self):
        self.init("--sections", "Summary,Overview")
        self.assertEqual(self.mark("Summary", "approved").returncode, 0)
        self.assertEqual(self.status()["stale_approvals"], [])

        (self.root / "design/gdd/combat.md").write_text(
            "# Combat\n\n## Summary\n\nEdited after approval.\n", encoding="utf-8"
        )
        data = self.status()
        self.assertEqual(len(data["stale_approvals"]), 1)
        self.assertEqual(data["stale_approvals"][0]["section"], "Summary")
        self.assertNotEqual(
            data["stale_approvals"][0]["approved_hash"],
            data["stale_approvals"][0]["current_hash"],
        )

        text = run(self.root, "status", "--system", "combat")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("STALE: Summary", text.stdout)
        self.assertIn("re-review", text.stdout)

    def test_approve_requires_the_gdd_hash(self):
        self.init("--sections", "Summary")
        (self.root / "design/gdd/combat.md").unlink()
        result = self.mark("Summary", "approved")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GDD not found", result.stderr)

    def test_diff_prints_changes_since_last_mark(self):
        self.init("--sections", "Summary,Overview")
        self.assertEqual(self.mark("Summary", "drafted").returncode, 0)
        result = self.mark(
            "Summary",
            "approved",
            "--decision",
            "one-paragraph overview",
            "--registry-entry",
            "combat.summary",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        diff = run(self.root, "diff", "--system", "combat")
        self.assertEqual(diff.returncode, 0, diff.stderr)
        self.assertIn("Summary: drafted → approved", diff.stdout)
        self.assertIn("+ one-paragraph overview", diff.stdout)
        self.assertIn("+ combat.summary", diff.stdout)
        self.assertIn("current_section: Summary → Overview", diff.stdout)

    def test_init_refuses_to_overwrite_without_force(self):
        self.init("--sections", "Summary")
        result = run(
            self.root, "init", "--system", "combat", "--gdd", "design/gdd/combat.md"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--force", result.stderr)

        forced = run(
            self.root,
            "init",
            "--system",
            "combat",
            "--gdd",
            "design/gdd/combat.md",
            "--force",
            "--sections",
            "Summary,Overview",
        )
        self.assertEqual(forced.returncode, 0, forced.stderr)
        state = json.loads(
            (self.root / "production/session-state/design-system-combat.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual([section["name"] for section in state["sections"]], ["Summary", "Overview"])

    def test_unknown_section_is_an_error(self):
        self.init("--sections", "Summary")
        result = self.mark("Overveiw", "approved")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown section", result.stderr)


if __name__ == "__main__":
    unittest.main()
