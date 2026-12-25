"""The owner's delegate answers what a delivery asks its owner: reviews, leftovers and renewed budgets (ADR-053)."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from support.checked import CheckedFixture, finding, item, ref
from support.cli import FACTORY
from support.delegation import NAME, Delegating, choices
from support.looks import LookFixture, issue
from support.reset import ResetFixture
from support.vault import ADR

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli import _permissions
from factorylib.core import Failure

BY = "The owner's delegate"


class ReviewAnswerTest(Delegating, CheckedFixture):
    def answered(self, request, **expected):
        self.pick(request['form'])
        return self.cli('review', 'answer-apply', self.record, '--request', request['request'], **expected)

    def question(self, *found):
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES', found_a=list(found))
        self.rule(path, [item(f'T{number}', 'OWNER', ref(a, row['id']), data_risk=row['data_risk']) for number, row in enumerate(found, 1)])
        return path

    def test_the_checker_reads_that_a_delegate_answered_and_risky_items_wait_for_the_owner(self):
        self.name_delegate('items', 'leftovers')
        path = self.question(finding(), finding('F2', data_risk=True))
        risky = self.ask_item(path, 'T2')
        self.assertIn('answer this: data-risk', risky['no_delegate'])
        self.assertEqual(set(choices(risky['form'])), {'deny', 'approve'})
        request = self.ask_item(path, 'T1')
        self.assertIn("An answer of the owner's delegate approves no new account", request['form'])
        self.assertEqual(self.cli('review', 'answer-form', self.ticket, '--request', request['request'])['form'], request['form'])
        event = self.answered(request)
        self.assertEqual(event['approval']['delegate'], dict(name=NAME, delegation=1))
        self.take_back()
        self.assertEqual(self.cli('review', 'answer-apply', self.record, '--request', request['request']), event)
        self.owner_says(self.ask_item(path, 'T2'))
        checker = self.prepare_lane(path, 'checker')
        text = (Path(checker['dispatch']).parent / 'owner-answers.md').read_text()
        self.assertEqual(text.count("Given by the owner's delegate."), 1)
        self.assertNotIn(NAME, text)
        # Nobody can turn an answer of the owner into one of a delegate, or the other way round.
        ledger = self.reviews.delivery / 'owner-answers/event-000001.json'
        ledger.chmod(0o600)
        ledger.write_text(json.dumps(dict(event, approval=dict(event['approval'], delegate=dict(name='Alex', delegation=1)))))
        self.ask_item(path, 'T1', status=1, violation='invalid_answers')

    def test_a_delegate_grants_a_few_rounds_while_the_delegation_lasts(self):
        """O-L3."""
        self.name_delegate('review-rounds')
        for number in range(1, 6):
            path = self.rejected(f'r{number}')
        self.assertIn('Only the owner grants more than 5', self.ask_owner(path, '--rounds', '6')['no_delegate'])
        for change in (self.take_back, self.end_now):
            request = self.ask_owner(path, '--rounds', '1')
            change()
            self.answered(request, status=1, violation='delegation_ended')
            self.assertEqual(self.next()['action'], 'limit')
            self.name_delegate('review-rounds')
        self.assertEqual(self.answered(self.ask_owner(path, '--rounds', '5'))['rounds'], 5)
        self.assertEqual(self.next()['action'], 'correct')

    def test_a_decision_by_the_permission_of_a_delegate_says_so(self):
        """A-M2: `decide` answers items, so a delegate who may not answer them cannot grant it."""
        note = self.worktree / 'docs/ADR-001-zero.md'
        note.parent.mkdir()
        note.write_text(ADR)
        path = self.question(finding())
        self.name_delegate('ticket-permissions')
        self.assertIn('ticket-permissions, items', self.request('decide', tickets=[self.ticket])['no_delegate'])
        self.name_delegate('ticket-permissions', 'items')
        request = self.request('decide', tickets=[self.ticket])
        self.pick(request['form'])
        self.apply(request)
        with self.as_owner():
            self.call('decision', 'record', self.record, '--question', 'Show zero?', '--adr', 'docs/ADR-001-zero.md')
            self.call('review', 'answer-decide', self.record, path, '--item', 'T1', '--decision', '1')
        checker = self.prepare_lane(path, 'checker')
        self.assertIn("with the permission of the owner's delegate", (Path(checker['dispatch']).parent / 'owner-answers.md').read_text())

    def test_an_item_that_the_owner_answered_is_asked_of_them_again(self):
        """O-L1: neither the delegate nor a decision by their permission replaces the owner's own answer."""
        note = self.worktree / 'docs/ADR-001-zero.md'
        note.parent.mkdir()
        note.write_text(ADR)
        path = self.question(finding())
        self.owner_says(self.ask_item(path, 'T1'))
        self.rule(path, [item('T1', 'BLOCK')])
        newer = self.round_of_tests('second', role='fixer')
        a, _ = self.both(newer, a='REQUEST_CHANGES')
        self.rule(newer, [item('T1', 'OWNER', ref(a))])
        self.name_delegate('ticket-permissions', 'items')
        self.assertIn('The owner answered this themselves', self.ask_item(newer, 'T1')['no_delegate'])
        request = self.request('decide', tickets=[self.ticket])
        self.pick(request['form'])
        self.apply(request)
        with self.as_owner():
            self.call('decision', 'record', self.record, '--question', 'Show zero?', '--adr', 'docs/ADR-001-zero.md')
            self.call('review', 'answer-decide', self.record, newer, '--item', 'T1', '--decision', '1', status=1, violation='owner_answer_required')
        self.owner_says(self.ask_item(newer, 'T1'))

    def test_a_project_that_cannot_be_found_keeps_only_the_extra_choice_away(self):
        """O-L10."""
        self.name_delegate('items')
        path = self.question(finding())
        theirs, own = self.ask_item(path, 'T1'), self.ask_item(path, 'T1')
        note = self.note.rename(self.base / 'away.md')
        self.answered(theirs, status=1)
        alone = self.ask_item(path, 'T1')
        self.assertTrue(alone['no_delegate'])
        self.owner_says(own)  # Their own answer never rests on where the project is.
        note.rename(self.note)


    def test_a_delegate_of_another_project_answers_nothing_of_this_delivery(self):
        """A-M3: the note can move, and the delivery stays with the project it was started in."""
        path = self.question(finding())
        self.name_delegate('items')
        asked = self.ask_item(path, 'T1')
        vault = self.root / 'obsidian-vault/tickets-system'
        (vault / 'demo').rename(vault / 'other')
        for note in (vault / 'other').rglob('*.md'):
            note.write_text(note.read_text().replace('tickets-system/demo/', 'tickets-system/other/'))
        self.answered(asked, status=1, violation='project_changed')
        self.project = 'other'
        self.name_delegate('items', 'ticket-permissions')
        self.assertIn('started in the project demo', self.ask_item(path, 'T1')['no_delegate'])
        request = self.cli('permission', 'request', 'other', '--ticket', self.ticket, '--grant', 'decide')
        self.pick(request['form'])
        self.cli('permission', 'apply', 'other', '--request', request['request'])
        with self.as_owner():
            self.call('permission', 'check', 'decide', self.record, status=1, violation='project_changed')
        # The note goes back while the answer is being given: what counts is the project that gave it.
        opened, read = layout('open', str(self.record)), _permissions.answer

        def moved(*args, **options):
            found = read(*args, **options)
            (vault / 'other').rename(vault / 'demo')
            return found
        with patch.object(_permissions, 'answer', moved), self.assertRaises(Failure) as caught:
            _permissions.pinned(opened, 'decide')
        self.assertEqual(caught.exception.code, 'project_changed')


