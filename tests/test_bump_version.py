"""Guardrails for the release version bump.

The script updates every file that carries the framework version in one pass;
these tests run it against a sandbox tree, never the real repository. Run:
python3 -m unittest discover -s tests -p test_bump_version.py -v
"""

import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / '.opencode/scripts/bump-version.py'


def run(root: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['python3', str(SCRIPT), *args, '--root', str(root)],
        capture_output=True, text=True, check=False,
    )


class BumpVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bump-version-test-')
        self.root = pathlib.Path(self.tmp.name)
        (self.root / '.claude/hooks').mkdir(parents=True)
        (self.root / 'project.yaml').write_text(
            'schema_version: 1\n\nframework:\n  version: 1.2.3\n'
            '  last_upgraded: 2026-01-01\n', encoding='utf-8')
        (self.root / 'README.md').write_text(
            'Some text.\n> browser is installed. Current release: **v1.2.3** (2026-01-01).\n',
            encoding='utf-8')
        (self.root / '.claude/hooks/update-check.sh').write_text(
            '#!/bin/bash\nUPDATE_CHECK_VERSION="1.2.3"\n', encoding='utf-8')
        (self.root / 'CHANGELOG.md').write_text(
            '# Changelog\n\n## [Unreleased]\n\n## [1.2.3] \u2014 2026-01-01\n\nOld notes.\n',
            encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_updates_every_file_that_carries_the_version(self):
        result = run(self.root, '1.3.0', '--date', '2026-02-03')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('version: 1.3.0', (self.root / 'project.yaml').read_text())
        self.assertIn('last_upgraded: 2026-02-03', (self.root / 'project.yaml').read_text())
        self.assertIn('**v1.3.0** (2026-02-03)', (self.root / 'README.md').read_text())
        self.assertIn('UPDATE_CHECK_VERSION="1.3.0"',
                      (self.root / '.claude/hooks/update-check.sh').read_text())
        changelog = (self.root / 'CHANGELOG.md').read_text()
        self.assertIn('## [Unreleased]\n\n## [1.3.0] \u2014 2026-02-03', changelog)
        self.assertIn('## [1.2.3]', changelog)

    def test_refuses_a_version_that_is_not_newer(self):
        for version in ('1.2.3', '1.2.2'):
            result = run(self.root, version)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('not newer', result.stderr)
        self.assertIn('version: 1.2.3', (self.root / 'project.yaml').read_text())

    def test_refuses_a_malformed_version(self):
        result = run(self.root, '1.3')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('not an x.y.z version', result.stderr)

    def test_dry_run_writes_nothing(self):
        result = run(self.root, '1.3.0', '--date', '2026-02-03', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('would update', result.stdout)
        self.assertIn('version: 1.2.3', (self.root / 'project.yaml').read_text())
        self.assertIn('UPDATE_CHECK_VERSION="1.2.3"',
                      (self.root / '.claude/hooks/update-check.sh').read_text())

    def test_existing_changelog_section_is_not_duplicated(self):
        (self.root / 'CHANGELOG.md').write_text(
            '# Changelog\n\n## [Unreleased]\n\n## [1.3.0] \u2014 2026-01-05\n',
            encoding='utf-8')
        result = run(self.root, '1.3.0', '--date', '2026-02-03')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('already present', result.stdout)
        changelog = (self.root / 'CHANGELOG.md').read_text()
        self.assertEqual(changelog.count('## [1.3.0]'), 1)

    def test_a_missing_pattern_fails_loudly(self):
        (self.root / 'README.md').write_text('No release line here.\n', encoding='utf-8')
        result = run(self.root, '1.3.0')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('current release line in README.md', result.stderr)
        # Nothing is written when any file fails.
        self.assertIn('version: 1.2.3', (self.root / 'project.yaml').read_text())


if __name__ == '__main__':
    unittest.main()
