"""Guardrails for the /cleartmp skill and its scoped deletion helper.

The real helper only ever targets /tmp/opencode (or /tmp/OpenCode). Tests run a
patched copy whose allowed root is a temporary sandbox, never the real scratch
directory. Run: python3 -m unittest discover -s tests -p test_cleartmp.py -v
"""

import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELPER = ROOT / '.claude/scripts/cleartmp.sh'
SKILL = ROOT / '.claude/skills/cleartmp/SKILL.md'
SPEC = ROOT / 'studio-tests/skills/utility/cleartmp.md'


def patched_helper(destination: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    text = HELPER.read_text(encoding='utf-8')
    text = text.replace('/tmp/opencode', str(root)).replace('/tmp/OpenCode', str(root))
    text = text.replace('  opencode) ;;', f'  {root.name}) ;;')
    target = destination / 'cleartmp-patched.sh'
    target.write_text(text, encoding='utf-8')
    return target


def run_helper(script: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['bash', str(script), *args], capture_output=True, text=True, check=False
    )


class HelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cleartmp-test-')
        self.base = pathlib.Path(self.tmp.name)
        self.root = self.base / 'scratch-root'
        (self.root / 'cache').mkdir(parents=True)
        (self.root / 'cache' / 'big.bin').write_text('x' * 8192, encoding='utf-8')
        (self.root / 'draft.html').write_text('<h1>draft</h1>', encoding='utf-8')
        (self.root / '.hidden').write_text('hidden', encoding='utf-8')
        self.script = patched_helper(self.base, self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_real_helper_only_accepts_the_opencode_scratch_root(self):
        text = HELPER.read_text(encoding='utf-8')
        self.assertIn('/tmp/opencode', text)
        self.assertIn('/tmp/OpenCode', text)
        self.assertNotIn('CLEARTMP_ROOT', text)
        self.assertNotIn('--root', text)

    def test_list_reports_root_total_and_hidden_items(self):
        result = run_helper(self.script, 'list')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'TMP_ROOT {self.root}', result.stdout)
        self.assertIn('TMP_TOTAL', result.stdout)
        self.assertIn('TMP_ITEMS 3', result.stdout)
        names = {line.split('\t')[2] for line in result.stdout.splitlines() if '\t' in line}
        self.assertEqual(names, {'cache', 'draft.html', '.hidden'})

    def test_delete_requires_the_exact_word_clear(self):
        for wrong in ('', 'clear', 'CLEAR ALL', 'DELETE'):
            with self.subTest(confirm=wrong):
                result = run_helper(self.script, 'delete', '--confirm', wrong)
                self.assertEqual(result.returncode, 3)
                self.assertIn('REFUSED CONFIRMATION_MISMATCH', result.stderr)
        self.assertTrue((self.root / 'draft.html').exists())
        self.assertTrue((self.root / '.hidden').exists())

    def test_delete_removes_every_item_and_keeps_the_directory(self):
        result = run_helper(self.script, 'delete', '--confirm', 'CLEAR')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'DELETED 3 items')
        self.assertTrue(self.root.is_dir())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_empty_root_is_complete_not_refused(self):
        run_helper(self.script, 'delete', '--confirm', 'CLEAR')
        result = run_helper(self.script, 'delete', '--confirm', 'CLEAR')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('COMPLETE nothing to delete', result.stdout)

    def test_symlink_root_is_refused(self):
        real = self.base / 'real-root'
        real.mkdir()
        (real / 'keep.txt').write_text('keep', encoding='utf-8')
        link = self.base / 'link-root'
        link.symlink_to(real, target_is_directory=True)
        script = patched_helper(self.base, link)
        result = run_helper(script, 'list')
        self.assertEqual(result.returncode, 3)
        self.assertIn('REFUSED SYMLINK_ROOT', result.stderr)
        self.assertTrue((real / 'keep.txt').exists())


class SkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SKILL.read_text(encoding='utf-8')
        cls.flat = re.sub(r'\s+', ' ', cls.text)
        cls.frontmatter = cls.text.split('---', 2)[1]

    def test_skill_is_interactive_and_cannot_write(self):
        tools = self.frontmatter.split('allowed-tools:', 1)[1].split('\n', 1)[0]
        self.assertIn('AskUserQuestion', tools)
        self.assertNotIn('Write', tools)
        self.assertNotIn('Edit', tools)

    def test_skill_uses_only_the_scoped_helper(self):
        self.assertIn('bash .claude/scripts/cleartmp.sh list', self.text)
        self.assertIn('bash .claude/scripts/cleartmp.sh delete --confirm CLEAR', self.text)
        self.assertNotIn('rm -rf', self.text)
        self.assertIn('Never issue `rm`, `find -delete`', self.text)

    def test_confirmations_and_scope_rules_are_documented(self):
        for phrase in (
            '### Language Matching (non-negotiable)',
            'mandatory in every `modes.automation` mode',
            'The typed free-text answer must equal `CLEAR` exactly',
            'It accepts **no path, no glob and no target**',
            'DELETED — N items removed permanently',
            'COMPLETE — nothing deleted',
            'REFUSED — <reason>',
            'NOT ASSESSED',
            '`/next-step`',
        ):
            self.assertIn(phrase, self.flat, f'missing rule: {phrase}')

    def test_spec_is_registered(self):
        catalog = (ROOT / 'studio-tests/catalog.yaml').read_text(encoding='utf-8')
        self.assertIn('name: cleartmp', catalog)
        self.assertIn('spec: studio-tests/skills/utility/cleartmp.md', catalog)
        self.assertTrue(SPEC.is_file())


if __name__ == '__main__':
    unittest.main()
