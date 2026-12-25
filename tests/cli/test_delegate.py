"""The owner names a delegate, whose answers to permissions and intakes then count and are recorded as theirs (ADR-053)."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from support import transcripts
from support.cli import FACTORY
from support.delegation import NAME, Delegating, choices
from support.permissions import CHECK, PermissionsFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import _confirm
from factorylib.core import Failure

SESSION = '11111111-2222-4333-8444-555555555555'
MINE = "I am Robin, the owner's delegate: "


class NamingTest(Delegating, PermissionsFixture):
    def test_the_owner_names_a_delegate_and_takes_that_back(self):
        self.assertEqual(self.cli('delegate', 'show', 'demo'), dict(delegate=None, reason='The owner has named nobody'))
        self.assertFalse(self.delegations.exists())
        request = self.ask_to_name('intakes', 'items', 'intakes', status=1, violation='invalid_delegation')
        request = self.ask_to_name('items', 'intakes')
        for part in ('Name: Robin.', 'confirm what gets built', '(7 days)', 'cannot check who picks a choice', 'value="deny" checked>Name nobody'):
            self.assertIn(part, request['form'])
        self.name_applied(request, status=1, violation='approval_required')
        self.pick(request['form'], 'deny')
        self.name_applied(request, status=1, violation='reset_denied')
        request = self.ask_to_name('items', 'intakes')
        self.assertEqual(self.cli('delegate', 'form', 'demo', '--request', request['request'])['form'], request['form'])
        self.pick(request['form'], 'approve')
        found = self.name_applied(request)
        self.assertEqual((found['delegate']['name'], found['delegate']['answers']), (NAME, ['intakes', 'items']))
        self.assertEqual(self.name_applied(request), found)
        self.assertEqual(self.take_back()['delegate'], None)
        self.assertIsNone(self.name_applied(request)['delegate'])  # A repeat reports its event and brings nothing back.
        self.assertIn('Withdrawn: The owner is back', self.cli('delegate', 'show', 'demo')['reason'])

    def test_an_old_naming_form_undoes_no_later_choice_of_the_owner(self):
        """A-M1, O-M1."""
        waiting = self.ask_to_name('items')
        self.pick(waiting['form'], 'approve')
        self.take_back()  # Nobody is named yet, and it still counts.
        self.name_applied(waiting, status=1, violation='delegation_stale')
        old = self.ask_to_name('items', 'ticket-permissions')
        self.pick(old['form'], 'approve')
        self.name_delegate('intakes', name='Alex')
        self.name_applied(old, status=1, violation='delegation_stale')
        self.assertEqual(self.cli('delegate', 'show', 'demo')['delegate']['name'], 'Alex')
        replacing = self.ask_to_name('items')
        self.assertIn('It replaces Alex', replacing['form'])
        self.pick(replacing['form'], 'approve')
        self.name_applied(replacing)
        self.assertEqual(self.cli('delegate', 'form', 'demo', '--request', replacing['request'])['form'], replacing['form'])

    def test_only_the_owner_and_the_coordinator_name_a_delegate(self):
        self.name_delegate('intakes', 'items')
        request = self.ask_to_name('items', 'budgets', name='Alex')
        self.assertEqual(set(choices(request['form'])), {'deny', 'approve'})
        self.pick(request['form'], 'delegate', label=MINE + 'I am the owner, and I name this delegate')
        self.name_applied(request, status=1, violation='reset_denied')
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='worker'):
            self.ask_to_name('items', status=1, violation='schedule_identity')
            self.name_applied(request, status=1, violation='schedule_identity')
        for name in ('owner', 'dem-factory', 'dem-t-001-owner-1', '<b>'):
            self.ask_to_name('items', name=name, status=1, violation='invalid_delegation')
        for days in (0, 31):
            self.ask_to_name('items', days=days, status=1, violation='invalid_delegation')

    def test_a_damaged_ledger_or_request_names_nobody_and_never_stops_the_owner(self):
        request = self.ask_to_name('ticket-permissions')
        path = self.delegations / 'requests' / f"{request['request']}.json"
        path.chmod(0o600)
        path.write_bytes(path.read_bytes() + b' ')
        self.name_applied(request, status=1, violation='delegation_request')
        self.name_applied(dict(request='f' * 64), status=1, violation='delegation_request')
        self.name_delegate('ticket-permissions')
        asked = self.request('commit', tickets=[self.ticket])
        (self.delegations / 'event-000001.json').rename(self.delegations / 'event-000002.json')
        self.cli('delegate', 'show', 'demo', status=1, violation='invalid_delegations')
        self.pick(asked['form'])
        self.apply(asked, status=1, violation='invalid_delegations')
        alone = self.request('commit', tickets=[self.ticket])
        self.assertIn('damaged', alone['no_delegate'])
        self.assertEqual(set(choices(alone['form'])), {'deny', 'approve'})
        self.reply(alone['form'])
        self.apply(alone)
        self.assertEqual(self.verdict('commit', ticket=self.ticket), 'allowed')


class PermissionAnswerTest(Delegating, PermissionsFixture):
    def grant_by_delegate(self, *names, **options):
        request = self.request(*names, tickets=[self.ticket], **options)
        self.pick(request['form'])
        return request

    def test_the_delegate_allows_something_for_a_ticket(self):
        self.name_delegate('ticket-permissions')
        request = self.grant_by_delegate('commit', 'next-ticket')
        self.assertEqual(choices(request['form'])['delegate'], MINE + 'Approve these permissions')
        self.assertIn('Always with the owner:', request['form'])
        self.assertEqual(self.cli('permission', 'form', 'demo', '--request', request['request'])['form'], request['form'])
        applied = self.apply(request)
        self.assertEqual(applied['answered_by'], "The owner's delegate Robin")
        found = self.allowed('commit', ticket=self.ticket)
        self.assertEqual((found['answer'], found['approval']['delegate']), ('allowed', dict(name=NAME, delegation=1)))
        self.assertIn("The owner's delegate Robin allowed it", found['reason'])
        self.take_back()  # What was answered before stays.
        self.assertEqual(self.verdict('commit', ticket=self.ticket), 'allowed')
        self.assertEqual(self.apply(request), applied)

    def test_an_answer_that_the_delegation_does_not_cover_when_it_is_recorded_is_none(self):
        self.name_delegate('ticket-permissions')
        for change in (self.take_back, self.end_now, lambda: self.name_delegate('ticket-permissions')):
            with self.subTest(change=change):
                request = self.grant_by_delegate('commit')
                change()
                self.apply(request, status=1, violation='delegation_ended')
                self.assertEqual(self.verdict('commit', ticket=self.ticket), 'ask')
                self.name_delegate('ticket-permissions')
        request = self.request('commit', tickets=[self.ticket])
        self.take_back()
        self.reply(request['form'])  # The owner's own choice on that same form counts.
        self.assertNotIn('answered_by', self.apply(request))

    def test_a_choice_that_the_form_never_offered_is_no_answer(self):
        before = self.request('commit', tickets=[self.ticket])
        self.name_delegate('intakes')
        without = self.request('commit', tickets=[self.ticket])
        self.assertIn('did not let Robin answer this: ticket-permissions', without['no_delegate'])
        for request in (before, without):
            self.assertEqual(set(choices(request['form'])), {'deny', 'approve'})
            self.pick(request['form'], label=MINE + 'Approve these permissions')
            self.apply(request, status=1, violation='reset_denied')
        self.name_delegate('ticket-permissions')
        for value, label in (('approve', MINE + 'Approve these permissions'), ('delegate', 'Approve these permissions'),
                             ('delegate', 'I am Robin, yes')):
            request = self.request('commit', tickets=[self.ticket])
            self.pick(request['form'], value, label=label)
            self.apply(request, status=1, violation='reset_denied')
        request = self.request('commit', tickets=[self.ticket])
        transcripts.write(self.session, [transcripts.omp_chat(choices(request['form'])['delegate'])])
        self.apply(request, status=1, violation='approval_required')

    def test_some_permissions_stay_with_the_owner(self):
        """A-M2, O-M2, A-L5."""
        self.name_delegate('ticket-permissions')
        for names, options in ((['push'], {}), (['decide'], dict(tickets=[self.ticket])), (['merge'], dict(tickets=[self.ticket]))):
            request = self.request(*names, **options)
            self.assertEqual(set(choices(request['form'])), {'deny', 'approve'})
            self.assertTrue(request['no_delegate'])
        self.grant('push', 'merge', 'commit')
        self.apply(self.grant_by_delegate('merge', checks=[CHECK, 'CI/more']))
        self.assertIn('Only the owner says which checks', self.request('merge', tickets=[self.ticket], checks=['CI/more'])['no_delegate'])
        self.apply(self.grant_by_delegate('push'))
        self.withdraw('push', ticket=self.ticket)
        self.assertIn('push: this was taken back', self.request('push', tickets=[self.ticket])['no_delegate'])
        text = self.permissions_note.read_text()
        self.permissions_note.write_text(text.replace('"commit",', '').replace('  - commit\n', ''))
        self.assertNotEqual(self.permissions_note.read_text(), text)
        self.assertIn('commit: this was taken back', self.request('commit', tickets=[self.ticket])['no_delegate'])


class IntakeAnswerTest(Delegating, PermissionsFixture):
    def prepare(self):
        self.start()
        self.intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'
        for event in (self.root / '.git/software-factory/v1/intakes/demo').glob('event-*'):
            event.unlink()  # What the fixture confirmed.

    def standing(self):
        return self.cli('intake', 'validate', 'demo', 'DEM-R-001')['confirmation']

    def pages(self, *values):
        """A request of so many pages, on each of which this choice is picked."""
        request = self.ask_to_confirm('DEM-R-001')
        self.assertEqual(len(request['asks']), len(values))
        for ask, value in zip(request['asks'], values):
            self.pick(ask['html'], value)
        return request

    def test_the_delegate_confirms_what_gets_built(self):
        self.name_delegate('intakes')
        request = self.pages('delegate')
        self.assertIn('An answer of Robin approves no new account', request['asks'][0]['html'])
        self.assertEqual(self.cli('intake', 'confirm-form', 'demo', '--request', request['request'])['asks'], request['asks'])
        applied = self.confirm_apply(request)
        self.assertEqual(applied['answered_by'], "The owner's delegate Robin")
        self.assertIn("given by the owner's delegate", applied['evidence'])  # That line goes into a note, which can be public.
        self.assertNotIn(NAME, applied['evidence'])
        self.assertIn("The owner's delegate Robin confirmed", self.standing()['reason'])
        self.withdraw_intake()
        self.assertIn('only the owner gives it again', self.ask_to_confirm('DEM-R-001')['no_delegate'])

    def test_one_of_them_answers_all_pages_while_the_delegation_is_in_force(self):
        """A-M3: this door asks the same decision as the other one."""
        self.name_delegate('intakes')
        self.intake.write_text(self.intake.read_text().replace('Local summary', 'Local summary' + ' of every run' * 1400, 1))
        self.confirm_apply(self.pages('delegate', 'delegate', 'approve'), status=1, violation='reset_held')
        self.confirm_apply(self.pages('approve', 'delegate', 'delegate'), status=1, violation='reset_held')
        for change in (self.take_back, self.end_now, lambda: self.name_delegate('intakes')):
            request = self.ask_to_confirm('DEM-R-001')
            for ask in request['asks']:
                self.pick(ask['html'])
            change()
            self.confirm_apply(request, status=1, violation='delegation_ended')
            self.assertEqual(self.standing()['answer'], 'unconfirmed')
            self.name_delegate('intakes')

    def test_on_claude_code_the_delegates_option_is_the_one_the_factory_wrote(self):
        self.name_delegate('intakes')
        self.enterContext(patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.base / 'claude')))
        path = runtime.transcript(runtime.Reference('claude', 'id', SESSION), self.root)
        transcripts.write(path, transcripts.claude_header(SESSION, self.root))
        self.enterContext(patch.object(_confirm, '_session', return_value=path))

        def attempt(label, change=lambda ask: ask):
            made = _confirm.request(SimpleNamespace(root=self.root, slug='demo', id=['DEM-R-001'], ready=False))
            for number, ask in enumerate(made['asks']):
                ask, call = change(json.loads(json.dumps(ask))), f"{made['request'][:8]}-{number}"
                transcripts.write(path, [transcripts.claude_asked(SESSION, self.root, ask, call), transcripts.claude_answer(
                    SESSION, self.root, ask['questions'][0]['question'], label, call=call)])
            return _confirm.apply(SimpleNamespace(root=self.root, slug='demo', request=made['request']))

        def shortened(ask):
            ask['questions'][0]['options'].pop()
            return ask
        for label, change, code in ((MINE + 'Confirm this scope', shortened, 'reset_held'), ('Not yet', lambda ask: ask, 'reset_denied')):
            with self.assertRaises(Failure) as caught:
                attempt(label, change)
            self.assertEqual(caught.exception.code, code)
        self.assertEqual(attempt(MINE + 'Confirm this scope')['answered_by'], "The owner's delegate Robin")
        self.assertEqual(self.standing()['answer'], 'confirmed')
