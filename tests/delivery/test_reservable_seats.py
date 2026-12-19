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


if __name__ == '__main__':
    unittest.main()
