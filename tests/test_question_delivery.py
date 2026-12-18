"""Guardrails for the question-delivery protocol (native `question` widget first, no raw reasoning).

Run: python3 -m unittest discover -s tests -p test_question_delivery.py -v
"""
import json
import os
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _readable(path: pathlib.Path) -> bool:
    """True when the path is a readable file; False instead of raising on CI."""
    try:
        return path.is_file()
    except OSError:
        return False

# Instructions that made an agent print a question as raw text next to, or
# instead of, the rendered `question` widget.
LEAK_PHRASES = (
    'plain text, not a card',
    'plain text, never with',
    'ask in plain text:',
    'ask (plain text)',
    'In plain text: "',
    'Then, in plain text:',
)


class QuestionDeliveryTests(unittest.TestCase):
    def test_central_rule_is_present(self):
        claude = (ROOT / 'CLAUDE.md').read_text(encoding='utf-8')
        modes = (ROOT / '.claude/docs/automation-modes.md').read_text(encoding='utf-8')
        self.assertIn('`question` widget', claude)
        self.assertIn('Question delivery', modes)
        self.assertIn('Do not emit reasoning, a draft', modes)
        # The shared "ask again in plain text" fallback line stays covered.
        self.assertIn('"ask again in plain text"', modes)
        # The root protocol must not contradict the card-first rule.
        self.assertNotIn('re-ask in\n  plain text and wait', claude)

    def test_no_skill_instructs_a_raw_text_question(self):
        offenders = []
        for path in sorted((ROOT / '.claude/skills').rglob('*.md')):
            text = path.read_text(encoding='utf-8')
            for phrase in LEAK_PHRASES:
                if phrase in text:
                    offenders.append(f'{path.relative_to(ROOT)}: {phrase}')
        self.assertEqual(offenders, [], '\n'.join(offenders))

    def test_failed_card_fallback_is_specified(self):
        modes = (ROOT / '.claude/docs/automation-modes.md').read_text(encoding='utf-8')
        claude = (ROOT / 'CLAUDE.md').read_text(encoding='utf-8')
        agent = (ROOT / '.claude/agents/question-widget-specialist.md').read_text(encoding='utf-8')
        spec = (ROOT / 'studio-tests/agents/specialists/question-widget-specialist.md').read_text(encoding='utf-8')
        self.assertIn('failure or abort', modes)
        self.assertIn('failed delivery', modes)
        self.assertIn('restate the question as plain numbered', modes)
        self.assertIn('never renders', modes)
        self.assertIn('never renders', claude)
        self.assertIn('errors, is interrupted', agent)
        self.assertIn('Case 7:', spec)


class QuestionWidgetAgentTests(unittest.TestCase):
    def test_agent_is_registered(self):
        agent = ROOT / '.claude/agents/question-widget-specialist.md'
        spec = ROOT / 'studio-tests/agents/specialists/question-widget-specialist.md'
        self.assertTrue(agent.is_file(), 'agent definition missing')
        self.assertTrue(spec.is_file(), 'agent test spec missing')
        catalog = (ROOT / 'studio-tests/catalog.yaml').read_text(encoding='utf-8')
        self.assertIn('name: question-widget-specialist', catalog)
        self.assertIn('spec: studio-tests/agents/specialists/question-widget-specialist.md', catalog)

    def test_agent_is_read_only_and_count_is_consistent(self):
        text = (ROOT / '.claude/agents/question-widget-specialist.md').read_text(encoding='utf-8')
        self.assertIn('tools: Read, Glob, Grep', text)
        self.assertNotIn('Write', text.split('\n## ')[0])
        count = len(list((ROOT / '.claude/agents').glob('*.md')))
        self.assertEqual(count, 91, 'agent count drifted from the docs')
        claude = (ROOT / 'CLAUDE.md').read_text(encoding='utf-8')
        self.assertIn('91 coordinated Claude Code subagents', claude)


class SubagentQuestionBoundaryTests(unittest.TestCase):
    CANON_HEADING = '### Question Delivery (all runtimes)'
    # Every agent is a subagent: either opener is valid, the first when the
    # runtime hands it a question tool and the second when it has none.
    CANON_OPENERS = (
        'Use the native `question` tool as the default way to ask the user',
        'You have no question tool',
    )
    CANON_MARKERS = (
        'never ask it',
        'in your own window',
        '2-4',
        '"(Recommended)"',
        'This section overrides any softer wording',
    )
    SPEC_BULLET = (
        '- [ ] Returns every pending question to the orchestrator with 2-4 options '
        'and a recommendation; never calls the question tool'
    )

    def test_every_agent_declares_the_unified_question_clause(self):
        paths = sorted((ROOT / '.claude/agents').glob('*.md'))
        self.assertEqual(len(paths), 91, 'agent count drifted from the docs')
        offenders = []
        for path in paths:
            text = path.read_text(encoding='utf-8')
            if self.CANON_HEADING not in text:
                offenders.append(f'{path.name}: missing canonical heading')
                continue
            if not any(opener in text for opener in self.CANON_OPENERS):
                offenders.append(f'{path.name}: missing a question-delivery opener')
            for marker in self.CANON_MARKERS:
                if marker not in text:
                    offenders.append(f'{path.name}: missing {marker!r}')
        self.assertEqual(offenders, [], '\n'.join(offenders))

    def test_every_agent_spec_requires_the_subagent_boundary(self):
        paths = sorted((ROOT / 'studio-tests/agents').rglob('*.md'))
        self.assertEqual(len(paths), 91, 'agent spec count drifted from the catalog')
        offenders = []
        for path in paths:
            text = path.read_text(encoding='utf-8')
            if self.SPEC_BULLET not in text:
                offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [], '\n'.join(offenders))


class RuntimeAgentConfigTests(unittest.TestCase):
    CONFIG = pathlib.Path(os.environ.get(
        'OPENCODE_RUNTIME_CONFIG',
        '/root/.oc-opencode2/config/opencode/opencode.jsonc',
    ))
    MARKER = '### Question Delivery (all runtimes)'

    @unittest.skipUnless(_readable(CONFIG), 'runtime config not present on this machine')
    def test_registered_studio_agents_deny_question(self):
        # The runtime config is JSONC: strip full-line comments before parsing.
        text = re.sub(r'^\s*//.*$', '', self.CONFIG.read_text(encoding='utf-8'), flags=re.M)
        data = json.loads(text)
        agents = data.get('agents', {})
        offenders = []
        for name, agent in agents.items():
            system = agent.get('system', '')
            if isinstance(system, list):
                system = '\n'.join(
                    part if isinstance(part, str) else str(part.get('text', ''))
                    for part in system
                )
            if self.MARKER not in system:
                continue
            rules = agent.get('permissions', [])
            if not any(rule.get('action') == 'question' and rule.get('effect') == 'deny'
                       for rule in rules):
                offenders.append(name)
        self.assertEqual(offenders, [], 'studio agents without question deny: ' + ', '.join(offenders))
