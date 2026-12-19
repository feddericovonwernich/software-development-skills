"""Which retry budget each lane spends, and which lanes a capability reservation can reach (`delivery/retry/lanes.py`,
ADR-035), asked with plain values."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.retry import check_governs, check_reserved_seat, check_review_budget, governed_rows


class Refusal:
    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


def row(attempt, role, *, gate='code', scope='ticket', prerequisite='p', mode='full'):
    return dict(gate=gate, scope=scope, role=role, assignment=f'fixer-{attempt}', attempt=attempt,
                prerequisite=prerequisite, mode=mode)


SEATS = {('code', 'contextual-a'): 'reviewerA', ('tests', 'contextual-a'): 'reviewerA',
         ('code', 'fresh-b'): 'reviewerB', ('tests', 'fresh-b'): 'reviewerB',
         ('architecture', 'contextual-a'): 'architectureReviewerA', ('architecture', 'fresh-b'): 'architectureReviewerB',
         ('code', 'author'): 'worker', ('code', 'fixer'): 'worker', ('code', 'independent'): 'reviewerA',
         ('tests', 'fixer'): 'worker'}
seat_of = lambda gate, role: SEATS[gate, role]


class ReviewBudgetTest(Refusal, unittest.TestCase):
    """ADR-035: each review lane, one reviewer role of one gate decision, has its own retry budget."""

    @staticmethod
    def rows(*lanes, binding='x'):
        return [dict(gate=gate, scope=scope, role=role, prerequisite=prerequisite, binding=binding)
                for gate, scope, role, prerequisite in lanes]

    def check(self, lane, prerequisite, rows, **options):
        return check_review_budget(lane, prerequisite, rows, seat_of, **{'binding': 'x', **options})

    def test_a_review_prerequisite_governs_one_lane(self):
        A, B = ('code', 'slice-01', 'contextual-a'), ('code', 'slice-01', 'fresh-b')
        self.check(A, 'a', [])
        self.check(A, 'a', self.rows((*A, 'a'), ('code', 'slice-01', 'author', 'compile')))
        failure = self.refused('prerequisite_shared', self.check, B, 'a', self.rows((*A, 'a')))
        self.assertIn('code slice-01 contextual-a', str(failure))
        # Not with another decision's reviewer, nor with a producer, in either order.
        self.refused('prerequisite_shared', self.check, A, 'a', self.rows(('tests', 'slice-01', 'contextual-a', 'a')))
        self.refused('prerequisite_shared', self.check, A, 'a', self.rows(('code', 'slice-01', 'author', 'a')))
        self.refused('prerequisite_shared', self.check, ('code', 'slice-01', 'fixer'), 'a', self.rows((*A, 'a')))
        # Producers share among themselves as before.
        self.check(('code', 'slice-01', 'fixer'), 'c', self.rows(('code', 'slice-01', 'author', 'c')))

    def test_a_review_lane_keeps_its_prerequisite_while_it_reviews_the_same_binding(self):
        A = ('code', 'slice-01', 'contextual-a')
        # Changing the prerequisite would leave the lane's own halt (astra round 5).
        failure = self.refused('prerequisite_switched', self.check, A, 'a-2', self.rows((*A, 'a')))
        self.assertIn('ask the owner', str(failure))
        # A legacy lane that changed prerequisite keeps its latest.
        self.check(A, 'a-2', self.rows((*A, 'a'), (*A, 'a-2')))
        self.refused('prerequisite_switched', self.check, A, 'a', self.rows((*A, 'a'), (*A, 'a-2')))
        # A corrected artifact is a new obligation: its binding may start a new budget (opus round 6).
        self.check(A, 'a-2', self.rows((*A, 'a')), binding='y')
        # But never one another lane governs.
        self.refused('prerequisite_shared', self.check, A, 'b', self.rows((*A, 'a'), ('code', 'slice-01', 'fresh-b', 'b')),
                     binding='y')

    def test_a_binding_keeps_its_own_budget_and_a_pending_attempt_is_spent_first(self):
        B = ('code', 'slice-01', 'fresh-b')
        x_then_y = self.rows((*B, 'p')) + self.rows((*B, 'q'), binding='y')
        # Returning to binding x keeps x's budget, whatever y used (astra round 7).
        self.refused('prerequisite_switched', self.check, B, 'r', x_then_y)
        self.check(B, 'p', x_then_y)
        self.check(B, 'q', x_then_y, binding='y')
        # A new binding starts a budget of its own only once the lane's pending attempt is spent where it is held.
        rows = self.rows((*B, 'p'))
        failure = self.refused('prerequisite_switched', self.check, B, 'q', rows, binding='y', pending=lambda key: key == 'p')
        self.assertIn('settle its pending attempt', str(failure))
        self.check(B, 'p', rows, binding='y', pending=lambda key: key == 'p')
        self.check(B, 'q', rows, binding='y', pending=lambda key: False)

    def test_a_prerequisite_shared_before_the_rule_keeps_its_lanes(self):
        A, B = ('code', 'slice-01', 'contextual-a'), ('code', 'slice-01', 'fresh-b')
        shared = self.rows(('code', 'slice-01', 'author', 'p'), (*A, 'p'), (*B, 'p'))
        for lane in (A, B, ('code', 'slice-01', 'author')):
            self.check(lane, 'p', shared)
        # Its producers' objective keeps its repair roles (astra round 6).
        self.check(('code', 'slice-01', 'fixer'), 'p', shared)
        # It takes no new lane of another decision.
        self.refused('prerequisite_shared', self.check, ('tests', 'slice-01', 'contextual-a'), 'p', shared)
        self.refused('prerequisite_shared', self.check, ('tests', 'slice-01', 'fixer'), 'p', shared)

    def test_a_reservation_from_before_the_rule_is_prepared_where_it_was_reserved(self):
        # Main reserved B's seat on A's prerequisite before B was dispatched (astra round 6), or while B ran under
        # another on the same binding (astra round 7).
        A, B = ('architecture', 'ticket', 'contextual-a'), ('architecture', 'ticket', 'fresh-b')
        for rows in (self.rows((*A, 'p')), self.rows((*A, 'p'), (*B, 'q'))):
            with self.subTest(rows=rows):
                self.check(B, 'p', rows, reserved_seat='architectureReviewerB')
                with self.assertRaises(Failure):
                    self.check(B, 'p', rows)
        # Never on an unstructured key, which governs no lane: a fresh key cannot carry a lane off its budget.
        self.refused('prerequisite_switched', self.check, B, 'fresh', self.rows((*B, 'q')),
                     reserved_seat='architectureReviewerB')
        # Not a seat the prerequisite's lanes already run: a new lane of another decision on that seat.
        self.refused('prerequisite_shared', self.check, ('tests', 'ticket', 'contextual-a'), 'p',
                     self.rows(('tests', 'slice-01', 'contextual-a', 'p')), reserved_seat='reviewerA')

    def test_a_superseded_prerequisite_offers_no_lane(self):
        B = ('code', 'slice-01', 'fresh-b')
        rows = self.rows((*B, 'p'), (*B, 'q'))
        self.assertEqual(governed_rows('p', rows), [])
        self.assertEqual(governed_rows('q', rows), rows[1:])
        self.refused('retry_superseded', check_governs, 'p', rows)
        check_governs('q', rows)
        check_governs('unstructured', rows)
        self.refused('retry_superseded', check_reserved_seat, 'reviewerB', 'p', rows, seat_of, lambda *_: True)


class ReservedSeatTest(Refusal, unittest.TestCase):
    """ADR-035: a capability reservation starts a fresh session for a lane the budget governs."""

    def check(self, seat, rows, continues=(), held=()):
        asked = []

        def reachable(gate, scope):
            asked.append((gate, scope))
            return None if (gate, scope) in held else (gate, scope) not in continues
        check_reserved_seat(seat, 'p', rows, seat_of, reachable)
        return asked

    def test_only_the_governed_lane_may_be_reserved(self):
        rows = [row(1, 'fresh-b', gate='architecture'), row(2, 'fresh-b', gate='architecture')]
        self.check('architectureReviewerB', rows)
        for seat in ('architectureReviewerA', 'reviewerB', 'worker'):
            with self.subTest(seat=seat):
                failure = self.refused('upgrade_not_allowed', self.check, seat, rows)
                self.assertIn('reserve architectureReviewerB', str(failure))
        self.check('worker', [row(1, 'author'), row(2, 'fixer')])

    def test_a_contextual_seat_asks_the_series_of_its_governed_decision(self):
        rows = [row(1, 'contextual-a'), row(2, 'contextual-a')]
        self.assertEqual(self.check('reviewerA', rows), [('code', 'ticket')])
        failure = self.refused('upgrade_not_allowed', self.check, 'reviewerA', rows, {('code', 'ticket')})
        self.assertIn('ask the owner', str(failure))
        # Another prerequisite's live series on the same seat does not decide.
        other = [*rows, row(3, 'contextual-a', gate='tests', prerequisite='q')]
        self.assertEqual(self.check('reviewerA', other, {('tests', 'ticket')}), [('code', 'ticket')])
        # One series that can take the slot is enough; while none can, an unreconciled one holds, in any order.
        both = [*rows, row(5, 'contextual-a', scope='slice-02')]
        for held in ([('code', 'ticket')], [('code', 'slice-02')]):
            with self.subTest(held=held):
                self.check('reviewerA', both, held=held)
                self.refused('review_held', self.check, 'reviewerA', both,
                             {('code', 'ticket'), ('code', 'slice-02')} - set(held), held)
        # A light review's independent lane on the same seat starts fresh.
        self.check('reviewerA', [*rows, row(4, 'independent', scope='slice', mode='light')], {('code', 'ticket')})

    def test_a_ledger_that_governs_nothing_names_any_seat_but_a_continuing_reviewers(self):
        self.check('reviewerA', [])
        self.check('worker', [row(7, 'fresh-b', prerequisite=None)])
        original = [row(7, 'contextual-a', prerequisite=None)]
        self.check('reviewerA', original)
        self.refused('upgrade_not_allowed', self.check, 'reviewerA', original, {('code', 'ticket')})


if __name__ == '__main__':
    unittest.main()
