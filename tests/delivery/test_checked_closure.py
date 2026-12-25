"""What a checked ticket leaves behind: closure asks an end for each item, and the run one for each question (ADR-051)."""
from pathlib import Path

from support.checked import CheckedFixture, finding, item, ref


class CheckedClosureTest(CheckedFixture):
    def leftovers(self):
        return {found['id']: found for found in self.call('leftover', 'list', self.record)['leftovers']}

    def end(self, identity, *where, **expected):
        return self.call('leftover', 'end', self.record, identity, *where, **expected)

    def reviewed(self):
        """A ticket from before the last look, whose approved reviews leave a problem for later, a gap that no test can show and an
        unproven claim."""
        self.closes_item_by_item()
        tests = self.round_of_tests()
        a, b = self.both(tests, a='REQUEST_CHANGES', b='REQUEST_CHANGES', found_a=[finding(), finding('F2')])
        self.rule(tests, [
            item('T1', 'LATER', ref(a), why=f'{self.reviews.delivery}/x is read twice, see @someone.', steps='Run summary twice.'),
            item('T2', 'GAP', ref(a, 'F2'), untestable=True, fix='No test can show this: the clock decides it.'),
            item('T3', 'UNPROVEN', ref(b))])
        code = self.round_of_code()
        self.both(code)
        self.rule(code, [item('T2', 'CLOSED')])
        self.gate(code)
        return tests, code

    def test_a_ticket_and_its_run_end_only_when_every_leftover_has_an_end(self):
        """N3, B2, B7, C6, D2, N7, O11: approval of a round is not the end of what it left open."""
        tests, code = self.reviewed()
        self.close_checked(tests, code, status=1)
        found = self.leftovers()
        self.assertEqual([(name, entry['end']) for name, entry in found.items()], [('T1', None), ('T2', None), ('T3', None)])
        # An issue: the factory writes it, and GitHub's own answer ends the item.
        written = self.call('leftover', 'text', self.record, 'T1')
        self.assertIn(f'before the change, on `{self.reviews.base}`', written['body'])
        self.assertNotIn(str(self.reviews.delivery), written['body'])
        self.assertNotIn('@someone', written['body'])
        self.assertIn('Run summary twice.', written['body'])
        self.assertIn(self.reviews.base, written['body'])
        self.assertIsNone(self.call('leftover', 'find', self.record, 'T1')['issue'])
        self.assertIn('create it', self.call('leftover', 'find', self.record, 'T1')['next'])
        self.search_stops_early()
        self.end('T1', '--issue', self.create_issue('Another text'), status=1, violation='leftover_issue')
        self.end('T1', '--issue', self.create_issue(written['body'], pull=True), status=1, violation='leftover_issue')
        self.end('T1', '--issue', 'https://github.com/other/app/issues/1', status=1, violation='leftover_issue')
        self.end('T1', '--ticket', self.ticket, status=1, violation='leftover_ticket')
        url = self.create_issue(written['body'])
        self.assertEqual(self.call('leftover', 'find', self.record, 'T1')['issue'], url)
        self.assertEqual(self.end('T1', '--issue', url)['end'], dict(kind='issue', at=url))
        # The owner decides where an unproven claim goes, and only there.
        self.end('T3', '--issue', url, status=1, violation='owner_answer_required')
        self.call('leftover', 'text', self.record, 'T3', status=1, violation='owner_answer_required')
        self.ask_owner('--leftover', 'T2', '--goes', 'nowhere', status=1, violation='answer_not_due')
        self.owner_says(self.ask_owner('--leftover', 'T3', '--goes', "the owner's list of checks"))
        self.assertEqual(self.leftovers()['T3']['end'], dict(kind='kept', at="the owner's list of checks"))
        # A question that is open with the owner lets the ticket close, not the run.
        self.reviews.check('full', self.closing, publish=False, status=1)
        self.end('T2', '--with-owner')
        self.close_checked(tests, code)
        self.transition('Done', '--manifest', self.reviews.root / 'closure.json')
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        written = self.call('leftover', 'text', self.record, 'T2')
        self.assertEqual(self.leftovers()['T2']['end']['at'], f"{written['title']}\n\n{written['body']}")
        self.end('T2', '--issue', self.create_issue(written['body'], state='closed'), status=1, violation='leftover_issue')
        self.end('T2', '--issue', self.create_issue(written['body']))
        self.cli('schedule', 'release')

    def test_a_lost_file_of_an_accepted_ruling_stops_nothing(self):
        """An accepted ruling cannot be retired, so its lost claims file once stopped the fixer, every review and closure."""
        def lose(path):
            claims, = Path(path).parent.glob('review/checker/*/claims.md')
            claims.unlink()
        rejected = self.rejected('first')
        lose(rejected)
        self.assertEqual(self.next()['action'], 'correct')
        tests = self.round_of_tests('second', role='fixer')
        self.both(tests)
        self.rule(tests, [item('T1', 'CLOSED')])
        code = self.round_of_code()
        self.both(code)
        self.rule(code)
        self.gate(code)
        lose(tests)
        lose(code)
        self.close_checked(tests, code)

    def search_stops_early(self):
        """A full last page is not the end of the list: an older issue may hold the marker."""
        kept = self.github()
        self.set_github(issues=[dict(number=number, body='Another') for number in range(1, 3002)])
        found = self.call('leftover', 'find', self.record, 'T1')
        self.assertEqual((found['issue'], found['complete']), (None, False))
        self.assertIn('factory-leftover:', found['next'])
        self.assertNotIn('create it', found['next'])
        self.save_github(kept)

    def test_a_run_can_stop_and_go_on_with_a_question_open(self):
        self.reviewed()
        self.end('T1', '--with-owner')
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        self.cli('schedule', 'release', '--unfinished')
