"""The owner-approved renewal of an exhausted retry budget (`delivery/retry/reset.py`), asked with plain values."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.retry import (
    applied_reset, check_request_digest, check_request_key, check_reset_event, check_reset_fresh,
    check_reset_handoff, check_reset_scope, reset_binding, reset_event, reset_pin, reset_subject, reset_target,
    reset_text,
)

KEY = 'a' * 64


def item(disposition, attempt, **fields):
    return dict(disposition=disposition, assignment=f'fixer-{attempt}', attempt=attempt,
                objective_history=True, **fields)


class Refusal:
    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class ResetRequestTest(Refusal, unittest.TestCase):
    def test_a_request_is_named_by_its_digest(self):
        check_request_key(KEY)
        for key in (None, 'A' * 64, 'a' * 63):
            self.refused('reset_invalid', check_request_key, key)
        check_request_digest(KEY, KEY)
        failure = self.refused('reset_invalid', check_request_digest, 'b' * 64, KEY)
        self.assertEqual(str(failure), 'Retry request changed')

    def test_reason_and_plan_are_short_plain_text(self):
        self.assertEqual(reset_text('  first\nsecond \n'), 'first\nsecond')
        for body in (' ', 'x' * 601, 'tab\there'):
            self.refused('reset_invalid', reset_text, body)
        self.assertEqual(reset_text('x' * 600), 'x' * 600)

    def test_only_the_scheduled_delivery_in_its_checkout_is_reset(self):
        opened = dict(factory_run='run', planning_root='/plan')
        check_reset_scope(opened, dict(factory_run='run'), '/plan')
        self.refused('reset_held', check_reset_scope, opened, dict(factory_run='other'), '/plan')
        self.refused('reset_held', check_reset_scope, opened, dict(factory_run='run'), '/elsewhere')

    def test_the_last_journal_entry_with_a_blocked_handoff_is_reset(self):
        self.assertEqual(reset_pin([1, 2]), 2)
        self.refused('reset_held', reset_pin, [])
        self.refused('reset_held', reset_pin, None)
        check_reset_handoff(dict(handoff=dict(outcome_status='BLOCKED')))
        self.refused('reset_held', check_reset_handoff, dict(handoff=dict(outcome_status='COMPLETE')))
        self.refused('reset_held', check_reset_handoff, {})

    def test_one_exhausted_objective_is_renewed(self):
        target = dict(prerequisite='ac1', resetAvailable=True, gate='code',
                      retry=dict(round=1, totalStalls=4), attempts=[dict(assignment='fixer-4', attempt=4)])
        self.assertIs(reset_target([dict(prerequisite='ac2'), target], 'ac1'), target)
        self.refused('reset_held', reset_target, [target, target], 'ac1')
        self.refused('reset_held', reset_target, [dict(target, resetAvailable=False)], 'ac1')
        self.refused('reset_held', reset_target, [], 'ac1')
        self.assertEqual(list(reset_subject('ac1', target).items()), [
            ('prerequisite', 'ac1'), ('step', 'code'), ('assignment', 'fixer-4'), ('attempt', 4),
            ('round', 2), ('stalls', 4)])
        target['attempts'][-1]['step'] = 'final'
        self.assertEqual(reset_subject('ac1', target)['step'], 'final')

    def test_a_request_goes_stale_when_any_bound_state_changes(self):
        check_reset_fresh(dict(a=1, b=2, reason='r'), dict(a=1, b=2))
        self.refused('reset_stale', check_reset_fresh, dict(a=1), dict(a=1, b=2))


class ResetEventTest(Refusal, unittest.TestCase):
    request = dict(prerequisite='ac1', assignment='fixer-4', attempt=4, round=2, blocked_outcome_sha256='b' * 64,
                   ledger='c' * 64, delivery_root='/run', session='/s.jsonl', reason='r')
    approval = dict(session='/s.jsonl', call='call-1', result='d' * 64)

    def test_an_event_repeats_its_request_binding(self):
        event = reset_event(self.request, 9, KEY, self.approval)
        self.assertEqual(event, dict(reset_binding(self.request), disposition='reset', sequence=9,
                                     objective_history=True, request=KEY, approval=self.approval))
        self.assertEqual(list(reset_binding(self.request)),
                         ['prerequisite', 'assignment', 'attempt', 'round', 'blocked_outcome_sha256'])
        check_reset_event(event, self.request, 'c' * 64, '/run')

    def test_an_event_that_differs_from_its_request_or_ledger_is_invalid(self):
        event = reset_event(self.request, 9, KEY, self.approval)
        self.refused('retry_invalid', check_reset_event, event, self.request, 'e' * 64, '/run')
        self.refused('retry_invalid', check_reset_event, event, self.request, 'c' * 64, '/other')
        self.refused('retry_invalid', check_reset_event, dict(event, round=3), self.request, 'c' * 64, '/run')
        for approval in (None, dict(self.approval, session='/x'), dict(self.approval, call=''),
                         dict(self.approval, result='short')):
            self.refused('retry_invalid', check_reset_event, dict(event, approval=approval),
                         self.request, 'c' * 64, '/run')

    def test_an_applied_request_is_found_again(self):
        event = dict(disposition='reset', request=KEY)
        records = [item('stalled', 1), dict(disposition='reset', request='f' * 64), event]
        self.assertIs(applied_reset(records, KEY), event)
        self.assertIsNone(applied_reset(records[:2], KEY))


if __name__ == '__main__':
    unittest.main()
