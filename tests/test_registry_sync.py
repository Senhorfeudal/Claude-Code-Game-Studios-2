"""Registry drift checks for /design-system Phase 5.

Run from the repository root:
    python3 -m unittest discover -s tests -p test_registry_sync.py -v
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/scripts/registry-sync.py"

GDD = """# Combat

Goblin health is 40.

gold_carry_limit is 9999 in combat.
"""

REGISTRY = """# Entity registry
version: 1
last_updated: ""

entities:
  - name: goblin
    status: active
    source: design/gdd/combat.md
    referenced_by:
      - design/gdd/combat.md
    health: 40
    added: 2026-03-26
    revised: "2026-03-26"

constants:
  - name: gold_carry_limit
    status: active
    source: design/gdd/economy.md
    referenced_by:
      - design/gdd/combat.md
    value: 9999
    unit: gold
    added: 2026-03-26
    revised: ""
"""


class RegistrySyncTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        (self.root / "design/gdd").mkdir(parents=True)
        (self.root / "design/registry").mkdir(parents=True)
        self.gdd = self.root / "design/gdd/combat.md"
        self.write_gdd(GDD)
        self.write_registry(REGISTRY)

    def tearDown(self):
        self._temporary.cleanup()

    def write_gdd(self, text: str) -> None:
        self.gdd.write_text(text, encoding="utf-8")

    def write_registry(self, text: str) -> None:
        (self.root / "design/registry/entities.yaml").write_text(text, encoding="utf-8")

    def fake_git(self, commit: str) -> Path:
        directory = self.root / "bin"
        directory.mkdir(exist_ok=True)
        script = directory / "git"
        script.write_text(f"#!/bin/sh\necho {commit}\n", encoding="utf-8")
        script.chmod(0o755)
        return directory

    def run_sync(self, *args: str, path_prefix: Path | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        if path_prefix is not None:
            env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--gdd", str(self.gdd), "--root", str(self.root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )

    def test_in_sync_registry_has_no_findings(self):
        result = self.run_sync("--strict")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("registry in sync", result.stdout)

    def test_orphan_registry_entry(self):
        self.write_gdd("# Combat\n\nThe combat loop resolves hits.\n\ngold_carry_limit is 9999.\n")
        result = self.run_sync("--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("orphan-entry", result.stdout)
        self.assertIn("goblin", result.stdout)
        self.assertIn("entities.yaml:", result.stdout)

    def test_value_mismatch(self):
        self.write_gdd("# Combat\n\nGoblin health is 40.\n\ngold_carry_limit is 999 in combat.\n")
        result = self.run_sync("--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("value-mismatch", result.stdout)
        self.assertIn("gold_carry_limit", result.stdout)
        self.assertIn("9999", result.stdout)
        self.assertIn("999", result.stdout)

    def test_duplicate_entry_names(self):
        self.write_registry(
            REGISTRY
            + "\n  - name: goblin\n    status: active\n    source: design/gdd/economy.md\n"
            "    referenced_by: []\n"
        )
        result = self.run_sync("--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("duplicate-name", result.stdout)
        self.assertIn("registered more than once", result.stdout)

    def test_old_revised_date_warns(self):
        self.write_registry(REGISTRY.replace('revised: "2026-03-26"', "revised: 2020-01-01"))
        result = self.run_sync("--strict", path_prefix=self.fake_git("2026-01-01"))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("stale-revised", result.stdout)
        self.assertIn("may have changed without revised update", result.stdout)
        self.assertIn("2020-01-01", result.stdout)

    def test_empty_registry(self):
        self.write_registry("# Entity registry\nversion: 1\n\nentities: []\n")
        result = self.run_sync("--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("registry empty: nothing to sync", result.stdout)

    def test_repeated_identifier_is_an_info_candidate(self):
        self.write_gdd(GDD + "\n`combo_window` opens at 0.4 s and `combo_window` closes at 0.6 s.\n")
        result = self.run_sync("--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("INFO", result.stdout)
        self.assertIn("candidate", result.stdout)
        self.assertIn("combo_window", result.stdout)


if __name__ == "__main__":
    unittest.main()
