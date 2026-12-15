"""Consolidated result digest for the AI TEAM runner.

Run from the repository root:
    python3 -m unittest tests.test_ai_team_digest -v
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".opencode/scripts/ai-team.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class AiTeamDigestTests(unittest.TestCase):
    def fixture(self, root: Path) -> None:
        write(
            root,
            "production/ai-team/profile.json",
            json.dumps({"kind": "game", "idea": "a calm fishing game", "engine": "Godot 4"}),
        )
        write(root, "production/ai-team/plan.json", json.dumps({"runID": "ai-team-test"}))
        write(
            root,
            "production/ai-team/results/combat.md",
            "# Combat result\n\n"
            "Summary: hitboxes are solid but the combo timing needs a pass.\n\n"
            "Verdict: PASS\n\n"
            "## Open Questions\n"
            "- Which weapon should define the combo window?\n\n"
            "## Next Steps\n"
            "- Tune the hitbox for the spear\n",
        )
        write(
            root,
            "production/ai-team/results/ui.md",
            "# UI result\n\n"
            "**Verdict:** CONCERNS\n\n"
            "The HUD overlaps on small screens, does it not?\n\n"
            "Next action: simplify the HUD\n",
        )
        write(
            root,
            "production/ai-team/results/audio.md",
            "# Audio result\n\nSummary: ambient loop is in place.\n\nNext Steps:\n- Add a mute toggle\n",
        )
        write(
            root,
            "production/ai-team/results/combat-report.md",
            "# Combat report\n\nVerdict: FAIL\n\n## Next Steps\n- Fix the hitbox regression\n",
        )
        write(root, "production/ai-team/results/qa.md", "# QA result\n\nTBD\n")

    def test_table_reports_verdicts_and_flags(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-digest-") as tmp:
            root = Path(tmp)
            self.fixture(root)
            result = run(root, "digest")
            self.assertEqual(result.returncode, 0, result.stderr)
            out = result.stdout
            for header in ("Sector", "Verdict", "Open questions", "Next action"):
                self.assertIn(header, out)
            self.assertIn("DIGEST 5 result(s) — 4 sector(s)", out)
            self.assertIn("PROFILE game: a calm fishing game", out)
            self.assertIn("PASS", out)
            self.assertIn("CONCERNS", out)
            self.assertIn("FAIL", out)
            self.assertIn("NOT ASSESSED: audio, qa", out)
            self.assertIn("no verdict line", out)
            self.assertIn("empty or placeholder-only result", out)
            self.assertIn("duplicate sector", out)
            self.assertIn("OPEN QUESTIONS", out)
            self.assertIn("combat: Which weapon should define the combo window?", out)
            self.assertFalse((root / "production/ai-team/digest.md").exists())

    def test_stale_result_is_flagged(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-digest-") as tmp:
            root = Path(tmp)
            self.fixture(root)
            old = time.time() - 3600
            os.utime(root / "production/ai-team/results/ui.md", (old, old))
            result = run(root, "digest")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("older than", result.stdout)

    def test_json_carries_questions_actions_and_summary(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-digest-") as tmp:
            root = Path(tmp)
            self.fixture(root)
            result = run(root, "digest", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            by_file = {Path(entry["file"]).name: entry for entry in data["results"]}

            combat = by_file["combat.md"]
            self.assertEqual(combat["sector"], "combat")
            self.assertEqual(combat["verdict"], "PASS")
            self.assertTrue(combat["verdictFound"])
            self.assertIn("Which weapon should define the combo window?", combat["openQuestions"])
            self.assertIn("Tune the hitbox for the spear", combat["nextActions"])
            self.assertIn("hitboxes are solid", combat["summary"])

            ui = by_file["ui.md"]
            self.assertEqual(ui["verdict"], "CONCERNS")
            self.assertIn("The HUD overlaps on small screens, does it not?", ui["openQuestions"])
            self.assertIn("simplify the HUD", ui["nextActions"])

            audio = by_file["audio.md"]
            self.assertEqual(audio["verdict"], "NOT ASSESSED")
            self.assertFalse(audio["verdictFound"])
            self.assertIn("no verdict line", audio["flags"])
            self.assertIn("audio", data["notAssessed"])
            self.assertEqual(data["profile"]["idea"], "a calm fishing game")
            self.assertEqual(data["summary"]["results"], 5)

    def test_bare_verdict_line_is_tolerated(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-digest-") as tmp:
            root = Path(tmp)
            write(root, "production/ai-team/results/perf.md", "# Perf\n\n## Verdict\n\nBLOCKED\n")
            data = json.loads(run(root, "digest", "--json").stdout)
            self.assertEqual(data["results"][0]["verdict"], "BLOCKED")

    def test_write_saves_the_digest_file(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-digest-") as tmp:
            root = Path(tmp)
            self.fixture(root)
            result = run(root, "digest", "--write")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("DIGEST_WRITTEN production/ai-team/digest.md", result.stdout)
            digest = (root / "production/ai-team/digest.md").read_text(encoding="utf-8")
            self.assertIn("# AI TEAM digest", digest)
            self.assertIn("| Sector | Verdict | Open questions | Next action |", digest)
            self.assertIn("## NOT ASSESSED", digest)
            self.assertIn("## Flags", digest)
            self.assertIn("## Open questions", digest)

    def test_empty_results_directory(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-digest-") as tmp:
            root = Path(tmp)
            result = run(root, "digest")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("NO_RESULTS", result.stdout)
            data = json.loads(run(root, "digest", "--json").stdout)
            self.assertEqual(data["results"], [])


if __name__ == "__main__":
    unittest.main()
