"""Which seats a capability reservation may name now, asked of `cli/retry` (ADR-035)."""
import sys
import unittest
from unittest.mock import patch

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import retry
from factorylib.core import Failure

A, B = ('code', 'slice-01', 'contextual-a'), ('code', 'slice-01', 'fresh-b')


class ReservableSeatsTest(unittest.TestCase):
    def seats(self, lanes, continues):
        def ask(gate, scope):
            if isinstance(continues, str):
                raise Failure(continues, 'series')
            return continues
        rows = [dict(gate=gate, scope=scope, role=role, prerequisite='review') for gate, scope, role in lanes]
        with patch.object(retry, 'registrations', return_value=rows), \
                patch.object(retry, '_original_continues', return_value=ask):
            return retry.reservable_seats({}, 'review')

    def test_a_continuing_or_held_original_is_not_reservable(self):
        self.assertEqual(self.seats([A], False), (['reviewerA'], []))
        self.assertEqual(self.seats([A], True), ([], []))
        # A held series is reported, not raised: the inspection and the review status still answer.
        self.assertEqual(self.seats([A], 'review_held'), ([], ['reviewerA']))
        self.assertEqual(self.seats([A, B], 'review_held'), (['reviewerB'], ['reviewerA']))
        with self.assertRaises(Failure):
            self.seats([A], 'retry_corrupt')

    def test_one_eligibility_answer_for_inspection_and_status(self):
        state = dict(actions=['repair', 'ask', 'upgrade'])
        self.assertEqual(retry.eligible(state, False), ['repair', 'ask'])
        self.assertEqual(retry.eligible(state, True), state['actions'])
        self.assertEqual(retry.eligible(state, None), state['actions'])
        self.assertIsNone(retry.lane_reservable(lambda *_: (_ for _ in ()).throw(Failure('review_held', 'x')), *A))
        self.assertTrue(retry.lane_reservable(None, *B))

    def test_an_interrupted_capability_preparation_keeps_its_seat(self):
        # astra round 7: replay keeps the reservation's kind after its preparation, so the cutover still applies.
        for pending, seat in ((dict(disposition='retained', seat='reviewerB'), 'reviewerB'),
                              (dict(disposition='prepared', kind='upgraded', seat='reviewerB'), 'reviewerB'),
                              (dict(disposition='prepared', kind='strategy', seat='reviewerB'), None),
                              (dict(disposition='strategy'), None), (None, None)):
            with self.subTest(pending=pending), patch.object(retry, 'project', return_value=dict(pending=pending)):
                self.assertEqual(retry.reserved_seat(None, 'p'), seat)

    def test_a_key_every_lane_left_is_reported_superseded(self):
        # astra rounds 6 and 7: a legacy key whose lane moved on offers no strategy or capability step.
        rows = [dict(gate='code', scope='ticket', role='fresh-b', prerequisite=key, assignment=f'b-{n}', attempt=n,
                     accepted=False) for n, key in ((1, 'p'), (2, 'q'))]
        state = dict(prerequisite='p', actions=['repair', 'ask', 'narrow', 'replace', 'upgrade'])
        args = type('Args', (), dict(record='r', root='.', prerequisite='p'))
        with patch.object(retry, 'project', return_value=state), patch.object(retry, '_root', return_value=None), \
                patch.object(retry, 'layout', return_value={}), patch.object(retry, 'registrations', return_value=rows):
            result = retry.inspect(args)
        self.assertEqual((result['superseded'], result['lanes'], result['actions']), (True, [], ['repair', 'ask']))

    def test_only_the_exact_registration_registers_an_interrupted_preparation(self):
        # Astra rounds 10 and 11: a peer's registration of the same identity, or another prerequisite's at the same
        # path, is another dispatch.
        path = '/d/round-03/review-b/attempt-03/dispatch.md'
        pending = dict(assignment='reader-3', attempt=3, dispatch=path)
        exact = dict(pending, prerequisite='b')
        with patch.object(retry, 'project', return_value=dict(pending=pending)), \
                patch.object(retry.Path, 'iterdir', return_value=[retry.Path('/d/retries/b')]), \
                patch.object(retry.Path, 'is_dir', return_value=True):
            for others in ([dict(exact, dispatch='/d/round-03/review-a/attempt-03/dispatch.md')],
                           [dict(exact, prerequisite='q')], [dict(exact, assignment='reader-4')]):
                with self.subTest(others=others), self.assertRaises(Failure) as caught:
                    retry.check_registered_preparations('/d', '/d/round-03/round.md', others)
                self.assertEqual(caught.exception.code, 'retry_unregistered')
            retry.check_registered_preparations('/d', '/d/round-03/round.md', [exact])
            retry.check_registered_preparations('/d', '/d/round-04/round.md', [])

    def test_an_attempt_that_never_launched_is_retired_as_a_stall_only(self):
        from factorylib.delivery.retry import check_registered, interrupted_preparation, registration
        pending = dict(assignment='b', attempt=3, dispatch='/b')
        stall = dict(assignment='b', attempt=3, prerequisite='q', disposition='stalled')
        self.assertTrue(interrupted_preparation(pending, stall, {registration('/b', 'p', 'b', 3)}))
        self.assertTrue(interrupted_preparation(pending, stall, {registration('/b', 'q', 'other', 3)}))
        self.assertFalse(interrupted_preparation(pending, stall, {registration('/b', 'q', 'b', 3)}))
        self.assertFalse(interrupted_preparation(pending, dict(stall, attempt=4), set()))
        self.assertFalse(interrupted_preparation(None, stall, set()))
        # A reservation never prepared never launched only on a superseded key (astra round 11).
        strategy = dict(assignment='b', attempt=3, disposition='strategy')
        self.assertFalse(interrupted_preparation(strategy, stall, set()))
        self.assertTrue(interrupted_preparation(strategy, stall, set(), superseded=True))
        self.assertFalse(interrupted_preparation(dict(strategy, disposition='stalled'), stall, set(), superseded=True))
        # Only a stall, whatever the identity's older registrations under this prerequisite (astra round 11).
        older = [dict(prerequisite='q', role='fresh-b', accepted=True)]
        check_registered(stall, older, older, interrupted=True)
        for disposition in ('resolved', 'unknown'):
            with self.subTest(disposition=disposition), self.assertRaises(Failure):
                check_registered(dict(stall, disposition=disposition), older, older, interrupted=True)

    def test_a_record_names_an_attempt_its_prerequisite_dispatches(self):
        from factorylib.delivery.retry import check_registered
        mine = dict(prerequisite='q', role='fixer', accepted=True)
        verdict = dict(mine, role='fresh-b')
        for disposition, registrations, dispatched, refusal in (
                ('stalled', [mine], [mine], None),
                ('resolved', [verdict], [verdict], None),
                ('stalled', [dict(verdict, accepted=False)], [verdict], None),
                ('stalled', [verdict], [verdict], 'review_not_stall: A rejected review is not a stall'),
                ('resolved', [], [], None),
                ('strategy', [], [mine], None),
                ('resolved', [], [mine], 'retry_unregistered: Record retries only for an attempt dispatched under this'),
                ('strategy', [dict(mine, prerequisite='p')], [mine],
                 'retry_unregistered: The attempt is dispatched under another prerequisite')):
            fields = dict(prerequisite='q', disposition=disposition)
            with self.subTest(disposition=disposition, registrations=registrations, dispatched=dispatched):
                if refusal is None:
                    check_registered(fields, registrations, dispatched)
                else:
                    with self.assertRaises(Failure) as caught:
                        check_registered(fields, registrations, dispatched)
                    self.assertTrue(f'{caught.exception.code}: {caught.exception}'.startswith(refusal), caught.exception)

    def test_a_strategy_names_an_assignment_the_continuation_can_take(self):
        # Astra rounds 13 and 14: before the rule, A ran review-first on P, then two never-launched continuations on
        # Q. The series' predecessor, under any prerequisite, decides; a never-launched assignment does not.
        rows = [dict(gate='code', scope='ticket', role='contextual-a', prerequisite=key, assignment=name, attempt=n)
                for key, name, n in (('p', 'review-first', 1), ('q', 'review-1', 1), ('q', 'review-2', 2))]
        asked = []

        def predecessor(gate, scope):
            asked.append((gate, scope))
            return 'review-first'
        with self.assertRaises(Failure) as caught:
            retry.check_continuing_assignment('review-first', 'q', rows, predecessor)
        self.assertEqual((caught.exception.code, asked), ('assignment_reused', [('code', 'ticket')]))
        retry.check_continuing_assignment('review-1', 'q', rows, predecessor)
        retry.check_continuing_assignment('review-3', 'q', rows, predecessor)
        # A prerequisite that governs no contextual lane never asks.
        retry.check_continuing_assignment('review-first', 'p', rows, lambda *_: self.fail('asked'))
        # A fresh original (no continuation) admits any new assignment.
        retry.check_continuing_assignment('review-first', 'q', rows, lambda *_: None)
        # A series whose ledger cannot be walked refuses every reservation, a new assignment too: preparation would
        # refuse its dispatch, so the slot could be neither spent nor retired (astra round 16). Status reconciles it.

        def held(gate, scope):
            raise Failure('review_held', 'missing native settlement')
        for name in ('review-3', 'review-first'):
            with self.subTest(name=name), self.assertRaises(Failure) as caught:
                retry.check_continuing_assignment(name, 'q', rows, held)
            self.assertEqual(caught.exception.code, 'review_held')
        # Astra round 17: on a key shared before the rule, a fresh lane spends the strategy, so A's unwalked series
        # does not veto it; A's own preparation waits for reconciliation. Every answer comes from strategy_hold.
        shared = rows + [dict(gate='code', scope='ticket', role='fresh-b', prerequisite='q', assignment='b-1',
                              attempt=1)]
        retry.check_continuing_assignment('review-3', 'q', shared, held)
        self.assertIsNone(retry.strategy_hold('q', shared, held))
        self.assertEqual(retry.strategy_hold('q', rows, held).code, 'review_held')
        self.assertIsNone(retry.strategy_hold('q', rows, predecessor))


if __name__ == '__main__':
    unittest.main()
