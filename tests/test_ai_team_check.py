"""Checker for a real AI TEAM run: profile, prototype gate, sectors, results, decisions.

Run from the repository root:
    python3 -m unittest tests.test_ai_team_check -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECKER = Path(__file__).resolve().parents[1] / ".claude/scripts/ai-team-check.py"
SECTORS = (
    ("combat", "team-combat", "game-designer"),
    ("narrative", "team-narrative", "narrative-director"),
)


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def profile(root: Path, fields: dict[str, str | None] | None = None) -> None:
    values: dict[str, str | None] = {
        "Orientation": "vertical",
        "Game type": "Small / jam game",
        "Genre": "Puzzle / strategy",
        "Style": "Pixel / retro",
        "Platform": "Browser",
        "Engine": "Godot 4",
    }
    values.update(fields or {})
    lines = ["# AI TEAM profile — game", "", "Description: a calm fishing game", ""]
    lines.extend(f"{label}: {value}" for label, value in values.items() if value is not None)
    write(root, "production/ai-team/profile.md", "\n".join(lines) + "\n")


def prototype(root: Path, verdict: str | None, verdict_at: str = "2026-12-15T10:00:00+00:00") -> None:
    data = {
        "version": 1,
        "kind": "game",
        "idea": "a calm fishing game",
        "verdict": verdict,
        "verdictAt": verdict_at if verdict else None,
        "dir": "production/ai-team/prototypes/v1",
        "createdAt": "2026-12-15T09:00:00+00:00",
    }
    write(root, "production/ai-team/prototype-state.json", json.dumps(data))


def run_state(
    root: Path,
    sectors=SECTORS,
    batch_status: str = "PENDING",
    sector_status: str = "PENDING",
    results: tuple[str, ...] = (),
) -> None:
    ids = [sid for sid, _, _ in sectors]
    write(
        root,
        "production/ai-team/plan.json",
        json.dumps({
            "runID": "ai-team-test",
            "createdAt": "2026-12-15T11:00:00+00:00",
            "sectors": [
                {"id": sid, "team_skill": skill, "lead_agent": agent, "focus": "x"}
                for sid, skill, agent in sectors
            ],
            "batches": [{"index": 1, "sectors": ids, "status": batch_status}],
        }),
    )
    write(
        root,
        "production/ai-team/state.json",
        json.dumps({
            "runID": "ai-team-test",
            "batches": [{"index": 1, "sectors": ids, "status": batch_status}],
            "sectors": {sid: {"status": sector_status, "result": None} for sid in ids},
        }),
    )
    for _, skill, agent in sectors:
        write(root, f".claude/skills/{skill}/SKILL.md", f"# {skill}\n")
        write(root, f".claude/agents/{agent}.md", f"# {agent}\n")
    for sid in results:
        write(root, f"production/ai-team/results/{sid}.md", f"# {sid}\n\nVerdict: PASS\n")


def complete_run(root: Path) -> None:
    profile(root)
    prototype(root, "PROCEED")
    run_state(root, batch_status="COMPLETE", sector_status="COMPLETE", results=("combat", "narrative"))


class AiTeamCheckTests(unittest.TestCase):
    def test_complete_profile_and_proceed_with_results_passes(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            complete_run(root)
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("0 error", result.stdout)

    def test_incomplete_profile_is_an_error(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root, {"Game type": "TBD", "Platform": None, "Engine": "n/a"})
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("missing required field: platform", result.stdout)
            self.assertIn("type is empty or a placeholder: TBD", result.stdout)
            self.assertIn("engine/stack is empty or a placeholder: n/a", result.stdout)

    def test_kill_verdict_with_pending_batch_is_an_error(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root)
            prototype(root, "KILL")
            run_state(root, batch_status="PENDING")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("prototype verdict is KILL", result.stdout)
            self.assertIn("batch 1 pending", result.stdout)

    def test_complete_sector_without_result_is_an_error(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root)
            prototype(root, "PROCEED")
            run_state(root, batch_status="IN_PROGRESS", sector_status="COMPLETE")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("missing-result", result.stdout)
            self.assertIn("sector combat is marked COMPLETE but no result file exists", result.stdout)

    def test_complete_batch_with_pending_sector_is_an_error(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root)
            prototype(root, "PROCEED")
            run_state(root, batch_status="COMPLETE", sector_status="PENDING")
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("batch-incomplete", result.stdout)
            self.assertIn("batch 1 is COMPLETE but sector combat is PENDING", result.stdout)

    def test_contradicting_open_decisions_is_an_error(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root)
            write(
                root,
                "production/ai-team/decisions.json",
                json.dumps({"decisions": [
                    {"id": "D-001", "question": "Which engine?", "choice": "Godot 4", "status": "open"},
                    {"id": "D-002", "question": "Which engine?", "choice": "Unity", "status": "open"},
                    {"id": "D-003", "question": "Which platform?", "choice": "Browser", "status": "open"},
                ]}),
            )
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("contradiction", result.stdout)
            self.assertIn("D-001, D-002", result.stdout)
            self.assertNotIn("D-003", result.stdout)

    def test_json_rows_carry_counts_and_locations(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root)
            write(
                root,
                "production/ai-team/decisions.json",
                json.dumps({"decisions": [
                    {"id": "D-001", "question": "Which engine?", "choice": "Godot 4", "status": "open"},
                    {"id": "D-002", "question": "Which engine?", "choice": "Unity", "status": "open"},
                ]}),
            )
            result = run(root, "--json")
            self.assertEqual(result.returncode, 0)
            data = json.loads(result.stdout)
            self.assertGreaterEqual(data["counts"]["error"], 1)
            row = next(item for item in data["issues"] if item["check"] == "contradiction")
            self.assertEqual(row["file"], "production/ai-team/decisions.json")
            self.assertGreater(row["line"], 0)

    def test_placeholder_engine_is_not_an_engine_row(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            root = Path(tmp)
            profile(root, {"Engine": "Banana"})
            result = run(root, "--strict")
            self.assertEqual(result.returncode, 1)
            self.assertIn("engine is not an engine row", result.stdout)

    def test_empty_workspace_is_info_not_an_error(self):
        with tempfile.TemporaryDirectory(prefix="ccgs-ai-team-check-") as tmp:
            result = run(Path(tmp), "--strict")
            self.assertEqual(result.returncode, 0)
            self.assertIn("no AI TEAM run state found", result.stdout)


if __name__ == "__main__":
    unittest.main()