class LeftoverAnswerTest(Delegating, LookFixture):
    def test_the_delegate_says_where_an_open_problem_goes(self):
        self.name_delegate('leftovers')
        self.left_open(T1='UNPROVEN', T2='UNPROVEN')
        self.look([self.looked('T1', 'UNPROVEN'), self.looked('T2', 'UNPROVEN', data_risk=True)], [issue('T1'), issue('T2')])
        self.merged()
        risky = self.ask_owner('--leftover', 'T2', '--goes', 'issue')
        self.assertIn('data-risk', risky['no_delegate'])
        request = self.ask_owner('--leftover', 'T1', '--goes', 'issue')
        self.pick(request['form'])
        self.cli('review', 'answer-apply', self.record, '--request', request['request'])
        found = self.leftovers()
        self.assertEqual((found['T1']['answered_by'], 'answered_by' in found['T2']), (BY, False))
        self.owner_says(self.ask_owner('--leftover', 'T2', '--goes', 'issue'))
        self.assertEqual([one['allowed_by'] for one in self.read()['issues']], ["the owner's delegate", 'owner'])
        self.file()
        self.assertEqual(len(self.issues()), 2)
        self.assertNotIn(NAME, json.dumps(self.issues()))

    def test_the_owners_own_word_for_an_open_problem_stays(self):
        """O-L1: a delegate cannot turn their "fix" into an issue."""
        self.name_delegate('leftovers')
        self.left_open(T1='UNPROVEN')
        self.look([self.looked('T1', 'UNPROVEN')], [issue('T1')])
        self.merged()
        self.owner_says(self.ask_owner('--leftover', 'T1', '--goes', 'fix'))
        request = self.ask_owner('--leftover', 'T1', '--goes', 'issue')
        self.assertIn('The owner answered this themselves', request['no_delegate'])
        self.assertEqual(set(choices(request['form'])), {'deny', 'approve'})
        self.owner_says(request)
        self.assertEqual(self.leftovers()['T1']['goes'], 'issue')

    def test_closing_without_the_last_look_stays_with_the_owner(self):
        self.name_delegate('leftovers', 'items', 'data-risk', 'budgets', 'review-rounds')
        self.left_open(T1='LATER')
        self.link = Path(self.open_look()['round'])
        self.exhaust_checker(self.link)
        request = self.ask_owner('--without-last-look')
        self.assertIn('Only the owner closes', request['no_delegate'])
        self.assertEqual(set(choices(request['form'])), {'deny', 'approve'})


class BudgetTest(Delegating, ResetFixture):
    def test_the_delegate_renews_a_budget_and_its_record_says_so(self):
        self.name_delegate('items')
        self.request()
        self.assertEqual(set(choices(self.form)), {'deny', 'approve'})
        self.name_delegate('budgets')
        self.request()
        self.pick(self.form)
        self.take_back()
        self.cli(*self.apply, status=1, violation='delegation_ended')
        self.assertTrue(self.objective()['retry']['exhausted'])
        self.name_delegate('budgets')
        self.request()
        self.pick(self.form)
        event = self.cli(*self.apply)
        self.assertEqual(event['approval']['delegate'], dict(name=NAME, delegation=4))
        self.assertEqual({name: self.cli(*self.apply)[name] for name in ('sequence', 'approval')}, {name: event[name] for name in ('sequence', 'approval')})
        self.assertEqual(self.objective()['resetAction'], 'resume_authorized')
        record = max((self.directory / 'retries/counts').glob('record-*.md')).read_text()
        self.assertIn("# Retry round approved by the owner's delegate", record)
        self.assertNotIn('Owner-approved', record)
