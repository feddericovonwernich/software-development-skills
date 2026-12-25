"""TicketDelivery's transfer and legacy attestation rules (delivery/ticket/model/transfer.py),
asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import SETTLED, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class TransferTest(unittest.TestCase):
    def test_writer_classification(self):
        for runtime, session, obstructed in (('working', None, True), ('blocked', None, True), ('unknown', 's', True), ('unknown', None, False),
                                             ('idle', 's', False), ('missing', 's', False)):
            self.assertEqual(model.obstructed(runtime, session), obstructed, (runtime, session))
        for state, runtime, options, standing in (
                ('legacy', 'idle', dict(never_launched=True), 'not_launched'), ('active', 'idle', dict(never_launched=True), 'held'),
                ('released', 'working', {}, 'held'), ('retired', 'idle', {}, 'retired'), ('active', 'idle', {}, 'held'),
                ('legacy', 'idle', {}, 'observed_inactive'), ('legacy', 'missing', {}, 'legacy_unknown'),
                ('legacy', 'unknown', {}, 'legacy_unknown'), ('legacy', 'interrupted', {}, 'held'),
                # The bound process must agree with what the runtime shows.
                ('legacy', 'idle', dict(instance='live'), 'observed_inactive'), ('legacy', 'missing', dict(instance='live'), 'held'),
                ('legacy', 'missing', dict(instance='gone'), 'observed_inactive'), ('legacy', 'idle', dict(instance='gone'), 'held'),
                ('legacy', 'unknown', dict(instance='gone'), 'held'), ('released', 'missing', dict(instance='different_boot'), 'released')):
            with self.subTest(state=state, runtime=runtime, options=options):
                self.assertEqual(model.classify_writer(state, runtime, None, SETTLED, **options), standing)
        for state, approved, closed in (('released', set(), True), ('legacy_unknown', {'d'}, True), ('legacy_unknown', set(), False),
                                        ('held', {'d'}, False)):
            self.assertEqual(model.writers_closed({'d': state}, approved), closed)

    def test_transfer(self):
        refuses(self, 'execution_held', model.require_blocked_handoff, dict(handoff=dict(outcome_status='COMPLETE')), never)
        refuses(self, 'execution_held', model.require_blocked_handoff, dict(handoff=dict(outcome_status='BLOCKED')),
                lambda: [1])
        delivery = dict(report_status='BLOCKED', violations=[], pending_retries=[], workers=[dict(publication='accepted')])
        model.require_transferable_delivery(delivery)
        for wrong in (dict(report_status='COMPLETE'), dict(violations=['v']), dict(pending_retries=['r']), dict(workers=[dict(publication='missing')])):
            with self.subTest(wrong=wrong):
                refuses(self, 'execution_held', model.require_transferable_delivery, dict(delivery, **wrong))
        self.assertEqual(model.transfer_action({'a': 'held', 'b': 'legacy_unknown'}), 'hold')
        self.assertEqual(model.transfer_action({'b': 'legacy_unknown'}), 'request_legacy')
        self.assertEqual(model.transfer_action({'b': 'retired'}), 'proceed')
        for attempt, entry in ((1, 'a'), (2, 'b')):
            self.assertEqual(model.handoff_entry(['a', 'b'], attempt), entry)
            self.assertEqual(model.owner_entry(['a', 'b'], attempt), entry)
        for history, attempt in ((['a'], 0), (['a'], 2)):
            refuses(self, 'execution_held', model.handoff_entry, history, attempt)
            refuses(self, 'execution_held', model.owner_entry, history, attempt)
        refuses(self, 'execution_held', model.owner_entry, ['a', 'b', 'c'], 1)

    def test_legacy_attestation(self):
        model.require_historical_closure(dict(settlement='s'), {})
        model.require_historical_closure(dict(outcome='o'), dict(orchestrator='x'))
        model.require_historical_closure(dict(outcome='o', receipt='r'), {})
        for digests, fields in ((dict(outcome='o'), {}), ({}, dict(orchestrator='x')), (dict(receipt='r'), {})):
            refuses(self, 'legacy_invalid', model.require_historical_closure, digests, fields)
        decision = dict(action='request_legacy', writers={'a': 'legacy_unknown', 'b': 'retired'})
        self.assertEqual(model.legacy_writers(decision), ['a'])
        refuses(self, 'legacy_held', model.legacy_writers, dict(decision, action='hold'))
        opened = dict(factory_run='/j', planning_root='/p')
        model.require_scheduled_delivery(opened, dict(factory_run='/j'), '/p')
        for factory, root in (('/k', '/p'), ('/j', '/q')):
            refuses(self, 'legacy_invalid', model.require_scheduled_delivery, opened, dict(factory_run=factory), root)
        refuses(self, 'legacy_stale', model.require_unchanged_request, dict(a=1), dict(a=2))

    def test_the_owner_session_is_the_scheduling_owners(self):
        header = dict(type='session', cwd='/p', id='s')
        model.check_session_header(header, '/p', 'id', 's')
        model.check_session_header(header, '/p', 'path', '/sessions/s')
        for wrong in (None, dict(header, type='message'), dict(header, cwd='/q'), dict(header, id='')):
            with self.subTest(header=wrong):
                refuses(self, 'reset_held', model.check_session_header, wrong, '/p', 'path', '/sessions/s')
        refuses(self, 'reset_held', model.check_session_header, header, '/p', 'id', 't')

    def test_every_returned_page_is_asked_once_and_in_order(self):
        first, second = dict(question='key 1', multiSelect=False), dict(question='key 2', multiSelect=True)

        def asked(*asks, **entry):
            model.require_returned_asks([(b'', None), (b'', dict(asks=[('c', ask) for ask in asks], **entry))], 'key', [first, second])
        asked(first, second)
        asked(dict(question='key 1'), dict(question='Something else'), second)  # A harness may leave a single choice unsaid.
        asked(asked=[first, second])
        refuses(self, 'approval_required', asked, first)
        for asks in ((second, first), (first, second, second), (first, dict(second, question='key 2, edited')), (first, 'key 2')):
            with self.subTest(asks=asks):
                refuses(self, 'reset_held', asked, *asks)

    def test_owner_approval(self):
        # Entries as a harness adapter reads them (runtime.approval_entries); tests/runtime reads real shapes.
        form, field, label = '<form/>', 'legacy_inactive', 'Confirm'
        call = dict(asks=[('c', form)], results=[])
        answer = dict(asks=[], results=[dict(call='c', ok=True, answers=[(field, label)], confirmed={field})])
        approval = model.owner_approval([(b'1\n', call), (b'2\n', answer)], form, field=field, label=label, session='/s')
        self.assertEqual((approval['call'], approval['session']), ('c', '/s'))
        other = dict(call='other', ok=False, answers=[], confirmed=set())
        by_form = dict(asks=[], results=[other, dict(call='c', ok=True, answers=[(form, label)], confirmed={form})])
        self.assertEqual(model.owner_approval([(b'1', call), (b'2', by_form)], form, field=field, label=label,
                                              session='/s')['call'], 'c')
        for result in (dict(answers=[(field, 'Keep')]), dict(ok=False), dict(confirmed=set()),
                       dict(answers=[('other', label)], confirmed={'other'}), dict(answers=[(field, label)] * 2)):
            denied = dict(asks=[], results=[dict(answer['results'][0], **result)])
            refuses(self, 'reset_denied', model.owner_approval, [(b'1', call), (b'2', denied)], form, field=field,
                    label=label, session='/s')
        refuses(self, 'approval_required', model.owner_approval, [(b'1', call)], form, field=field, label=label,
                session='/s')
        refuses(self, 'approval_required', model.owner_approval, [(b'2', answer)], form, field=field, label=label,
                session='/s')
        refuses(self, 'reset_held', model.owner_approval, [(b'1', call), (b'1', call)], form, field=field, label=label,
                session='/s')
        refuses(self, 'reset_held', model.owner_approval, [(b'1', call), (b'2', answer), (b'3', answer)], form,
                field=field, label=label, session='/s')
        refuses(self, 'reset_held', model.owner_approval, [(b'x', None)], form, field=field, label=label, session='/s')

if __name__ == '__main__':
    unittest.main()
