"""Resumable iteration ledger for /skill-improve.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_skill_improve_ledger.py -v
"""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/skill-improve-ledger.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def ledger(root: Path, skill: str) -> Path:
    return root / "studio-tests/results" / f"skill-improve-{skill}.json"


def load(root: Path, skill: str) -> dict:
    return json.loads(ledger(root, skill).read_text(encoding="utf-8"))


class SkillImproveLedgerTests(unittest.TestCase):
    def test_start_record_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            skill_file = root / ".claude/skills/demo/SKILL.md"
            skill_file.parent.mkdir(parents=True)
            skill_file.write_text("---\nname: demo\n---\n", encoding="utf-8")

            result = run(root, "start", "--skill", "demo", "--mode", "static", "--score", "3")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(ledger(root, "demo").is_file())

            result = run(
                root, "record", "--skill", "demo",
                "--change", "Added a Next Steps section",
                "--files", "SKILL.md,references/phase-7.md",
                "--score-before", "3", "--score-after", "1",
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            data = load(root, "demo")
            self.assertEqual(data["skill"], "demo")
            self.assertEqual(data["mode"], "static")
            self.assertEqual(data["baseline"], 3)
            self.assertEqual(data["status"], "in-progress")
            self.assertEqual(len(data["iterations"]), 1)
            iteration = data["iterations"][0]
            self.assertEqual(iteration["n"], 1)
            self.assertRegex(iteration["date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertEqual(iteration["files"], ["SKILL.md", "references/phase-7.md"])
            self.assertEqual(iteration["decision"], "kept")
            self.assertEqual(iteration["reason"], "")

            result = run(root, "status", "--skill", "demo", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), data)

            result = run(root, "status", "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Status:    in-progress", result.stdout)
            self.assertIn("Baseline:  3", result.stdout)
            self.assertIn("1 kept", result.stdout)

            # The ledger records the loop; it never edits the skill file.
            self.assertEqual(skill_file.read_text(encoding="utf-8"), "---\nname: demo\n---\n")

    def test_decision_defaults_from_score(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "2")
            kept = run(
                root, "record", "--skill", "demo", "--change", "lower",
                "--files", "SKILL.md", "--score-before", "2", "--score-after", "1",
            )
            self.assertEqual(kept.returncode, 0, kept.stderr)
            reverted = run(
                root, "record", "--skill", "demo", "--change", "higher",
                "--files", "SKILL.md", "--score-before", "1", "--score-after", "4",
            )
            self.assertEqual(reverted.returncode, 0, reverted.stderr)
            pending = run(
                root, "record", "--skill", "demo", "--change", "same",
                "--files", "SKILL.md", "--score-before", "4", "--score-after", "4",
            )
            self.assertEqual(pending.returncode, 0, pending.stderr)

            decisions = [item["decision"] for item in load(root, "demo")["iterations"]]
            self.assertEqual(decisions, ["kept", "reverted", "pending"])

    def test_higher_is_better_flips_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "2")
            run(
                root, "record", "--skill", "demo", "--change", "lower",
                "--files", "SKILL.md", "--score-before", "2", "--score-after", "1",
                "--higher-is-better",
            )
            run(
                root, "record", "--skill", "demo", "--change", "higher",
                "--files", "SKILL.md", "--score-before", "1", "--score-after", "4",
                "--higher-is-better",
            )
            decisions = [item["decision"] for item in load(root, "demo")["iterations"]]
            self.assertEqual(decisions, ["reverted", "kept"])

    def test_explicit_decision_and_reason_win(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "2")
            result = run(
                root, "record", "--skill", "demo", "--change", "manual call",
                "--files", "SKILL.md", "--score-before", "2", "--score-after", "1",
                "--decision", "pending", "--reason", "needs a second look",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            iteration = load(root, "demo")["iterations"][0]
            self.assertEqual(iteration["decision"], "pending")
            self.assertEqual(iteration["reason"], "needs a second look")

    def test_pending_on_equal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "2")
            run(
                root, "record", "--skill", "demo", "--change", "no movement",
                "--files", "SKILL.md", "--score-before", "2", "--score-after", "2",
            )
            data = load(root, "demo")
            self.assertEqual(data["iterations"][0]["decision"], "pending")
            self.assertEqual(data["status"], "in-progress")

    def test_diff(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "3")
            run(
                root, "record", "--skill", "demo", "--change", "first fix",
                "--files", "SKILL.md", "--score-before", "3", "--score-after", "2",
            )
            run(
                root, "record", "--skill", "demo", "--change", "second fix",
                "--files", "SKILL.md,references/a.md", "--score-before", "2", "--score-after", "1",
            )
            result = run(root, "diff", "--skill", "demo", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual((data["from"], data["to"]), (1, 2))
            self.assertEqual(data["changes"]["change"], {"before": "first fix", "after": "second fix"})
            self.assertEqual(
                data["changes"]["files"],
                {"before": ["SKILL.md"], "after": ["SKILL.md", "references/a.md"]},
            )
            self.assertEqual(data["changes"]["score_after"], {"before": 2, "after": 1})
            self.assertNotIn("decision", data["changes"])
            self.assertIsNone(data["score_gap"])

            result = run(root, "diff", "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("iteration 1 → 2", result.stdout)
            self.assertIn("second fix", result.stdout)

    def test_diff_needs_two_iterations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "3")
            result = run(root, "diff", "--skill", "demo")
            self.assertEqual(result.returncode, 1)
            self.assertIn("diff needs two", result.stderr)

    def test_resume(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "3")
            run(
                root, "record", "--skill", "demo", "--change", "Tweak wording",
                "--files", "SKILL.md,references/a.md", "--score-before", "3", "--score-after", "3",
                "--reason", "score unchanged",
            )
            result = run(root, "resume", "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("iteration 1 is pending", result.stdout)
            self.assertIn("Tweak wording", result.stdout)
            self.assertIn("SKILL.md, references/a.md", result.stdout)
            self.assertIn("3 → 3 (default decision: pending)", result.stdout)
            self.assertIn("score unchanged", result.stdout)
            self.assertIn("record --skill demo", result.stdout)

            run(
                root, "record", "--skill", "demo", "--change", "final call",
                "--files", "SKILL.md", "--score-before", "3", "--score-after", "3",
                "--decision", "reverted",
            )
            result = run(root, "resume", "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("no pending iteration", result.stdout)

    def test_resume_stops_on_done(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "2")
            path = ledger(root, "demo")
            data = json.loads(path.read_text(encoding="utf-8"))
            data["status"] = "done"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = run(root, "resume", "--skill", "demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ledger is done", result.stdout)

    def test_start_refuses_existing_ledger(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "static", "--score", "3")
            result = run(root, "start", "--skill", "demo", "--mode", "static", "--score", "1")
            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(load(root, "demo")["baseline"], 3)

    def test_record_without_start_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(
                root, "record", "--skill", "demo", "--change", "x",
                "--files", "SKILL.md", "--score-before", "3", "--score-after", "2",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("run start first", result.stderr)

    def test_skill_id_rejects_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for skill in ("../escape", "a/b", ".hidden"):
                result = run(root, "start", "--skill", skill, "--mode", "static", "--score", "1")
                self.assertEqual(result.returncode, 1, skill)
                self.assertIn("is not a skill id", result.stderr)
            self.assertFalse((root / "studio-tests").exists())

    def test_negative_score_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = run(root, "start", "--skill", "demo", "--mode", "static", "--score", "-1")
            self.assertEqual(result.returncode, 2)
            self.assertIn("cannot be negative", result.stderr)

    def test_ledger_is_json_with_expected_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run(root, "start", "--skill", "demo", "--mode", "category", "--score", "4")
            run(
                root, "record", "--skill", "demo", "--change", "fix",
                "--files", "SKILL.md", "--score-before", "4", "--score-after", "2",
            )
            data = load(root, "demo")
            self.assertEqual(
                set(data), {"skill", "mode", "baseline", "iterations", "status"}
            )
            self.assertEqual(
                set(data["iterations"][0]),
                {
                    "n", "date", "change", "files", "score_before",
                    "score_after", "decision", "reason",
                },
            )
            self.assertTrue(re.fullmatch(r"[a-z-]+", data["status"]))


if __name__ == "__main__":
    unittest.main()
