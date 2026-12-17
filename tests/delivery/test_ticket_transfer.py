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
        classify = model.classify_writer
        self.assertTrue(model.obstructed('unknown', {'id': 's'}))
        self.assertEqual(classify('legacy', 'idle', None, SETTLED, never_launched=True), 'not_launched')
        self.assertEqual(classify('released', 'working', None, SETTLED), 'held')
        self.assertEqual(classify('retired', 'idle', None, SETTLED), 'retired')
        self.assertEqual(classify('legacy', 'idle', None, SETTLED), 'observed_inactive')
        self.assertEqual(classify('legacy', 'missing', None, SETTLED), 'legacy_unknown')
        self.assertEqual(classify('legacy', 'missing', None, SETTLED, instance='live'), 'held')
        self.assertEqual(classify('active', 'idle', None, SETTLED), 'held')
        self.assertTrue(model.writers_closed({'d': 'legacy_unknown'}, {'d'}))
        self.assertFalse(model.writers_closed({'d': 'legacy_unknown'}, set()))

    def test_transfer(self):
        refuses(self, 'execution_held', model.require_blocked_handoff, dict(handoff=dict(outcome_status='COMPLETE')), never)
        refuses(self, 'execution_held', model.require_blocked_handoff, dict(handoff=dict(outcome_status='BLOCKED')),
                lambda: [1])
        delivery = dict(report_status='BLOCKED', violations=[], pending_retries=[], workers=[dict(publication='accepted')])
        model.require_transferable_delivery(delivery)
        refuses(self, 'execution_held', model.require_transferable_delivery,
                dict(delivery, workers=[dict(publication='missing')]))
        self.assertEqual(model.transfer_action({'a': 'held', 'b': 'legacy_unknown'}), 'hold')
        self.assertEqual(model.transfer_action({'b': 'legacy_unknown'}), 'request_legacy')
        self.assertEqual(model.transfer_action({'b': 'retired'}), 'proceed')
        self.assertEqual(model.handoff_entry(['a', 'b'], 2), 'b')
        refuses(self, 'execution_held', model.handoff_entry, ['a'], 2)
        self.assertEqual(model.owner_entry(['a', 'b'], 1), 'a')
        refuses(self, 'execution_held', model.owner_entry, ['a', 'b', 'c'], 1)

    def test_legacy_attestation(self):
        model.require_historical_closure(dict(settlement='s'), {})
        model.require_historical_closure(dict(outcome='o'), dict(orchestrator='x'))
        model.require_historical_closure(dict(outcome='o', receipt='r'), {})
        refuses(self, 'legacy_invalid', model.require_historical_closure, dict(outcome='o'), {})
        decision = dict(action='request_legacy', writers={'a': 'legacy_unknown', 'b': 'retired'})
        self.assertEqual(model.legacy_writers(decision), ['a'])
        refuses(self, 'legacy_held', model.legacy_writers, dict(decision, action='hold'))
        refuses(self, 'legacy_invalid', model.require_scheduled_delivery, dict(factory_run='/j', planning_root='/p'),
                dict(factory_run='/k'), '/p')
        refuses(self, 'legacy_stale', model.require_unchanged_request, dict(a=1), dict(a=2))

    def test_owner_approval(self):
        form, field, label = '<form/>', 'legacy_inactive', 'Confirm'
        model.check_session_header(dict(type='session', cwd='/p', id='s'), '/p', 'id', 's')
        refuses(self, 'reset_held', model.check_session_header, dict(type='session', cwd='/p', id='s'), '/p', 'id', 't')
        call = dict(message=dict(role='assistant', content=[dict(type='toolCall', name='ask', id='c',
                                                                 arguments=dict(html=form))]))
        answer = dict(message=dict(role='toolResult', toolCallId='c', toolName='ask', isError=False,
                                   details=dict(answers=[dict(name=field, answer=label)]),
                                   content=[dict(type='text', text='User answers: {"legacy_inactive": "approve"}')]))
        approval = model.owner_approval([(b'1\n', call), (b'2\n', answer)], form, field=field, label=label, session='/s')
        self.assertEqual((approval['call'], approval['session']), ('c', '/s'))
        denied = dict(message=dict(answer['message'], details=dict(answers=[dict(name=field, answer='Keep')])))
        refuses(self, 'reset_denied', model.owner_approval, [(b'1', call), (b'2', denied)], form, field=field,
                label=label, session='/s')
        refuses(self, 'approval_required', model.owner_approval, [(b'1', call)], form, field=field, label=label,
                session='/s')
        refuses(self, 'reset_held', model.owner_approval, [(b'x', None)], form, field=field, label=label, session='/s')


if __name__ == '__main__':
    unittest.main()
