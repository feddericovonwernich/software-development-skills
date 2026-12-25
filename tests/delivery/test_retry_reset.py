"""The owner-approved renewal of an exhausted retry budget (`delivery/retry/reset.py`), asked with plain values."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.retry import (
    applied_reset, budget, check_request_digest, check_request_key, check_reset_event, check_reset_fresh,
    check_reset_handoff, check_reset_scope, lane_subject, reset_binding, reset_event, reset_lane, reset_pin,
    reset_scope, reset_subject, reset_target, reset_text,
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
        lanes = {('code', 'ticket', 'author'), ('code', 'ticket', 'fixer')}
        self.assertIs(reset_target([dict(target, prerequisite='ac2'), target], 'ac1', lanes), target)
        # ADR-048: another decision's producer may share the budget; only the objective that offers the reset is renewed.
        self.assertIs(reset_target([dict(target, gate='architecture', resetAvailable=False), target], 'ac1', lanes), target)
        self.refused('reset_held', reset_target, [target, target], 'ac1', lanes)
        self.refused('reset_held', reset_target, [dict(target, resetAvailable=False)], 'ac1', lanes)
        self.refused('reset_held', reset_target, [], 'ac1', lanes)
        # A key shared with a review lane before ADR-035: renewing the objective would renew the lane too (#185).
        shared = {*lanes, ('code', 'ticket', 'contextual-a')}
        self.refused('reset_held', reset_target, [target], 'ac1', shared)
        # Inspection offers a reset by the same answer (Astra review of #186).
        self.assertEqual((reset_scope(lanes), reset_scope(shared)), (True, False))
        self.assertTrue(reset_scope({('code', 'ticket', 'contextual-a')}, ('code', 'ticket', 'contextual-a')))
        self.assertFalse(reset_scope(shared, ('code', 'ticket', 'contextual-a')))
        self.assertEqual(list(reset_subject('ac1', target).items()), [
            ('prerequisite', 'ac1'), ('step', 'code'), ('assignment', 'fixer-4'), ('attempt', 4),
            ('round', 2), ('stalls', 4)])
        target['attempts'][-1]['step'] = 'final'
        self.assertEqual(reset_subject('ac1', target)['step'], 'final')

    def test_one_review_lane_its_review_stops_on_is_renewed(self):
        # #185: a review lane whose budget the review status hands to the owner, under a key that governs only it.
        lane = dict(role='contextual-a', prerequisite='ac1-review', stop='unreachable')
        status = dict(gate='architecture', scope='ticket', round='round-05.md', binding='b' * 64,
                      next=dict(action='exhausted', lane=lane))
        other = dict(status, round='round-09.md', next=dict(action='prepare'))
        lanes = {('architecture', 'ticket', 'contextual-a')}
        self.assertIs(reset_lane([other, status], 'ac1-review', lanes), status)
        self.refused('reset_held', reset_lane, [other], 'ac1-review', lanes)
        self.refused('reset_held', reset_lane, [status, status], 'ac1-review', lanes)
        self.refused('reset_held', reset_lane, [status], 'ac1-review-b', lanes)
        # A key shared before ADR-035 governs other lanes too: renewing it would renew them.
        self.refused('reset_held', reset_lane, [status], 'ac1-review', {*lanes, ('architecture', 'ticket', 'author')})
        state = dict(round=1, totalStalls=3, records=[item('stalled', 2), item('strategy', 3), item('stalled', 3)])
        self.assertEqual(lane_subject('ac1-review', status, state), dict(
            prerequisite='ac1-review', step='architecture/ticket contextual-a', assignment='fixer-3', attempt=3, round=2,
            stalls=3, lane=dict(gate='architecture', scope='ticket', role='contextual-a'),
            review=dict(round='round-05.md', binding='b' * 64), capability='unreachable'))
        exhausted = dict(status, next=dict(action='exhausted', lane=dict(lane, stop='exhausted')))
        self.assertNotIn('capability', lane_subject('ac1-review', exhausted, state))
        # Only a contextual lane's capability slot can be out of reach of its continuing original.
        fresh = dict(status, next=dict(action='exhausted', lane=dict(lane, role='fresh-b')))
        self.refused('reset_held', lane_subject, 'ac1-review', fresh, state)
        # A ledger with no attempt since its last reset has none to renew.
        self.refused('reset_held', lane_subject, 'ac1-review', status, dict(state, records=[item('reset', 3)]))

    def test_a_reset_renews_a_lane_whose_capability_slot_cannot_be_spent_only_as_recorded(self):
        # #185: two stalls and a stalled strategy, no capability reservation: a continuing original reviewer cannot take
        # one. Replay admits the reset only when its record names the review lane and says so, as the owner approved
        # it: not for an implementation objective, nor without the lane (Astra review of #186).
        spent = [item('stalled', 1), item('stalled', 2), item('strategy', 3, reason='New turn', expected='A verdict'),
                 item('prepared', 3, dispatch='d'), item('stalled', 3)]
        reset = dict(disposition='reset', round=2, objective_history=True, assignment='fixer-3', attempt=3)
        with self.assertRaises(Failure) as caught:
            budget([*spent, reset], lambda model: None)
        self.assertEqual(caught.exception.code, 'retry_invalid')
        lane = dict(gate='architecture', scope='ticket', role='contextual-a')
        incomplete = {key: value for key, value in lane.items() if key != 'gate'}
        for unproven in (dict(reset, capability='unreachable'), dict(reset, lane=lane),
                         *(dict(reset, capability='unreachable', lane=dict(lane, role=role))
                           for role in ('fixer', 'fresh-b', 'independent')),
                         dict(reset, capability='unreachable', lane=incomplete),
                         dict(reset, capability='unreachable', lane=dict(lane, scope='')),
                         dict(reset, capability='unreachable', lane=dict(lane, scope=1)),
                         dict(reset, capability='unreachable', lane=lane, round=3),
                         dict(reset, capability='unreachable', lane='contextual-a')):
            with self.subTest(reset=unproven), self.assertRaises(Failure):
                budget([*spent, unproven], lambda model: None)
        reset = dict(reset, capability='unreachable', lane=lane)
        state = budget([*spent, reset], lambda model: None)
        self.assertEqual((state['round'], state['haltEquivalent'], state['totalStalls'], state['historicalStrategies']),
                         (2, False, 3, 1))
        # Not before the strategy is spent, nor while an attempt is pending.
        for records in (spent[:2], spent[:4]):
            with self.subTest(records=len(records)), self.assertRaises(Failure):
                budget([*records, reset], lambda model: None)

    def test_a_request_goes_stale_when_any_bound_state_changes(self):
        check_reset_fresh(dict(a=1, b=2, reason='r'), dict(a=1, b=2))
        self.refused('reset_stale', check_reset_fresh, dict(a=1), dict(a=1, b=2))


class ResetEventTest(Refusal, unittest.TestCase):
    request = dict(prerequisite='ac1', assignment='fixer-4', attempt=4, round=2, blocked_outcome_sha256='b' * 64,
                   ledger='c' * 64, delivery_root='/run', session='/s.jsonl', reason='r')
    approval = dict(session='/s.jsonl', call='call-1', result='d' * 64)

    def test_an_event_repeats_its_request_binding_on_its_ledger(self):
        event = reset_event(self.request, 9, KEY, self.approval)
        self.assertEqual(event, dict(reset_binding(self.request), disposition='reset', sequence=9,
                                     objective_history=True, request=KEY, approval=self.approval))
        self.assertEqual(list(reset_binding(self.request)),
                         ['prerequisite', 'assignment', 'attempt', 'round', 'blocked_outcome_sha256'])
        check_reset_event(event, self.request, 'c' * 64, '/run')
        self.refused('retry_invalid', check_reset_event, event, self.request, 'e' * 64, '/run')
        self.refused('retry_invalid', check_reset_event, event, self.request, 'c' * 64, '/other')
        self.refused('retry_invalid', check_reset_event, dict(event, round=3), self.request, 'c' * 64, '/run')
        for approval in (None, dict(self.approval, session='/x'), dict(self.approval, call=''),
                         dict(self.approval, result='short')):
            self.refused('retry_invalid', check_reset_event, dict(event, approval=approval),
                         self.request, 'c' * 64, '/run')

    def test_a_lane_event_repeats_its_lane_and_capability(self):
        # #185: the lane and capability a lane's reset records are the request's, neither dropped, changed nor added.
        lane = dict(gate='architecture', scope='ticket', role='contextual-a')
        request = dict(self.request, capability='unreachable', lane=lane)
        event = reset_event(request, 9, KEY, self.approval)
        self.assertEqual((event['capability'], event['lane']), ('unreachable', lane))
        check_reset_event(event, request, 'c' * 64, '/run')
        for key in ('capability', 'lane'):
            without = {k: value for k, value in event.items() if k != key}
            self.refused('retry_invalid', check_reset_event, without, request, 'c' * 64, '/run')
        self.refused('retry_invalid', check_reset_event, dict(event, lane=dict(lane, role='fresh-b')), request,
                     'c' * 64, '/run')
        self.refused('retry_invalid', check_reset_event, event, self.request, 'c' * 64, '/run')

    def test_an_applied_request_is_found_again(self):
        event = dict(disposition='reset', request=KEY)
        records = [item('stalled', 1), dict(disposition='reset', request='f' * 64), event]
        self.assertIs(applied_reset(records, KEY), event)
        self.assertIsNone(applied_reset(records[:2], KEY))


if __name__ == '__main__':
    unittest.main()
