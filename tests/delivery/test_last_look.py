"""The last look at what the reviews of a ticket left open: when it is made, what it may say and what closes on it (ADR-052)."""
from pathlib import Path
import sys

from support.checked import item
from support.cli import FACTORY
from support.handoff import metadata
from support.looks import LookFixture, issue

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.retry import reset_lane


class LastLookTest(LookFixture):
    def test_a_ticket_closes_on_one_last_look_whose_items_have_an_issue(self):
        """A-M9, N1: closure binds it, and from then on it counts whatever happens to the checkout."""
        self.left_open(T1='LATER', T2='GAP')
        self.close_checked(*self.rounds, status=1)
        status = self.next('last-look')
        self.assertEqual((status['action'], status['command']), ('open_round', ['leftover', 'look', str(self.record)]))
        self.look([self.looked('T1'), self.looked('T2', 'GAP')], [issue('T1'), issue('T2', title='A test is missing')])
        self.assertIsNone(self.next('last-look'))
        self.assertEqual({name: found['end'] for name, found in self.leftovers().items()}, dict(T1=None, T2=None))
        self.open_look(status=1, violation='look_not_due')
        self.close_checked(*self.rounds, status=1)  # The closure must say on which look it closes.
        self.done()
        # The ticket is Done and its run is not: every item needs its end.
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        self.reviews.commit_summary('Somebody works on\n')
        self.assertEqual(sorted(self.leftovers()), ['T1', 'T2'])
        self.open_look(status=1, violation='look_not_due')

    def test_its_checker_reads_the_finished_product_and_runs_nothing(self):
        """A-S1, A-M4, O-M6: one checker, in no gate and no limit, with the texts behind the items."""
        self.left_open(T1='LATER', T2='UNPROVEN')
        self.link = Path(self.open_look()['round'])
        self.assertEqual(self.open_look()['round'], str(self.link))  # A repeat finds the same round.
        for role in ('verifier', 'fresh-b', 'fixer'):
            self.prepare_lane(self.link, role, status=1, violation='invalid_round')
        prepared = self.prepare_lane(self.link, 'checker')
        fields, body = metadata(Path(prepared['dispatch'])), Path(prepared['dispatch']).read_text()
        self.assertEqual([(owed['id'], owed['state'], owed['data_risk']) for owed in fields['owes']['items']],
                         [('T1', 'LATER', False), ('T2', 'UNPROVEN', False)])
        self.assertIn('nothing can be run', body)
        self.assertIn('Write the issues for the items that stay', body)
        self.assertNotIn('BLOCK', body)
        sources = ' '.join(source['purpose'] for source in fields['lane_inputs'])
        for expected in ('open items', 'Ruling of tests/ticket that left T1', 'Verdict of contextual-a', 'Approved tests of ticket'):
            self.assertIn(expected, sources)
        self.assertEqual(metadata(self.link)['binding'], metadata(self.rounds[1])['binding'])
        self.evidence = None
        looked = [self.looked('T1'), self.looked('T2', 'UNPROVEN')]
        self.rule(self.link, looked, prepared=prepared, accept=False, issues=None, status=1, violation='invalid_ruling')
        self.rule(self.link, [item('T1', 'BLOCK'), looked[1]], prepared=prepared, accept=False, issues=[issue('T2')], status=1,
                  violation='invalid_ruling')
        self.rule(self.link, looked, prepared=prepared, issues=[issue('T1'), issue('T2')])
        self.gate(self.rounds[1])  # No gate and no approval changed.

    def test_it_counts_only_for_the_product_and_the_items_it_ruled_on(self):
        """A-M9, O-M2, O-S1."""
        self.left_open(T1='LATER')
        self.look([self.looked('T1', 'CLOSED')], [])
        self.assertEqual(self.leftovers(), {})
        # The product moves on: the look counts for nothing, and closure needs a new one.
        f = self.reviews
        f.head = f.commit_summary('Show all run counts, in order\n')
        f.retain_inputs()
        self.rounds = self.rounds[0], self.reviewed_code()
        self.assertEqual(sorted(self.leftovers()), ['T1'])
        self.close_looked(status=1)
        first = self.link
        self.look([self.looked('T1')], [issue('T1')])
        self.assertNotEqual(self.link, first)
        self.close_looked()

    def reviewed_code(self):
        code = self.round_of_code()
        self.both(code)
        self.rule(code)
        self.gate(code)
        return code

    def test_a_serious_item_waits_for_the_owner_who_can_have_it_fixed_now(self):
        """N2, A2-M1, O-M1, O-M3."""
        self.left_open(T1='GAP')
        self.look([self.looked('T1', serious=True)], [issue('T1')])
        self.close_looked(status=1)
        status = self.next('last-look')
        self.assertEqual((status['action'], status['canBlock']), ('ask', True))
        self.goes('T1', 'fix')
        self.cli('leftover', 'end', self.record, 'T1', '--ticket', self.another_ticket(''), status=1, violation='leftover_filed')
        self.assertEqual(self.next('last-look')['action'], 'correct')
        self.close_looked(status=1)
        request = self.ask_owner('--leftover', 'T1', '--goes', 'issue')
        self.assertIn('summary counts an empty run twice.', request['form'])
        self.owner_says(request)
        self.assertIsNone(self.next('last-look'))
        self.close_looked()

    def test_it_waits_for_the_gates(self):
        tests = self.round_of_tests()
        self.open_look(status=1)
        self.both(tests)
        self.rule(tests)
        self.assertIsNone(self.next('last-look'))
        code = self.round_of_code()
        self.both(code)
        self.rule(code)
        self.open_look(status=1, violation='look_not_due')  # Nothing is open.
        self.close_checked(tests, code)

    def test_without_a_checker_the_owner_lets_the_ticket_close_item_by_item(self):
        """And until then only a renewed budget helps."""
        self.left_open(T1='LATER')
        self.link = Path(self.open_look()['round'])
        self.ask_owner('--without-last-look', status=1, violation='answer_not_due')
        self.exhaust_checker(self.link)
        status = self.statuses()['last-look', 'ticket']
        self.assertEqual((status['next']['action'], status['next']['canBlock']), ('exhausted', True))
        self.assertIs(reset_lane([status], 'last-look-ticket-checker', {('last-look', 'ticket', 'checker')}), status)
        self.owner_says(self.ask_owner('--without-last-look'))
        self.assertIsNone(self.next('last-look'))
        self.open_look(status=1, violation='look_not_due')
        self.close_checked(*self.rounds, status=1)
        written = self.call('leftover', 'text', self.record, 'T1')
        self.call('leftover', 'end', self.record, 'T1', '--issue', self.create_issue(written['body']))
        self.close_checked(*self.rounds)
