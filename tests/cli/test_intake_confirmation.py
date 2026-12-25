"""The owner confirms the exact text of an intake on native forms, and takes it back (ADR-046)."""
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support import transcripts
from support.cli import FACTORY
from support.permissions import PermissionsFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import _confirm, _confirmations
from factorylib.core import Failure
from factorylib.planning import intake_text

SESSION = '11111111-2222-4333-8444-555555555555'
CONFIRM = 'Confirm this scope'


class IntakeConfirmationTest(PermissionsFixture):
    def prepare(self):
        self.start()
        self.folder = self.root / 'obsidian-vault/tickets-system/demo'
        self.intake = self.folder / 'intakes/DEM-R-001-run-summary.md'
        self.original = self.intake.read_text()
        self.ledger = self.root / '.git/software-factory/v1/intakes/demo'
        for event in self.ledger.glob('event-*'):
            event.unlink()  # What the fixture confirmed.

    def standing(self, identifier='DEM-R-001'):
        return self.cli('intake', 'validate', 'demo', identifier)['confirmation']['answer']

    def test_a_confirmed_text_counts_until_it_changes_or_the_owner_takes_it_back(self):
        self.assertEqual(self.standing(), 'unconfirmed')
        request = self.ask_to_confirm('DEM-R-001')
        ask, = request['asks']
        self.assertIn('- Scope included: Local summary', ask['html'])
        self.assertNotIn('DEM-T-001', ask['html'])  # The breakdown is not the owner's to confirm.
        self.answer(request['asks'])
        applied = self.confirm_apply(request)
        self.assertEqual(self.standing(), 'confirmed')
        # The line for the note, its links and its status change nothing that counts.
        self.intake.write_text(self.original.replace('- Confirming phrase/event: "Yes, show me the local run summary and empty state."',
                                                     applied['evidence']).replace('chat 17', 'chat 18'))
        self.assertEqual(self.standing(), 'confirmed')
        self.intake.write_text(self.original.replace('Local summary', 'Local summary and receipts'))
        self.assertEqual(self.standing(), 'changed')
        request = self.ask_to_confirm('DEM-R-001')
        self.assertIn('Removed: - Scope included: Local summary\nAdded: - Scope included: Local summary and receipts', request['asks'][0]['html'])
        self.answer(request['asks'])
        self.confirm_apply(request)
        self.assertEqual(self.standing(), 'confirmed')
        self.intake.write_text(self.original)
        self.assertEqual(self.standing(), 'changed')
        self.confirm()
        self.withdraw_intake()
        self.assertEqual(self.standing(), 'withdrawn')
        self.assertEqual(self.confirm_apply(request)['sequence'], 2)  # A repeat reports its event and brings nothing back.
        self.assertEqual(self.standing(), 'withdrawn')

    def test_nothing_is_confirmed_without_the_owners_answer_to_that_request(self):
        first = self.ask_to_confirm('DEM-R-001')
        self.confirm_apply(first, status=1, violation='approval_required')
        self.answer(first['asks'], approved=False)
        self.confirm_apply(first, status=1, violation='reset_denied')
        second = self.ask_to_confirm('DEM-R-001')
        edited = dict(html=second['asks'][0]['html'].replace('Local summary', 'Local  summary'))
        self.answer([edited])
        self.confirm_apply(second, status=1, violation='reset_held')
        twice, both = self.ask_to_confirm('DEM-R-001'), self.ask_to_confirm('DEM-R-001')
        self.answer(twice['asks'] * 2)
        self.confirm_apply(twice, status=1, violation='reset_held')
        self.answer(both['asks'])  # Approved as it is, and then asked again with other words and denied.
        self.answer([dict(html=both['asks'][0]['html'].replace('Local summary', 'Local summaries'))], approved=False)
        self.confirm_apply(both, status=1, violation='reset_held')
        third = self.ask_to_confirm('DEM-R-001')
        self.confirm_apply(third, status=1, violation='approval_required')  # The answers to the second do not serve it.
        self.assertEqual(self.standing(), 'unconfirmed')
        self.confirm_apply(dict(request='a' * 64), status=1, violation='confirmation_request')
        self.cli('intake', 'withdraw', 'demo', 'DEM-R-001', '--reason', 'x', status=1, violation='confirmation_missing')

    def test_what_changes_after_the_request_needs_a_new_one(self):
        request = self.ask_to_confirm('DEM-R-001')
        self.answer(request['asks'])
        self.intake.write_text(self.original.replace('Local summary', 'Local summary and receipts'))
        self.confirm_apply(request, status=1, violation='confirmation_stale')
        self.intake.write_text(self.original.replace('chat 17', 'chat 18'))
        self.confirm_apply(request)  # What does not count does not matter here either.
        older, newer = self.ask_to_confirm('DEM-R-001'), self.ask_to_confirm('DEM-R-001')
        for made in (older, newer):
            self.answer(made['asks'])
        self.confirm_apply(newer)
        self.confirm_apply(older, status=1, violation='confirmation_stale')

    def test_one_request_covers_every_intake_that_waiting_tickets_come_from(self):
        ticket = (self.folder / 'tickets/DEM-T-001-run-summary.md').read_text()
        for number, change in ((2, ('', '')), (3, ('- Scope included: Local summary\n', '')), (4, ('', ''))):
            name = f'DEM-R-00{number}-more'
            (self.folder / f'intakes/{name}.md').write_text(self.original.replace('DEM-R-001', f'DEM-R-00{number}').replace(*change, 1))
            (self.folder / f'tickets/DEM-T-00{number}-more.md').write_text(
                ticket.replace('DEM-T-001', f'DEM-T-00{number}').replace('DEM-R-001-run-summary', name)
                .replace('status: Ready', 'status: Draft' if number == 4 else 'status: Ready'))
        (self.folder / 'tickets/DEM-T-005-more.md').write_text(
            ticket.replace('DEM-T-001', 'DEM-T-005').replace('DEM-R-001-run-summary', 'DEM-R-009-nowhere'))
        request = self.ask_to_confirm()
        self.assertEqual((request['intakes'], request['left']), (['DEM-R-001', 'DEM-R-002'], []))
        self.assertIn('DEM-T-005-more', request['lacking'])  # It holds nobody else up.
        (self.folder / 'intakes/other.md').write_text(self.original.replace('Request Intake ID: DEM-R-001', 'Request Intake ID:'))
        (self.folder / 'tickets/DEM-T-006-more.md').write_text(
            ticket.replace('DEM-T-001', 'DEM-T-006').replace('DEM-R-001-run-summary', 'other'))
        (self.folder / 'tickets/DEM-T-007-more.md').write_text('---\nstatus: [\n---\n')
        locked = self.folder / 'intakes/DEM-R-008-locked.md'
        locked.write_text(self.original.replace('DEM-R-001', 'DEM-R-008'))
        (self.folder / 'tickets/DEM-T-008-more.md').write_text(
            ticket.replace('DEM-T-001', 'DEM-T-008').replace('DEM-R-001-run-summary', 'DEM-R-008-locked'))
        locked.chmod(0)
        request = self.ask_to_confirm()
        self.assertEqual(request['intakes'], ['DEM-R-001', 'DEM-R-002'])
        self.assertLessEqual({'DEM-T-005-more', 'DEM-T-006-more', 'DEM-T-007-more', 'DEM-T-008-more'}, set(request['lacking']))
        self.assertIn('Scope included', request['lacking']['DEM-R-003'][0])
        self.answer(request['asks'])
        self.confirm_apply(request)
        self.assertEqual([self.standing(), self.standing('DEM-R-002')], ['confirmed', 'confirmed'])
        self.assertEqual(self.ask_to_confirm()['asks'], [])
        self.cli('intake', 'confirm-request', 'demo', 'DEM-R-003', status=1, violation='incomplete_scope')
        self.cli('intake', 'confirm-request', 'demo', 'DEM-R-009', status=1)
        for wrong in ((), ('DEM-R-001', '--ready'), ('DEM-R-001', 'DEM-R-001')):
            self.cli('intake', 'confirm-request', 'demo', *wrong, status=2, violation='usage')

    def test_a_request_is_shown_again_exactly_and_only_by_its_own_project(self):
        request = self.ask_to_confirm('DEM-R-001')
        shown = ('intake', 'confirm-form', 'demo', '--request')
        self.assertEqual(self.cli(*shown, request['request'])['asks'], request['asks'])
        self.cli(*shown, 'a' * 64, status=1, violation='confirmation_request')

    def test_an_answer_without_a_call_of_its_own_for_each_page_leaves_the_ledger_whole(self):
        self.intake.write_text(self.original.replace('Local summary', 'Local summary' + ' and one more receipt' * 1_500))
        request = self.ask_to_confirm('DEM-R-001')
        self.assertGreater(len(request['asks']), 1)
        for ask in request['asks']:
            transcripts.write(self.session, [transcripts.omp_ask(ask['html'], 'same')])
        transcripts.write(self.session, [transcripts.omp_answer('intake_confirmation', CONFIRM, call='same')])
        self.confirm_apply(request, status=1)
        self.assertEqual(list(self.ledger.glob('event-*')), [])
        self.intake.write_text(self.original)
        for call in ('   ', 17):  # No name either, which the ledger would refuse to read.
            request = self.ask_to_confirm('DEM-R-001')
            ask, = request['asks']
            transcripts.write(self.session, [transcripts.omp_ask(ask['html'], call), transcripts.omp_answer('intake_confirmation', CONFIRM, call=call)])
            self.confirm_apply(request, status=1, violation='confirmation_request')
            self.assertEqual(list(self.ledger.glob('event-*')), [])
        self.confirm()
        self.assertEqual(self.standing(), 'confirmed')

    def test_a_damaged_ledger_confirms_nothing(self):
        self.confirm()
        event = self.ledger / 'event-000001.json'
        event.chmod(0o600)
        event.write_text(json.dumps(dict(json.loads(event.read_text()), approvals=[])))
        self.cli('intake', 'validate', 'demo', 'DEM-R-001', status=1, violation='invalid_confirmations')
        self.cli('permission', 'check', 'next-ticket', 'demo', '--ticket', self.ticket, status=1, violation='invalid_confirmations')

    def test_a_confirmation_holds_only_the_text_of_the_request_that_was_answered(self):
        self.confirm()
        event = self.ledger / 'event-000001.json'
        changed = json.loads(event.read_text())
        self.intake.write_text(self.original.replace('Local summary', 'Local summary and receipts'))
        changed['intakes'][0]['text'] = intake_text(self.intake.read_bytes())
        event.chmod(0o600)
        event.write_text(json.dumps(changed))
        self.cli('intake', 'validate', 'demo', 'DEM-R-001', status=1, violation='invalid_confirmations')

    def test_a_note_is_still_checked_where_no_ledger_can_be_read(self):
        with patch.dict(os.environ, GIT_DIR=str(self.root / '.git')):
            found = self.cli('intake', 'validate', 'demo', 'DEM-R-001')
        self.assertEqual(found['confirmation']['answer'], 'unconfirmed')
        self.assertIn('No ledger', found['confirmation']['reason'])
        self.ledger.chmod(0o755)  # A ledger that is there and open to others is no absent one.
        self.cli('intake', 'validate', 'demo', 'DEM-R-001', status=1, violation='unsafe_store')

    def test_a_confirmation_copied_after_a_withdrawal_restores_nothing(self):
        self.confirm()
        self.withdraw_intake()
        copied = dict(json.loads((self.ledger / 'event-000001.json').read_text()), sequence=3)
        event = self.ledger / 'event-000003.json'
        event.write_text(json.dumps(copied))
        event.chmod(0o400)
        self.cli('intake', 'validate', 'demo', 'DEM-R-001', status=1, violation='invalid_confirmations')

    def test_answers_in_another_session_confirm_nothing(self):
        request = self.ask_to_confirm('DEM-R-001')
        with patch.object(self, 'session', self.session.with_name('other.jsonl')):
            self.answer(request['asks'])
        self.confirm_apply(request, status=1, violation='approval_required')
        self.answer(request['asks'])
        self.confirm_apply(request)

    def test_another_clone_has_to_ask(self):
        self.confirm()
        clone = self.base / 'clone'
        self.git('clone', '-q', self.root, clone)
        with patch.object(self, 'root', clone.resolve()):
            self.assertEqual(self.standing(), 'unconfirmed')

    def claude(self):
        """The owner's session on Claude Code, which shows plain text in pages."""
        self.enterContext(patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.base / 'claude')))
        path = runtime.transcript(runtime.Reference('claude', 'id', SESSION), self.root)
        transcripts.write(path, transcripts.claude_header(SESSION, self.root))
        self.enterContext(patch.object(_confirm, '_session', return_value=path))
        scope = '- Scope included: Local summary' + ' of every run that the operator can read' * 60
        self.intake.write_text(self.original.replace('- Scope included: Local summary', scope))
        return path

    def test_claude_code_shows_every_page_with_the_choices_the_factory_returned(self):
        path = self.claude()
        args = SimpleNamespace(root=self.root, slug='demo', id=['DEM-R-001'], ready=False)

        def attempt(change=lambda asks: asks, answered=CONFIRM):
            """Ask the pages of a new request as a coordinator would, and apply it."""
            made = _confirm.request(args)
            self.assertGreater(len(made['asks']), 2)
            for number, ask in enumerate(change([json.loads(json.dumps(ask)) for ask in made['asks']])):
                text, call = ask['questions'][0]['question'], f"{made['request'][:8]}-{number}"
                self.assertLessEqual(len(text), 1900)
                transcripts.write(path, [transcripts.claude_asked(SESSION, self.root, ask, call),
                                         transcripts.claude_answer(SESSION, self.root, text, answered, call=call)])
            return _confirm.apply(SimpleNamespace(root=self.root, slug='demo', request=made['request']))

        def options(asks, **changes):
            asks[1]['questions'][0]['options'][1].update(changes)
            return asks

        def renamed(asks):
            asks[0]['questions'][0]['header'] = 'Other'
            return asks

        def several(asks):
            asks[0]['questions'][0]['multiSelect'] = True
            return asks
        for change, code in ((lambda asks: asks[:-1], 'approval_required'), (lambda asks: [*asks, asks[0]], 'reset_held'),
                             (lambda asks: options(asks, description='Only a draft'), 'reset_held'), (several, 'reset_held'), (renamed, 'reset_held'),
                             (lambda asks: [dict(questions=asks[0]['questions'] * 2), *asks], 'reset_held')):
            with self.assertRaises(Failure) as caught:
                attempt(change)
            self.assertEqual(caught.exception.code, code)
        with self.assertRaises(Failure) as caught:
            attempt(answered='Not yet')
        self.assertEqual(caught.exception.code, 'reset_denied')
        self.assertEqual(_confirmations.events(self.root, 'demo'), [])
        self.assertEqual(attempt()['intakes'], ['DEM-R-001'])
        self.assertEqual(self.standing(), 'confirmed')


if __name__ == '__main__':
    unittest.main()
