"""Numeric scaling model for /review-all-gdds economy and difficulty checks.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_review_curves.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/review-curves.py"


def run_model(model: dict, *args: str) -> tuple[subprocess.CompletedProcess, dict]:
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "model.json"
        path.write_text(json.dumps(model), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(path), "--json", *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return result, json.loads(result.stdout or "{}")


class ReviewCurvesTests(unittest.TestCase):
    def model(self) -> dict:
        return {
            "checkpoint": {"name": "level", "values": [1, 5, 10, 20]},
            "series": [
                {"name": "enemy_hp", "system": "combat.md",
                 "formula": "100 * 2^(level-1)", "citation": "combat.md · Formulas"},
                {"name": "player_damage", "system": "progression.md",
                 "formula": "10 * (1 + 0.1*(level-1))", "citation": "progression.md · Formulas"},
            ],
            "pairs": [{"left": "enemy_hp", "right": "player_damage", "max_ratio": 5}],
        }

    def test_diverging_pair_is_warned(self):
        _, data = run_model(self.model())
        messages = [item["message"] for item in data["findings"]]
        self.assertTrue(any("enemy_hp/player_damage" in message for message in messages))
        hp = next(item for item in data["series"] if item["name"] == "enemy_hp")
        damage = next(item for item in data["series"] if item["name"] == "player_damage")
        self.assertIn("geometric", hp["growth"])
        self.assertIn("linear", damage["growth"])

    def test_formula_cannot_execute_code(self):
        marker = Path(tempfile.gettempdir()) / "review-curves-marker"
        marker.unlink(missing_ok=True)
        model = {
            "checkpoint": {"name": "level", "values": [1]},
            "series": [
                {"name": "x", "formula": f"__import__('pathlib').Path('{marker}').touch()"}
            ],
        }
        _, data = run_model(model)
        self.assertFalse(marker.exists(), "the formula executed code")
        self.assertTrue(data["errors"])
        self.assertIn("not allowed", data["errors"][0])

    def test_fail_on_warning_sets_exit_code(self):
        result, _ = run_model(self.model(), "--fail-on", "warning")
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
