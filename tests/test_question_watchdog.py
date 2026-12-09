"""Guardrails for the question-watchdog OpenCode plugin.

Run: python3 -m unittest discover -s tests -p test_question_watchdog.py -v
"""
import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/question-watchdog/index.ts'
README = ROOT / 'plugins/question-watchdog/README.md'
RUNTIME_CONFIG = pathlib.Path(os.environ.get(
    'OPENCODE_RUNTIME_CONFIG',
    '/root/.oc-opencode2/config/opencode/opencode.jsonc',
))


def readable(path: pathlib.Path) -> bool:
    """True when the path is a readable file; False instead of raising on CI."""
    try:
        return path.is_file()
    except OSError:
        return False


class QuestionWatchdogTests(unittest.TestCase):
    def test_plugin_registers_delivery_hooks(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn("id: 'question-watchdog'", text)
        self.assertIn("ctx.session.hook('context'", text)
        self.assertIn("ctx.tool.hook('execute.before'", text)
        self.assertIn("ctx.tool.hook('execute.after'", text)
        self.assertIn('ctx.event.subscribe', text)
        self.assertIn('event?.data?.sessionID', text)
        self.assertIn("types: ['session.step.ended']", text)
        self.assertIn('ctx.session.synthetic', text)
        # The widget is the delivery channel now: never deny it.
        self.assertNotIn('ctx.agent.transform', text)
        self.assertNotIn("action: 'question', resource: '*', effect: 'deny'", text)

    def test_wait_time_is_generous_and_configurable(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn('waitMs', text)
        self.assertIn('ctx.options?.waitMs ?? 10_000', text)

    def test_fallback_only_follows_a_recorded_failure(self):
        text = PLUGIN.read_text(encoding='utf-8')
        # The grace timer verifies the transcript; it never publishes blindly.
        self.assertIn('setTimeout(() => void scanSession(sessionID), waitMs)', text)
        self.assertNotIn('setTimeout(() => void publish(key), waitMs)', text)

    def test_aborted_call_is_recovered_from_the_transcript(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn('const scanSession', text)
        self.assertIn('ctx.session.context({ sessionID })', text)
        self.assertIn("state.status !== 'error'", text)
        self.assertIn("error.type === 'aborted'", text)
        self.assertIn('seenErrors', text)
        self.assertIn('event?.properties?.sessionID', text)
        self.assertIn("part?.name !== 'question'", text)

    def test_leaked_tool_markup_text_is_reformatted(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn('export const extractQuestionsJson', text)
        self.assertIn("part?.type === 'text'", text)
        self.assertIn('formatQuestion({ questions: leaked }', text)
        self.assertIn('SQML is not supported by OpenCode', text)

    def test_fallback_is_visible_and_answerable(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn('Responda com o número da opção', text)
        self.assertIn('wait for the answer before writing or committing anything', text)
        self.assertIn("event?.tool !== 'question'", text)
        self.assertIn('Never print tool-call JSON', text)
        self.assertIn('lastPublished', text, 'duplicate fallbacks must be suppressed')
        self.assertIn('clearSession(sessionID)', text)
        # Cross-instance dedupe: shared transcript check + filesystem lock.
        self.assertIn("message?.type === 'synthetic'", text)
        self.assertIn('Math.random()', text)
        self.assertIn('export const shortHash', text)
        self.assertIn('const acquireLock', text)
        self.assertIn("import('node:fs')", text)
        self.assertIn("openSync(file, 'wx')", text)

    def test_fallback_follows_the_question_language(self):
        text = PLUGIN.read_text(encoding='utf-8')
        for token in (
            'export const detectLanguage',
            'const FALLBACK_TEXT',
            'Question (widget not shown)',
            'Pregunta (widget no visible)',
            'Question (widget non affiché)',
            'prefix ?? strings.prefix',
            'Language matching:',
        ):
            self.assertIn(token, text)

    def test_readme_documents_load_and_verification(self):
        text = README.read_text(encoding='utf-8')
        self.assertIn('opencode.jsonc', text)
        self.assertIn('waitMs', text)
        self.assertIn('verification', text.lower())
        self.assertIn('language-matching rule', text)

    @unittest.skipUnless(readable(RUNTIME_CONFIG), 'runtime config not present on this machine')
    def test_runtime_registers_the_plugin(self):
        text = RUNTIME_CONFIG.read_text(encoding='utf-8')
        self.assertIn('plugins/question-watchdog', text)


if __name__ == '__main__':
    unittest.main()
