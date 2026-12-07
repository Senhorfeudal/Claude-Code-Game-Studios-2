"""Guardrails for the question-widget OpenCode plugin.

Run: python3 -m unittest discover -s tests -p test_question_widget.py -v
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/question-widget/index.ts'
README = ROOT / 'plugins/question-widget/README.md'
PROJECT_CONFIG = ROOT / '.opencode/opencode.jsonc'


class QuestionWidgetTests(unittest.TestCase):
    def test_plugin_registers_a_tool_backed_by_native_forms(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn("id: 'question-widget'", text)
        self.assertIn('ctx.tool.transform', text)
        self.assertIn('editor.add({', text)
        self.assertIn("name: 'ask'", text)
        self.assertIn('/api/session/', text)
        self.assertIn('/form', text)
        self.assertIn('fetch(baseUrl + path', text)
        self.assertIn('Authorization: auth', text)
        self.assertIn('OPENCODE_SERVER_PASSWORD', text)
        self.assertIn("api('DELETE'", text)
        self.assertIn('registration.dispose()', text)

    def test_tool_waits_and_returns_the_answer(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn("state.status === 'answered'", text)
        self.assertIn('formatAnswers(questions, fields, state.answer', text)
        self.assertIn("state.status === 'cancelled'", text)
        self.assertIn('context?.signal?.aborted', text)
        self.assertIn('timeoutMs', text)
        self.assertIn('POLL_MS', text)
        self.assertIn('DEFAULT_BASE_URL', text)

    def test_payload_builders_are_pure_and_exported(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn('export const formFields', text)
        self.assertIn('export const formatAnswers', text)
        self.assertIn("type: 'multiselect'", text)
        self.assertIn('custom: true', text)
        self.assertIn('export const formTitle', text)
        self.assertIn("metadata: { source: 'question-widget', accent: 'purple' }", text)

    def test_widget_rule_is_injected(self):
        text = PLUGIN.read_text(encoding='utf-8')
        self.assertIn("ctx.session.hook('context'", text)
        self.assertIn('use the `ask` tool', text)
        self.assertIn('Never print tool-call JSON', text)

    def test_readme_and_project_registration(self):
        text = README.read_text(encoding='utf-8')
        self.assertIn('form', text.lower())
        config = PROJECT_CONFIG.read_text(encoding='utf-8')
        self.assertIn('../plugins/question-widget', config)

    def test_not_installed_globally(self):
        # The user asked for a repo-local experiment: no global plugin entry.
        global_config = pathlib.Path(
            '/root/.oc-opencode2/config/opencode/opencode.json'
        )
        if not global_config.is_file():
            self.skipTest('runtime config not present on this machine')
        self.assertNotIn('question-widget', global_config.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
