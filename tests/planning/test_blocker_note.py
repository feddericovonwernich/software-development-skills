"""Which ticket changes a coordinator's blocker note may carry without drift (ADR-036).

`ticket reconcile-blocked` reports drift instead of refusing it. Drift is every change since the attempt started
the ticket, except the status and the blocker note: Implementation Handoff or Notes, which may only grow. What
they gained is listed for a person to confirm. Asked with the shipped ticket template, as real tickets are.
"""
import sys
import unittest

from support.cli import FACTORY, ROOT

sys.path.insert(0, str(FACTORY.parent))
from factorylib.planning import blocker_note_additions, blocker_note_drift, read_note

TEMPLATE = ROOT / 'resources/obsidian-vault/tickets-system/templates/ticket-template.md'
BLOCKER = 'Blocker: the offline fixture is absent'


class BlockerNoteTest(unittest.TestCase):
    def setUp(self):
        self.metadata, self.body = read_note(TEMPLATE)

    def changed(self, old, new, **metadata):
        self.assertIn(old, self.body)
        current = (dict(self.metadata, **metadata), self.body.replace(old, new, 1))
        return blocker_note_drift((self.metadata, self.body), current), blocker_note_additions(
            (self.metadata, self.body), current)

    def test_the_blocker_in_the_template_s_own_places_is_not_drift(self):
        bullet = '- Blocker details when status is `Blocked`'
        notes = '- Implementation notes: ...'
        definition = '## Definition of Ready Checklist'
        checklist = '- [ ] Handoff notes are concise and ticket-specific.'
        for old, new, added in (
                (checklist, f'{checklist}\n- {BLOCKER}', [f'- {BLOCKER}']),
                (bullet, f'{bullet}: {BLOCKER}', [f'{bullet}: {BLOCKER}']),
                (notes, f'{notes}\n- {BLOCKER}', [f'- {BLOCKER}']),
                (definition, f'## Notes\n{BLOCKER}\n\n{definition}', [BLOCKER])):
            with self.subTest(new=new):
                self.assertEqual(self.changed(old, new, status='Blocked'), ([], added))

    def test_other_changes_are_drift_and_note_additions_are_listed(self):
        notes = '- Implementation notes: ...'
        drift, added = self.changed(notes, f'{notes}\n- {BLOCKER}\n- Also export customer records')
        self.assertEqual((drift, added), ([], [f'- {BLOCKER}', '- Also export customer records']))
        self.assertEqual(self.changed(notes, '- Implementation notes: none')[0],
                         ['section: Implementation Handoff (optional) (existing text changed)'])
        self.assertEqual(self.changed('- Rollout details\n', '')[0], ['section: Notes (optional) (existing text changed)'])
        self.assertEqual(self.changed('## Architecture References (optional)', '## Notes on scope\nRemote sync\n\n'
                                      '## Architecture References (optional)')[0], ['section: Notes on scope'])
        self.assertEqual(self.changed('Scenario: [Non-functional expectation] (optional)',
                                      'Scenario: Export customer records')[0],
                         ['section: Acceptance Criteria (Gherkin)'])
        self.assertEqual(self.changed(notes, notes, type='Bug')[0], ['metadata: type'])
        self.body = f'Remote sync is out.\n{self.body}'
        self.assertEqual(self.changed('is out', 'is in')[0], ['section: (before the first section)'])
        # A note that a label opens ends at the next label; one under a heading keeps the labels in it.
        self.body = 'Notes:\n- Local\n\nExcludes:\n- Remote sync\n'
        self.assertEqual(self.changed('Excludes:\n', 'Excludes:\n- Nothing else\n')[0], ['section: Excludes'])
