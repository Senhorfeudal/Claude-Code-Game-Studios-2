"""Intake record for /start: merge, provenance, show and diff.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_start_intake.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/start-intake.py"
RECORD = "production/session-state/intake.json"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def record(root: Path, payload: dict, name: str = "run.json") -> subprocess.CompletedProcess:
    path = root / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return run(root, "record", "--json-file", str(path))


def written(root: Path) -> dict:
    return json.loads((root / RECORD).read_text(encoding="utf-8"))


class StartIntakeTests(unittest.TestCase):
    def test_merge_keeps_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = record(
                root,
                {
                    "stage": "Concept",
                    "answers": [
                        {
                            "key": "rigor",
                            "value": "minimal",
                            "provenance": "user",
                            "question": "How much process do you want?",
                        },
                        {"key": "goal", "value": "hobby", "provenance": "default"},
                    ],
                },
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            second = record(
                root,
                {
                    "stage": "Systems Design",
                    "answers": [
                        {"key": "rigor", "value": "standard", "provenance": "inferred"},
                        {"key": "goal", "value": "sell", "provenance": "inferred"},
                    ],
                },
                name="run2.json",
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            answers = {answer["key"]: answer for answer in written(root)["answers"]}
            self.assertEqual(answers["rigor"]["value"], "minimal")
            self.assertEqual(answers["rigor"]["provenance"], "user")
            self.assertEqual(answers["goal"]["value"], "sell")
            self.assertEqual(answers["goal"]["provenance"], "inferred")
            self.assertEqual(written(root)["stage"], "Systems Design")

            third = record(
                root,
                {"answers": [{"key": "rigor", "value": "full", "provenance": "user"}]},
                name="run3.json",
            )
            self.assertEqual(third.returncode, 0, third.stderr)
            answers = {answer["key"]: answer for answer in written(root)["answers"]}
            self.assertEqual(answers["rigor"]["value"], "full")
            self.assertEqual(answers["rigor"]["provenance"], "user")

    def test_show_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = record(
                root,
                {
                    "project_kind": "game",
                    "engine": "web",
                    "stage": "Concept",
                    "path": "minimal",
                    "answers": [
                        {
                            "key": "stage",
                            "value": "Concept",
                            "provenance": "inferred",
                            "question": "Where are you starting from?",
                        },
                        {"key": "goal", "value": "hobby", "provenance": "default"},
                    ],
                },
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            shown = run(root, "show")
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn("Project kind: game", shown.stdout)
            self.assertIn("[inferred]", shown.stdout)
            self.assertIn("[default ]", shown.stdout)
            self.assertIn("stage = Concept", shown.stdout)
            self.assertIn("asked: Where are you starting from?", shown.stdout)
            data = json.loads(run(root, "show", "--json").stdout)
            self.assertEqual(data["engine"], "web")
            self.assertNotIn("history", data)
            self.assertEqual(len(data["answers"]), 2)

    def test_diff_after_a_second_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            record(
                root,
                {
                    "stage": "Concept",
                    "answers": [
                        {"key": "rigor", "value": "minimal", "provenance": "inferred"}
                    ],
                },
            )
            record(
                root,
                {
                    "stage": "Systems Design",
                    "answers": [
                        {"key": "rigor", "value": "standard", "provenance": "user"}
                    ],
                    "files_written": ["project.yaml", "production/stage.txt"],
                },
                name="run2.json",
            )
            result = run(root, "diff")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("stage: Concept → Systems Design", result.stdout)
            self.assertIn("answer rigor: minimal → standard", result.stdout)
            self.assertIn("answer rigor provenance: inferred → user", result.stdout)
            self.assertIn("files_written: + project.yaml", result.stdout)
            data = json.loads(run(root, "diff", "--json").stdout)
            self.assertTrue(any("rigor" in change for change in data["changes"]))
            self.assertEqual(len(written(root)["history"]), 1)

    def test_diff_without_a_previous_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            record(root, {"stage": "Concept"})
            result = run(root, "diff")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("no previous record", result.stdout)

    def test_show_without_a_record_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = run(Path(temporary), "show")
            self.assertEqual(result.returncode, 1)
            self.assertIn("no record", result.stderr)

    def test_record_never_touches_project_yaml(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project.yaml"
            project.write_text("framework:\n  version: 1.8.2\n", encoding="utf-8")
            result = record(root, {"stage": "Concept"})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                project.read_text(encoding="utf-8"), "framework:\n  version: 1.8.2\n"
            )


if __name__ == "__main__":
    unittest.main()
