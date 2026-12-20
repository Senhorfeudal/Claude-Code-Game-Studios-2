"""Guardrails for the @spy external-scout agent and its skill integration.

Run: python3 -m unittest discover -s tests -p test_spy_agent.py -v
"""
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENT = ROOT / '.claude/agents/spy.md'
SPEC = ROOT / 'studio-tests/agents/specialists/spy.md'
SCAN_DOC = ROOT / '.claude/docs/external-scan.md'
SOFTWARE_REF = ROOT / '.claude/skills/brainstorm/references/software-concept.md'
SKILLS = ('brainstorm', 'prototype', 'start', 'next-step')


class SpyAgentTests(unittest.TestCase):
    def test_agent_is_registered(self):
        self.assertTrue(AGENT.is_file(), 'spy agent definition missing')
        self.assertTrue(SPEC.is_file(), 'spy test spec missing')
        catalog = (ROOT / 'studio-tests/catalog.yaml').read_text(encoding='utf-8')
        self.assertIn('name: spy', catalog)
        self.assertIn('spec: studio-tests/agents/specialists/spy.md', catalog)

    def test_agent_is_read_only_and_web_enabled(self):
        text = AGENT.read_text(encoding='utf-8')
        frontmatter = text.split('---', 2)[1]
        self.assertIn('WebSearch', frontmatter)
        self.assertIn('WebFetch', frontmatter)
        self.assertIn('Agent', frontmatter)
        self.assertIn('model: inherit', frontmatter)
        self.assertNotIn('Write', frontmatter)
        self.assertNotIn('Edit', frontmatter)
        self.assertNotIn('AskUserQuestion', frontmatter)
        # An agent has no question tool: the orchestrator asks for it.
        self.assertIn('orchestrator', text)
        self.assertIn('no question tool', text)
        self.assertIn('websearch', text)
        self.assertIn('webfetch', text)

    def test_suggestion_types_and_output_contract(self):
        text = AGENT.read_text(encoding='utf-8')
        for kind in ('IMPROVEMENT', 'IMPLEMENTATION', 'FIX'):
            self.assertIn(kind, text)
        for confidence in ('High', 'Medium', 'Low'):
            self.assertIn(confidence, text)
        self.assertIn('Research brief', text)
        self.assertIn('Local comparison', text)
        self.assertIn('Suggestions', text)
        self.assertIn('Recommendation, then the question for the orchestrator', text)
        self.assertIn('Recommendation: ADOPT', text)
        self.assertIn('This part is mandatory', text)
        self.assertIn('**INCOMPLETE**', text)
        self.assertIn('## Question for the orchestrator', text)
        self.assertIn('## Recommendation', text)
        self.assertIn('## Review verdict', text)
        self.assertIn('Correct it', text)
        self.assertIn('At most **3 run at once**', text)

    def test_scan_consumers_keep_the_read_only_contract(self):
        # /brainstorm no longer spawns the spy: external research is the user's
        # manual call there.
        brainstorm = (ROOT / '.claude/skills/brainstorm/SKILL.md').read_text(encoding='utf-8')
        self.assertIn('run `/spy` yourself', brainstorm)
        for name in ('prototype', 'start', 'next-step'):
            text = (ROOT / '.claude/skills' / name / 'SKILL.md').read_text(encoding='utf-8')
            self.assertIn('spy', text, f'{name} does not mention spy')
            self.assertIn('Write no files', text, f'{name} lacks the read-only return contract')
        # start and next-step had no Agent tool before this integration.
        for name in ('start', 'next-step'):
            text = (ROOT / '.claude/skills' / name / 'SKILL.md').read_text(encoding='utf-8')
            self.assertIn('Agent', text.split('allowed-tools:', 1)[1].split('\n', 1)[0])

    def test_spy_is_a_sector_scout_with_reapplication(self):
        text = AGENT.read_text(encoding='utf-8')
        self.assertIn('game or app/tool', text)
        self.assertIn('sector', text)
        self.assertIn('reapplication', text)
        self.assertIn('external-scan.md', text)

    def test_evidence_discipline_requires_rechecking_claims(self):
        text = AGENT.read_text(encoding='utf-8')
        for phrase in (
            '## Evidence discipline — re-check before asserting',
            'Be sincere and precise',
            'After obtaining **any** result, re-evaluate the assertion',
            '**Does the source actually say this?**',
            '**Fact or inference?**',
            '**Corroborate what drives a suggestion.**',
            '**Handle conflict honestly.**',
            '**State limits, not certainty.**',
            'Fewer well-checked findings are better',
            'professional and analytical',
        ):
            self.assertIn(phrase, text, f'spy evidence discipline lost: {phrase}')
        spec = SPEC.read_text(encoding='utf-8')
        self.assertIn('Case 9: Search snippet that overstates', spec)
        scan = SCAN_DOC.read_text(encoding='utf-8')
        self.assertIn('re-checks every assertion', scan)
        self.assertIn('NOT ASSESSED` is preferred', scan)

    def test_personal_study_of_mechanics_is_not_blocked_by_copyright(self):
        text = AGENT.read_text(encoding='utf-8')
        for phrase in (
            '## Reuse scope — personal, non-commercial study',
            'Do not treat copyright as a reason to refuse',
            'Mechanics, rules, control schemes, data layouts, architecture, tuning,',
            'You may "copy" those mechanics and ideas',
            'Studying how a commercial game solves a mechanic is fully',
            'The only boundary is protected **expression**, not ideas',
            'verbatim source code as your own or as a ready',
        ):
            self.assertIn(phrase, text, f'spy reuse scope lost: {phrase}')
        spec = SPEC.read_text(encoding='utf-8')
        self.assertIn('Case 8: Mechanic from a commercial game', spec)
        scan = SCAN_DOC.read_text(encoding='utf-8')
        self.assertIn('Licence is recorded', scan)
        self.assertIn('it never blocks a mechanic', scan)

    def test_external_scan_protocol_is_shared(self):
        text = SCAN_DOC.read_text(encoding='utf-8')
        for phrase in ('design/external-scan.md', '## When to scan',
                       '## Sector scope', '## Approval boundary',
                       'proposed', 'applied', 'declined',
                       'NOT ASSESSED — NO DATA'):
            self.assertIn(phrase, text, f'external-scan.md lacks {phrase}')

    def test_brainstorm_research_is_manual(self):
        text = (ROOT / '.claude/skills/brainstorm/SKILL.md').read_text(encoding='utf-8')
        self.assertIn('External research (optional, manual)', text)
        self.assertIn('run `/spy` yourself', text)
        self.assertIn('design/external-scan.md', text)
        self.assertNotIn('mandatory, both branches', text)
        software = SOFTWARE_REF.read_text(encoding='utf-8')
        self.assertIn('External research (optional, manual)', software)
        self.assertIn('design/external-scan.md', software)

    def test_downstream_skills_consume_the_scan(self):
        for name in SKILLS + ('map-systems',):
            text = (ROOT / '.claude/skills' / name / 'SKILL.md').read_text(encoding='utf-8')
            self.assertIn('external-scan.md', text, f'{name} does not read the scan')
        design_ref = (ROOT / '.claude/skills/design-system/references/2-gather-context.md')
        self.assertIn('external-scan.md', design_ref.read_text(encoding='utf-8'))

    def test_agent_count_is_consistent(self):
        count = len(list((ROOT / '.claude/agents').glob('*.md')))
        self.assertEqual(count, 91, 'agent count drifted from the docs')
        claude = (ROOT / 'CLAUDE.md').read_text(encoding='utf-8')
        self.assertIn('91 coordinated Claude Code subagents', claude)


class AgentCheckNotesTests(unittest.TestCase):
    def notes(self, agent):
        result = subprocess.run(
            ['bash', str(ROOT / '.claude/scripts/agent-check.sh'), '--agent', agent],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return [line for line in result.stdout.splitlines() if 'asks-user' in line]

    def test_tool_mentions_are_not_reported_as_asks_user(self):
        for agent in ('spy', 'question-widget-specialist'):
            self.assertEqual(self.notes(agent), [], f'{agent} has asks-user noise')

    def test_real_ask_instructions_are_still_reported(self):
        self.assertTrue(self.notes('accessibility-specialist'),
                        'agent-check lost real asks-user detection')
