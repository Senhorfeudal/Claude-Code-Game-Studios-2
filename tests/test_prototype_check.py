"""Prototype closing report checks for /prototype.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_prototype_check.py -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/prototype-check.py"
SLUG = "pixel-heist"


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def report(
    verdict: str = "PROCEED",
    reason: str = "the loop is fun after one minute",
    extra: str = "",
    question: str = "What is the loop?",
    answer: str = "steal, escape, upgrade",
) -> str:
    tail = f" - {reason}" if reason else ""
    return f"""# Prototype closing: pixel-heist

**Pitch:** a heist roguelike where the alarm is the boss.

## Goal & fail state
Steal the loot; fail when the alarm fills.

## Features
- [x] one floor

## Build order
1. the heist loop

Q: {question}
A: {answer}

Verdict: {verdict}{tail}

Open: `prototypes/pixel-heist/index.html`
{extra}
"""


class PrototypeCheckTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        write(self.root, f"prototypes/{SLUG}/index.html", "<canvas></canvas>\n")

    def tearDown(self):
        self._temporary.cleanup()

    def check(self, text: str, *args: str) -> subprocess.CompletedProcess:
        path = write(self.root, "report.md", text)
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--report", str(path), "--root", str(self.root), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )

    def evidence(self, screenshot: bool = True, stamp: bool = True) -> None:
        if screenshot:
            write(self.root, f"production/qa/evidence/prototype-{SLUG}/boot.png", "PNG")
        if stamp:
            write(
                self.root,
                f"production/qa/evidence/prototype-{SLUG}/stamp.txt",
                "Reviewed-Content-Hash: prototypes/pixel-heist/index.html fixture\n",
            )

    def ledger(self, verdict: str = "PROCEED", answer: str = "steal") -> None:
        write(
            self.root,
            f"production/prototypes/{SLUG}.json",
            json.dumps(
                {
                    "slug": SLUG,
                    "idea": "a heist roguelike",
                    "date": "2026-12-16",
                    "kind": "game",
                    "questions": [{"question": "What is the loop?", "answer": answer}],
                    "files": [f"prototypes/{SLUG}/index.html"],
                    "evidence": [],
                    "verdict": verdict,
                    "verdict_reason": "fixture",
                    "iterations": [],
                }
            ),
        )

    def test_clean_proceed_with_screenshot_stamp_and_ledger(self):
        self.evidence()
        self.ledger()
        result = self.check(report(), "--slug", SLUG, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("ERROR", result.stdout)
        self.assertIn("0 error(s)", result.stdout)

        data = json.loads(self.check(report(), "--slug", SLUG, "--json").stdout)
        self.assertEqual(data["verdict"], "PROCEED")
        self.assertEqual(data["counts"]["error"], 0)
        self.assertEqual(data["findings"], [])

    def test_proceed_without_screenshot_is_an_error(self):
        self.evidence(screenshot=False)
        self.ledger()
        result = self.check(report(), "--slug", SLUG, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unverified claim", result.stdout)
        self.assertIn("no screenshot", result.stdout)

    def test_kill_without_reason_is_an_error(self):
        result = self.check(report(verdict="KILL", reason=""), "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("KILL has no reason", result.stdout)

    def test_unanswered_question_is_an_error(self):
        result = self.check(
            report(verdict="KILL", reason="the loop never gets interesting", answer=""),
            "--strict",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("unanswered question", result.stdout)

    def test_named_file_must_exist(self):
        result = self.check(
            report(
                verdict="KILL",
                reason="the loop never gets interesting",
                extra="See `prototypes/pixel-heist/ghost.js`.",
            ),
            "--strict",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("named file does not exist: prototypes/pixel-heist/ghost.js", result.stdout)

    def test_ledger_verdict_must_match_the_report(self):
        self.evidence()
        self.ledger(verdict="PIVOT")
        result = self.check(report(), "--slug", SLUG, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not match the report's PROCEED", result.stdout)


if __name__ == "__main__":
    unittest.main()
