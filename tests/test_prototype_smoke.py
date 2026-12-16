"""Deterministic smoke pipeline for a built prototype.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_prototype_smoke.py -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".claude/scripts/prototype-smoke.py"
LEDGER = REPO / ".claude/scripts/prototype-ledger.py"
SLUG = "pixel-heist"
EVIDENCE = "production/qa/evidence/prototype-pixel-heist"

PAGE = """<!doctype html>
<html>
<head><link rel="stylesheet" href="style.css"></head>
<body>
  <canvas id="game"></canvas>
  <script src="game.js"></script>
  <script>window.game = {};</script>
</body>
</html>
"""

PAGE_SHOT_OK = """#!/usr/bin/env bash
if [ "${1:-}" = "--which" ]; then printf '/fixture/browser\\n'; exit 0; fi
mkdir -p "$(dirname "$2")"
printf 'PNG' > "$2"
printf 'browser\\t/fixture/browser\\n'
printf 'uncaught\\t0\\n'
printf 'shot\\t%s\\t3\\n' "$2"
exit 0
"""

PAGE_SHOT_BROKEN = """#!/usr/bin/env bash
if [ "${1:-}" = "--which" ]; then printf '/fixture/browser\\n'; exit 0; fi
printf 'console\\t12\\tUncaught TypeError: game is not a function\\n'
printf 'uncaught\\t1\\n'
printf 'shot\\t-\\t0\\n'
exit 4
"""

PAGE_SHOT_NO_BROWSER = """#!/usr/bin/env bash
if [ "${1:-}" = "--which" ]; then echo 'page-shot: no browser found' >&2; exit 3; fi
printf 'not_assessed\\tno browser found: fixture\\n'
exit 3
"""

RECEIPTS = """#!/usr/bin/env bash
[ "${1:-}" = "hash" ] || exit 2
shift
for f in "$@"; do printf 'Reviewed-Content-Hash: %s fixture-hash\\n' "$f"; done
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def stub(root: Path, name: str, text: str) -> Path:
    path = write(root, f".claude/scripts/{name}", text)
    path.chmod(0o755)
    return path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
    )


class PrototypeSmokeTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def valid_folder(self) -> None:
        write(self.root, f"prototypes/{SLUG}/index.html", PAGE)
        write(self.root, f"prototypes/{SLUG}/style.css", "body { margin: 0; }\n")
        write(self.root, f"prototypes/{SLUG}/game.js", "window.game = {};\n")
        stub(self.root, "review-receipts.sh", RECEIPTS)

    def evidence(self, name: str) -> Path:
        return self.root / EVIDENCE / name

    def test_valid_folder_boots_and_writes_stamp(self):
        self.valid_folder()
        stub(self.root, "page-shot.sh", PAGE_SHOT_OK)
        shutil.copy(LEDGER, self.root / ".claude/scripts/prototype-ledger.py")
        subprocess.run(
            [
                sys.executable, str(LEDGER), "record", "--slug", SLUG,
                "--idea", "a heist roguelike", "--root", str(self.root),
            ],
            check=True, capture_output=True, text=True, timeout=30,
        )

        result = run(self.root, "--slug", SLUG, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["evidence"], [f"{EVIDENCE}/boot.png"])
        self.assertTrue(self.evidence("boot.png").is_file())

        stamp = self.evidence("stamp.txt").read_text(encoding="utf-8")
        self.assertIn("Reviewed-Content-Hash:", stamp)
        self.assertIn(f"prototypes/{SLUG}/index.html", stamp)
        self.assertIn(f"prototypes/{SLUG}/game.js", stamp)

        ledger = json.loads(
            (self.root / "production/prototypes" / f"{SLUG}.json").read_text(encoding="utf-8")
        )
        self.assertIn(
            f"{EVIDENCE}/boot.png", [item["path"] for item in ledger["evidence"]]
        )

    def test_missing_referenced_asset_is_an_error(self):
        self.valid_folder()
        write(
            self.root, f"prototypes/{SLUG}/index.html", PAGE.replace("game.js", "ghost.js")
        )
        result = run(self.root, "--dir", f"prototypes/{SLUG}", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing asset: ghost.js", result.stdout)
        self.assertIn("SMOKE: FAIL", result.stdout)
        self.assertFalse(self.evidence("stamp.txt").exists())

    def test_no_browser_tool_is_not_assessed(self):
        self.valid_folder()
        stub(self.root, "page-shot.sh", PAGE_SHOT_NO_BROWSER)
        result = run(self.root, "--slug", SLUG, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "NOT ASSESSED")
        boot = next(check for check in data["checks"] if check["id"] == "boot")
        self.assertEqual(boot["status"], "not_assessed")
        self.assertIn("no browser tool", boot["message"])
        # The static checks still ran, so the stamp is there.
        self.assertTrue(self.evidence("stamp.txt").is_file())
        text = run(self.root, "--slug", SLUG)
        self.assertIn("NOT ASSESSED", text.stdout)
        self.assertNotIn("SMOKE: PASS", text.stdout)

    def test_failed_boot_is_an_error(self):
        self.valid_folder()
        stub(self.root, "page-shot.sh", PAGE_SHOT_BROKEN)
        result = run(self.root, "--slug", SLUG, "--json", "--strict")
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "FAIL")
        boot = next(check for check in data["checks"] if check["id"] == "boot")
        self.assertEqual(boot["status"], "error")
        self.assertIn("did not boot", boot["message"])
        text = run(self.root, "--slug", SLUG)
        boot_line = next(
            line for line in text.stdout.splitlines() if line.strip().startswith("boot")
        )
        self.assertIn("ERROR", boot_line)

    def test_empty_script_tag_is_an_error(self):
        self.valid_folder()
        write(
            self.root,
            f"prototypes/{SLUG}/index.html",
            PAGE.replace("<script>window.game = {};</script>", "<script>   </script>"),
        )
        result = run(self.root, "--dir", f"prototypes/{SLUG}", "--json", "--strict")
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        script = next(check for check in data["checks"] if check["id"] == "script")
        self.assertEqual(script["status"], "error")
        self.assertIn("empty script tag", script["message"])


if __name__ == "__main__":
    unittest.main()
