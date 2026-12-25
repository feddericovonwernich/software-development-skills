"""May a decision the factory took stand, and may the ticket close on it? TicketDelivery's and Planning's rules (ADR-045)."""
import re
import sys
import unittest

from support import ROOT
from support.cli import FACTORY
from support.vault import ADR
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket
from factorylib.planning import adr_gaps


class DelegatedDecisionTest(unittest.TestCase):
    def decide(self, *decisions, **options):
        return ticket.recorded(list(decisions), 'Show zero?', options.pop('adr', 'docs/adr-1.md'), 'owner', options.pop('rounds', 2), **options)

    def test_a_decision_is_recorded_replaced_and_withdrawn_without_losing_its_entry(self):
        first = self.decide()
        self.assertEqual([entry['number'] for entry in ticket.in_force(first)], [1])
        second = self.decide(*first, adr='docs/adr-2.md', replaces=1)
        self.assertEqual(([entry['number'] for entry in second], [entry['number'] for entry in ticket.in_force(second)]), ([1, 2], [2]))
        last = ticket.withdrawn(second, 2, 'The API answers it', 'owner', 3)
        self.assertEqual((len(last), ticket.in_force(last)), (2, []))
        refuses(self, 'invalid_decision', ticket.withdrawn, last, 2, 'Again', 'owner', 3)
        refuses(self, 'invalid_decision', ticket.withdrawn, first, 1, ' ', 'owner', 3)
        refuses(self, 'invalid_decision', self.decide, *first)  # One ADR, one decision.
        for path in ('/etc/a.md', '../a.md', '.sdlc/a.md', 'a.txt', '', 'a//b.md'):
            refuses(self, 'invalid_decision', self.decide, adr=path)

    def test_a_review_binds_every_decision_in_force(self):
        view = ticket.decision_view(self.decide(), {'docs/adr-1.md': 'd'})
        ticket.require_reviewed_decisions(view, {'d', 'x'})
        refuses(self, 'decision_not_reviewed', ticket.require_reviewed_decisions, view, {'x'})
        refuses(self, 'decision_adr_missing', ticket.require_reviewed_decisions, [dict(view[0], sha256=None)], {'x'})
        self.assertIn('Show zero? See `docs/adr-1.md`', ticket.decisions_text(view))
        ticket.require_complete_adr(view[0], [])
        refuses(self, 'decision_adr_incomplete', ticket.require_complete_adr, view[0], ['a Context of its own'])
        self.assertEqual((ticket.decisions_text([]), ticket.decisions_text(None)), ('', ''))

    def test_the_plan_and_final_reviews_bind_the_intake(self):
        intake = dict(id='DEM-R-001', sha256='i')
        light = ('final', 'ticket')
        for mode, checklist, staged, plan, final, other in (
                ('light', False, False, light, light, ('tests', 'ticket')),
                ('light', True, False, light, light, ('tests', 'ticket')), ('full', True, False, light, light, ('code', 'ticket')),
                ('full', False, False, ('tests', 'ticket'), ('code', 'ticket'), ('architecture', 'ticket')),
                ('full', False, True, ('tests', 'plan'), ('code', 'cumulative'), ('code', 'slice-01'))):
            route = dict(mode=mode, checklist=checklist, staged=staged, docs_required=False)
            for place in (plan, final):
                with self.subTest(mode=mode, checklist=checklist, staged=staged, place=place):
                    refuses(self, 'intake_not_reviewed', ticket.require_reviewed_intake, *place, route, intake, {'x'})
                    ticket.require_reviewed_intake(*place, route, intake, {'i'})
                    ticket.require_reviewed_intake(*place, route, None, {'x'})  # From an earlier release, or standalone.
            ticket.require_reviewed_intake(*other, route, intake, {'x'})

    def test_a_closure_needs_the_last_review_to_have_judged_it(self):
        decisions, adr = self.decide(), 'docs/adr-1.md'
        view = ticket.decision_view(decisions, {adr: 'd'})
        facts = dict(reviewed_at=2, bound={'d'}, delivered={adr: 'd'}, gaps={adr: []})
        ticket.require_closable_decisions(decisions, view, **facts)
        for change in (dict(reviewed_at=1), dict(bound=set()), dict(delivered={adr: 'other'}), dict(delivered={adr: None}),
                       dict(gaps={adr: ['a Context of its own']})):
            refuses(self, 'invalid_closure', ticket.require_closable_decisions, decisions, view, **{**facts, **change})
        dropped = ticket.withdrawn(decisions, 1, 'No longer', 'owner', 3)
        refuses(self, 'invalid_closure', ticket.require_closable_decisions, dropped, [], **facts)
        ticket.require_closable_decisions(dropped, [], **{**facts, 'reviewed_at': 3})

    def test_an_adr_stands_only_when_it_is_accepted_and_reasoned(self):
        self.assertEqual(adr_gaps(ADR), [])
        for before, after, gap in (
                ('Accepted', 'Proposed', 'status'), ('An empty folder shows nothing, and operators read that as a failure.', '', 'Context'),
                ('The summary shows zero.', '<decision>', 'Decision'), ('Alternative: hide the summary', 'Another way', 'Alternative'), ('it looks like a failure', '', 'Why not chosen'),
                ('one more line on an empty screen', '', 'Negative')):
            with self.subTest(gap=gap):
                found, = adr_gaps(ADR.replace(before, after, 1))
                self.assertIn(gap, found)
        template = ROOT / 'resources/skills/software-development/project-architecture-design/references/templates/adr.template.md'
        self.assertEqual(len(adr_gaps(template.read_text())), 6)  # Its own text counts for nothing.
        # The format that the vault's guide suggests: refused as it comes, and accepted once somebody fills it in.
        guide = (ROOT / 'resources/obsidian-vault/docs/PROJECT-DOCS-GUIDE.md').read_text()
        suggested = guide.partition('```markdown\n# ADR-001')[2].partition('```')[0]
        self.assertEqual(len(adr_gaps(suggested)), 5)
        self.assertEqual(adr_gaps(re.sub(r'<([^>]+)>', r'Here: \1', suggested)), [])


if __name__ == '__main__':
    unittest.main()
