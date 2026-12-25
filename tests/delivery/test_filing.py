"""Filing what a merged ticket leaves behind: who allows it, and that nothing is ever filed twice (ADR-052)."""
import sys
from types import SimpleNamespace
from unittest.mock import patch

from support.cli import FACTORY
from support.looks import LookFixture, issue

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _filing
from factorylib.core import Failure
from factorylib.delivery.ticket import delivery_marker

TEXT = '### Item T2'


class FilingTest(LookFixture):
    def looked_at(self, *names, issues=None, **serious):
        """A ticket whose last look leaves problems for later."""
        self.left_open(**{name: 'LATER' for name in names})
        self.look([self.looked(name) for name in names], issues or [issue(name) for name in names])

    def ends(self):
        return {name: found['end'] and found['end']['at'].rpartition('/')[2] for name, found in self.leftovers().items()}

    def test_the_issues_are_filed_once_with_the_text_that_was_read(self):
        """O-M6, A2-M3: and an item that its issue does not hold gets one of its own, never the group again."""
        self.looked_at('T1', 'T2', 'T3', issues=[issue('T1', 'T2'), issue('T3')])
        self.merged('file-issues')
        read = self.read()
        self.assertEqual((read['repository'], [entry['items'] for entry in read['issues']]),
                         (dict(repository='github.com/acme/app', public=True), [['T1', 'T2'], ['T3']]))
        self.file(read='0' * 64, status=1, violation='filing_unread')
        self.assertEqual(self.issues(), [])
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        self.set_github(without=TEXT)
        self.file(read=read['digest'])
        first, own, other = self.issues()
        self.assertEqual((first['title'], first['body'], other['body']),
                         (read['issues'][0]['title'], read['issues'][0]['body'].replace(TEXT, ''), read['issues'][1]['body']))
        self.assertIn(TEXT, own['body'])
        self.assertNotIn('### Item T1', own['body'])
        self.assertEqual(self.ends(), dict(T1='1', T2='2', T3='3'))
        self.file()
        self.assertEqual(len(self.issues()), 3)
        self.cli('schedule', 'release')

    def test_a_lost_answer_is_never_a_reason_to_send_again(self):
        """A-M5."""
        self.looked_at('T1', 'T2')
        self.merged('file-issues')
        # GitHub made the issue and the answer was lost: the search finds it, at once or later.
        self.set_github(creating='lost')
        self.file()
        self.assertEqual((self.ends(), len(self.issues())), (dict(T1='1', T2='2'), 2))

    def test_a_ticket_that_started_over_never_takes_an_issue_of_its_earlier_delivery(self):
        """O-M4, A2-M2: at worst the same problem has two issues."""
        self.looked_at('T1')
        self.merged('file-issues')
        self.create_issue('### Item T1 ' + delivery_marker(dict(ticket=self.ticket, run='an-earlier-run'), dict(rule=1))('T1'))
        self.file()
        self.assertEqual((self.ends(), len(self.issues())), (dict(T1='2'), 2))

    def test_an_issue_that_shows_late_is_not_filed_twice(self):
        """A-M5: nothing is sent again by itself."""
        self.looked_at('T1')
        self.merged('file-issues')
        self.set_github(creating='lost', late=3)
        self.file(status=1, violation='filing_uncertain')
        self.file(status=1, violation='filing_uncertain')
        self.assertEqual(len(self.issues()), 1)
        self.set_github(late=0)
        self.file('--send-again')  # It searches once more first, and there it is.
        self.assertEqual((self.ends(), len(self.issues())), (dict(T1='1'), 1))

    def test_a_request_that_never_arrived_is_sent_again_only_by_the_coordinators_word(self):
        """A-M5: a refusal needs no word."""
        self.looked_at('T1')
        self.merged('file-issues')
        self.set_github(creating='refused')
        self.file(status=1, violation='filing_refused')
        self.set_github(creating='dropped')
        self.file(status=1, violation='filing_uncertain')
        self.file(status=1, violation='filing_uncertain')
        self.assertEqual(self.issues(), [])
        self.file('--send-again')
        self.assertEqual((self.ends(), len(self.issues())), (dict(T1='1'), 1))

    def test_a_list_that_cannot_be_read_to_its_end_proves_nothing(self):
        self.looked_at('T1')
        self.merged('file-issues')
        self.set_github(busy=True)
        self.file(status=1, violation='filing_uncertain')
        self.assertEqual(self.issues(), [])
        self.set_github(busy=False)
        # An issue from before this delivery is not its own, and ends the search.
        self.set_github(issues=[dict(number=1, body='Old', created_at='2020-01-01T00:00:00Z')])
        self.file()
        self.assertEqual((self.ends(), len(self.issues())), (dict(T1='2'), 2))

    def test_a_withdrawal_between_two_issues_stops_the_second(self):
        """O-S5: the form names the titles. A permission taken back counts for the next creation."""
        self.looked_at('T1', 'T2')
        self.merged()
        self.file(status=1, violation='permission_required')
        self.assertEqual(self.issues(), [])
        request = self.request('file-issues', tickets=[self.ticket])
        for title in ('Summary is wrong for T1', 'Summary is wrong for T2', 'github.com/acme/app', 'public'):
            self.assertIn(title, request['form'])
        self.reply(request['form'])
        self.apply(request)
        create = _filing._create

        def then_withdraw(*args):
            left = create(*args)
            self.withdraw('file-issues', ticket=self.ticket)
            return left
        with patch.object(_filing, '_create', then_withdraw), self.assertRaises(Failure) as caught:
            _filing.file(SimpleNamespace(root=self.root, record=self.record, check=False, read=self.read()['digest'], unmerged=False,
                                         send_again=False))
        self.assertEqual(caught.exception.code, 'permission_required')
        self.assertEqual((self.ends(), len(self.issues())), (dict(T1='1', T2=None), 1))

    def test_a_repository_that_became_public_asks_again(self):
        """A-M10, O-S6."""
        self.looked_at('T1')
        self.set_github(private=True)
        self.merged('file-issues')
        read = self.read()['digest']
        self.set_github(private=False)
        self.file(read=read, status=1, violation='filing_unread')
        self.file(status=1, violation='permission_required')
        self.assertEqual(self.issues(), [])
        self.set_github(private=True)
        self.file()
        self.assertEqual(len(self.issues()), 1)

    def test_the_owner_decides_about_their_items_and_can_name_an_issue_or_a_corrective_ticket(self):
        """O-M8, A-M6, N2, A2-M1, A-M7."""
        states = dict(T1='LATER', T2='UNPROVEN', T3='UNPROVEN', T4='UNPROVEN')
        self.left_open(**states)
        secret = 'Call it with ghp_' + 'a1B2' * 9
        self.look([self.looked('T1'), self.looked('T2', data_risk=True), *(self.looked(name, 'UNPROVEN') for name in ('T3', 'T4'))],
                  [issue('T1', what=secret), issue('T2'), issue('T3'), issue('T4')])
        self.merged('file-issues')
        done = self.file()
        self.assertEqual([(one['items'], one['waits']['code']) for one in done['waiting']], [
            (['T1'], 'credential_outgoing'), *(([name], 'owner_answer_required') for name in ('T2', 'T3', 'T4'))])
        self.assertEqual(self.issues(), [])
        self.goes('T2', 'issue')
        self.goes('T4', 'fix')
        own = self.create_issue('In the words of the owner')
        gone = self.create_issue('Another', state='closed')
        for wrong in (gone, 'https://github.com/other/app/issues/1'):
            self.ask_owner('--leftover', 'T1', '--goes', wrong, status=1, violation='leftover_issue')
        self.goes('T1', own)
        self.goes('T3', "the owner's list of checks")
        self.file()
        self.assertEqual({name: found['end'] and found['end']['kind'] for name, found in self.leftovers().items()},
                         dict(T1='issue', T2='issue', T3='kept', T4=None))
        self.assertEqual(len(self.issues()), 3)
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        self.cli('leftover', 'end', self.record, 'T4', '--ticket', self.ticket, status=1, violation='leftover_ticket')

    def test_a_run_that_ends_without_the_merge_files_first_and_says_so(self):
        """A2-M5."""
        self.looked_at('T1')
        self.cli('leftover', 'file', self.record, '--check', status=1, violation='leftover_not_due')
        self.done()
        self.grant('file-issues', tickets=[self.ticket])
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        self.file(status=1, violation='not_merged')
        self.file('--unmerged')
        only, = self.issues()
        self.assertIn('not merged yet', only['body'])
        self.cli('schedule', 'release')

    def test_a_merge_of_other_content_files_nothing_by_itself(self):
        """O-M9: the owner sees the text and the difference, and confirms each issue."""
        self.looked_at('T1')
        self.done()
        self.grant('push', 'pull-request', 'file-issues', tickets=[self.ticket])
        self.open_pull_request()
        self.merge_other_content()
        self.assertEqual([one['waits']['code'] for one in self.file()['waiting']], ['owner_answer_required'])
        self.assertEqual(self.issues(), [])
        request = self.ask_owner('--leftover', 'T1', '--goes', 'issue')
        self.assertIn('What was merged differs from what was closed', request['form'])
        self.owner_says(request)
        self.file()
        self.assertEqual(len(self.issues()), 1)

    def merge_other_content(self):
        """The owner changes the branch on GitHub and merges it there."""
        self.git('checkout', '-q', '-b', 'changed', 'delivery', cwd=self.worktree)
        (self.worktree / 'summary').write_text('Another product\n')
        self.git('commit', '-qam', 'Change it', cwd=self.worktree)
        head = self.git('rev-parse', 'HEAD', cwd=self.worktree).stdout.decode().strip()
        base = self.remote('rev-parse', 'main')
        self.git('push', '-q', 'origin', 'changed:delivery', 'changed:main', cwd=self.worktree)
        self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        self.remote('update-ref', 'refs/pull/1/head', head)
        self.set_pull(1, state='closed', merged_at='2026-12-23T00:00:00Z', merge_commit=head, merged_head=head, base_sha=base)

    def test_without_a_repository_for_issues_each_text_becomes_a_tech_debt_ticket(self):
        self.looked_at('T1')
        self.done()
        self.set_github(has_issues=False)
        read = self.read()
        self.assertIsNone(read['repository'])
        self.assertIn('Tech Debt', read['next'])
        self.file(read=read['digest'], status=1, violation='no_issue_repository')
        self.request('file-issues', status=1, violation='no_issue_repository')
        note = self.note
        text = note.read_text()
        note.write_text(text + '\n- Work Type: Tech Debt\n\n' + read['issues'][0]['body'])
        self.cli('leftover', 'end', self.record, 'T1', '--ticket', self.ticket)
        self.assertEqual(self.leftovers()['T1']['end'], dict(kind='ticket', at=self.ticket))
