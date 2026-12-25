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


class FilingTest(LookFixture):
    def looked_at(self, *names, issues=None, **serious):
        """A ticket whose last look leaves problems for later."""
        self.left_open(**{name: 'LATER' for name in names})
        self.look([self.looked(name) for name in names], issues or [issue(name) for name in names])

    def ends(self):
        return {name: found['end'] and found['end']['at'].rpartition('/')[2] for name, found in self.leftovers().items()}

    def test_the_issues_are_filed_once_with_the_text_that_was_read(self):
        """O-M6, A2-M3, A-M4: what an issue does not hold is read again before it is filed, and never with the group again."""
        self.looked_at('T1', 'T2', 'T3', issues=[issue('T1', 'T2'), issue('T3')])
        self.merged('file-issues')
        read = self.read()
        self.assertEqual((read['repository'], [entry['items'] for entry in read['issues']]),
                         (dict(repository='github.com/acme/app', public=True), [['T1', 'T2'], ['T3']]))
        self.file(read='0' * 64, status=1, violation='filing_unread')
        self.assertEqual(self.issues(), [])
        self.cli('schedule', 'release', status=1, violation='leftovers_open')
        group = read['issues'][0]['body']
        lost = group[group.index('### Item T2'):group.index('The review saw this')]
        self.set_github(without=lost)
        self.file(read=read['digest'], status=1, violation='filing_stale')
        self.assertEqual([one['body'] for one in self.issues()], [group.replace(lost, '')])
        self.assertEqual(self.ends(), dict(T1='1', T2=None, T3=None))
        self.file(read=read['digest'], status=1, violation='filing_unread')
        rest = self.read()
        self.assertNotIn('### Item T1', rest['issues'][0]['body'])
        self.file(read=rest['digest'])
        self.assertEqual([one['body'] for one in self.issues()[1:]], [entry['body'] for entry in rest['issues']])
        self.assertEqual(self.ends(), dict(T1='1', T2='2', T3='3'))
        self.file()
        self.assertEqual(len(self.issues()), 3)
        self.cli('schedule', 'release')

    def test_there_is_one_way_to_file(self):
        """A-M3: also before the last look. An issue with the item's marker and another text is never doubled."""
        self.left_open(T1='LATER')
        for command in (['text'], ['find'], ['end', '--issue', 'https://github.com/acme/app/issues/1'], ['end', '--with-owner']):
            done = self.refused('leftover', command[0], str(self.record), 'T1', *command[1:])
            self.assertEqual(done['violations'][0]['code'], 'leftover_filed')
            self.assertIn('leftover look', done['violations'][0]['message'])
        self.look([self.looked('T1')], [issue('T1')])
        self.merged('file-issues')
        url = self.create_issue('Edited by somebody ' + self.read()['issues'][0]['body'].split('### ')[1].splitlines()[-3])
        self.assertIn('factory-leftover', self.issues()[0]['body'])
        self.file(status=1, violation='leftover_issue')
        self.file('--send-again', status=1, violation='leftover_issue')
        self.assertEqual(len(self.issues()), 1)
        self.goes('T1', url)
        self.assertEqual(self.leftovers()['T1']['end'], dict(kind='issue', at=url))
        self.cli('schedule', 'release')

    def test_the_owner_can_want_it_fixed_after_the_ticket_is_done(self):
        """A-M1, A-M6: a corrective ticket is then the end, and the ticket is handed over."""
        self.left_open(T1='UNPROVEN')
        self.look([self.looked('T1', 'UNPROVEN')], [issue('T1')])
        marker = self.leftovers()['T1']['marker']
        self.end_by_ticket(self.another_ticket(marker), status=1, violation='leftover_filed')  # Not before the closure.
        self.close_looked()
        self.transition('Done', '--manifest', self.reviews.root / 'closure.json')
        self.goes('T1', 'fix')
        self.hand_over(status=1)
        for status in ('Done', 'Cancelled'):
            self.end_by_ticket(self.another_ticket(marker, status), status=1, violation='leftover_ticket')
        self.end_by_ticket(self.another_ticket(marker))
        self.hand_over()
        self.cli('schedule', 'release')

    def end_by_ticket(self, ticket, **expected):
        return self.cli('leftover', 'end', self.record, 'T1', '--ticket', ticket, **expected)

    def test_an_answer_that_comes_after_the_issue_changes_nothing_and_says_so(self):
        """R2-M1: the owner was asked, the issue was filed, and then they approved."""
        self.looked_at('T1')
        self.merged('file-issues')
        request = self.ask_owner('--leftover', 'T1', '--goes', 'fix')
        self.file()
        self.owner_says(request, status=1, violation='leftover_ended')
        self.assertIsNone(self.leftovers()['T1']['goes'])
        self.cli('schedule', 'release')

    def test_the_commit_an_issue_names_as_reviewed_exists(self):
        """A review of files that no commit held names their digest."""
        head = self.git('rev-parse', 'HEAD', cwd=self.worktree).stdout.decode().strip()
        for revision, named in ((head, head), ('a' * 64, None), ('b' * 40, None)):
            self.assertEqual(_filing._reviewed(self.worktree, dict(revision='later', rounds=[dict(revision=revision), {}])), named)

    def test_a_repository_that_becomes_public_during_the_search_gets_nothing(self):
        """A-M5."""
        self.looked_at('T1')
        self.set_github(private=True)
        self.merged('file-issues')
        publish = 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["private"]=False;json.dump(s,open(p,"w"))'
        self.set_github(during=dict(request='issues?', run=[sys.executable, '-c', publish, str(self.hub / 'github.json')]))
        self.file(status=1, violation='filing_stale')
        self.file(status=1, violation='permission_required')
        self.assertEqual(self.issues(), [])

    def test_a_permission_has_one_answer_for_a_ticket(self):
        """A-L3: its product can be in another repository than the planning."""
        self.looked_at('T1')
        self.done()
        origin = self.git('remote', 'get-url', 'origin').stdout.decode().strip()
        self.git('config', 'extensions.worktreeConfig', 'true')
        self.git('config', '--unset', 'remote.origin.url')
        self.git('config', '--worktree', 'remote.origin.url', origin, cwd=self.worktree)
        self.grant('file-issues', tickets=[self.ticket])
        self.assertEqual([self.allowed('file-issues', *target)['answer'] for target in ((self.record,), ('demo', self.ticket), ())],
                         ['allowed', 'allowed', 'ask'])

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
        request = self.ask_owner('--leftover', 'T2', '--goes', 'issue')
        self.assertIn('github.com/acme/app, which is public', request['form'])
        self.owner_says(request)
        self.goes('T4', 'fix')
        own = self.create_issue('In the words of the owner')
        gone = self.create_issue('Another', state='closed')
        for wrong in (gone, 'https://github.com/other/app/issues/1'):
            self.ask_owner('--leftover', 'T1', '--goes', wrong, status=1, violation='leftover_issue')
        # An answer is accepted only where it can hold: this text is never published, and the merge fixed nothing new.
        self.assertEqual({one['items'][0]: one['waits']['next'][0].rpartition(' ')[2] for one in done['waiting']},
                         dict(T1='fix|URL', T2='issue|fix|PLACE|URL', T3='issue|fix|PLACE|URL', T4='issue|fix|PLACE|URL'))
        self.ask_owner('--leftover', 'T1', '--goes', 'issue', status=1, violation='credential_outgoing')
        self.ask_owner('--leftover', 'T1', '--goes', 'fixed: it counts zero', status=1, violation='answer_not_due')
        self.goes('T1', own)
        self.goes('T3', 'https://tracker.example/checks/3')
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
        self.assertIn('--goes issue|fix|URL|"fixed: HOW"', self.read()['issues'][0]['waits']['next'][0])
        request = self.ask_owner('--leftover', 'T1', '--goes', 'issue')
        self.assertIn('What was merged differs from what was closed', request['form'])
        self.owner_says(request)
        self.file()
        self.assertEqual(len(self.issues()), 1)

    def test_an_item_that_the_owners_merge_fixed_needs_no_issue(self):
        """O-M1: they say so in their words, about that merge."""
        self.looked_at('T1')
        self.done()
        self.grant('push', 'pull-request', 'file-issues', tickets=[self.ticket])
        self.open_pull_request()
        self.ask_owner('--leftover', 'T1', '--goes', 'fixed: I count zero now', status=1, violation='answer_not_due')
        self.merge_other_content()
        self.ask_owner('--leftover', 'T1', '--goes', 'fixed:', status=1, violation='invalid_answer')
        request = self.ask_owner('--leftover', 'T1', '--goes', 'fixed: I count zero now')
        self.assertIn('What was merged differs from what was closed', request['form'])
        self.owner_says(request)
        merge = self.github()['pulls'][0]['merge_commit']
        self.assertEqual(self.leftovers()['T1']['end'], dict(kind='fixed', at=f'fixed: I count zero now ({merge})'))
        self.file()
        self.assertEqual(self.issues(), [])
        self.cli('schedule', 'release')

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
        text = read['issues'][0]['body']
        for wrong in (self.ticket, self.another_ticket(text, 'Done')):
            self.end_by_ticket(wrong, status=1, violation='leftover_ticket')
        ticket = self.another_ticket(text)
        self.end_by_ticket(ticket)
        self.assertEqual(self.leftovers()['T1']['end'], dict(kind='ticket', at=ticket))
