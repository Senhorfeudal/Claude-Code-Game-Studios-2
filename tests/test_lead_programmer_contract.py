"""Guardrails for the lead-programmer agent's review and sketch contracts.

Run: python3 -m unittest discover -s tests -p test_lead_programmer_contract.py -v
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENT = ROOT / '.claude/agents/lead-programmer.md'
SKETCH_README = ROOT / 'docs/architecture/sketches/README.md'

VERDICTS = ('APPROVE', 'APPROVE WITH SUGGESTIONS', 'REQUEST CHANGES', 'NOT ASSESSED')
SEVERITIES = ('blocking', 'major', 'minor', 'nit')
CATEGORIES = ('correctness', 'readability', 'performance', 'testability',
              'standards', 'security')
SKETCH_STATUSES = ('proposed', 'accepted', 'superseded')
SKETCH_SECTIONS = ('Context', 'Module boundaries', 'Interfaces (contracts)',
                   'Data flow', 'Dependency direction', 'Risks',
                   'Alternatives considered', 'Decision')


class LeadProgrammerContractTests(unittest.TestCase):
    def setUp(self):
        self.text = AGENT.read_text(encoding='utf-8')

    def test_contract_section_is_placed_between_responsibilities_and_standards(self):
        self.assertIn('### Code Review Output Contract', self.text)
        responsibilities = self.text.index('### Key Responsibilities')
        contract = self.text.index('### Code Review Output Contract')
        standards = self.text.index('### Coding Standards Enforcement')
        self.assertLess(responsibilities, contract)
        self.assertLess(contract, standards)

    def test_contract_block_and_verdicts(self):
        for phrase in (
            '## Code Review: [scope]',
            'Verdict: APPROVE | APPROVE WITH SUGGESTIONS | REQUEST CHANGES | NOT ASSESSED',
            'Findings: [N] (blocking [N], major [N], minor [N], nit [N])',
            '| # | File:line | Severity | Category | Finding | Suggested fix |',
            'Not assessed: [what could not be read and why, or "none"]',
        ):
            self.assertIn(phrase, self.text, f'contract block lost: {phrase}')
        for verdict in VERDICTS:
            self.assertIn(verdict, self.text, f'verdict vocabulary lost: {verdict}')

    def test_severity_and_category_vocabularies(self):
        for severity in SEVERITIES:
            self.assertIn(severity, self.text, f'severity lost: {severity}')
        for category in CATEGORIES:
            self.assertIn(category, self.text, f'category lost: {category}')
        self.assertIn('must fix before merge', self.text)
        self.assertIn('should fix', self.text)

    def test_finding_evidence_and_verdict_rules(self):
        for phrase in (
            'One row per finding',
            'no finding without `file:line` evidence',
            'no vague row',
            'concrete suggested fix',
            '`REQUEST CHANGES` when any blocking finding exists',
            '`APPROVE WITH SUGGESTIONS` when only major, minor or nit findings remain',
            '`APPROVE` when there are none',
            '`NOT ASSESSED` when the code could not be read (never `APPROVE`)',
            'A finding you could not verify is `NOT ASSESSED`, not a guess',
            '`python3 .claude/scripts/code-smells.py --changed`',
            'explicitly dismissed with a reason',
            'You never write the block to a file yourself',
        ):
            self.assertIn(phrase, self.text, f'contract rule lost: {phrase}')

    def sketch_section(self):
        start = self.text.index('### Architecture Sketch')
        end = self.text.index('### Coding Standards Enforcement', start)
        # Normalize wrapping so multi-line phrases can be asserted as written.
        return ' '.join(self.text[start:end].split())

    def test_architecture_sketch_section_is_placed_after_the_review_contract(self):
        contract = self.text.index('### Code Review Output Contract')
        sketch = self.text.index('### Architecture Sketch')
        standards = self.text.index('### Coding Standards Enforcement')
        self.assertLess(contract, sketch)
        self.assertLess(sketch, standards)

    def test_architecture_sketch_header_and_status_vocabulary(self):
        section = self.sketch_section()
        for phrase in (
            'docs/architecture/sketches/<system>.md',
            'Status: proposed | accepted | superseded',
            'Owner: lead-programmer',
            'Supersedes:',
            'Superseded by:',
        ):
            self.assertIn(phrase, section, f'sketch header lost: {phrase}')
        for status in SKETCH_STATUSES:
            self.assertIn(status, section, f'sketch status lost: {status}')

    def test_architecture_sketch_required_sections(self):
        section = self.sketch_section()
        for name in SKETCH_SECTIONS:
            self.assertIn(name, section, f'sketch section lost: {name}')

    def test_no_implementation_before_the_sketch_is_accepted(self):
        section = self.sketch_section()
        for phrase in (
            'No implementation starts before the sketch is `accepted`',
            'only the user (or',
            "`technical-director` on the user's explicit confirmation",
            'moves it to',
            'A `superseded` sketch stays on disk and points at its successor',
            'Sketches are not source code',
            'proposed to the user like any other write',
        ):
            self.assertIn(phrase, section, f'sketch rule lost: {phrase}')

    def test_sketches_readme_matches_the_agent_contract(self):
        self.assertTrue(SKETCH_README.is_file(), 'sketches README missing')
        readme = SKETCH_README.read_text(encoding='utf-8')
        for phrase in ('docs/architecture/sketches/<system>.md',
                       'Owner: lead-programmer', 'Supersedes:', 'Superseded by:'):
            self.assertIn(phrase, readme, f'README lost: {phrase}')
        for status in SKETCH_STATUSES:
            self.assertIn(status, readme, f'README status lost: {status}')
        for name in SKETCH_SECTIONS:
            self.assertIn(f'## {name}', readme, f'README template section lost: {name}')

    def test_delegation_map_is_kept(self):
        self.assertIn('### Delegation Map', self.text)
        for delegate in ('gameplay-programmer', 'engine-programmer', 'ai-programmer',
                         'network-programmer', 'tools-programmer', 'ui-programmer'):
            self.assertIn(delegate, self.text, f'delegation lost: {delegate}')
        self.assertIn('Reports to: `technical-director`', self.text)

    def test_must_not_do_section_is_kept(self):
        self.assertIn('### What This Agent Must NOT Do', self.text)
        for phrase in (
            'Make high-level architecture decisions without technical-director approval',
            'Override game design decisions',
            'Directly implement features',
            'Change build infrastructure',
        ):
            self.assertIn(phrase, self.text, f'must-not-do rule lost: {phrase}')


if __name__ == '__main__':
    unittest.main()
