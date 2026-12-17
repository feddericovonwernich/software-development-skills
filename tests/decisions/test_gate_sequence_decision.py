"""Does a held retry block the gate sequence?

Two questions, answered differently on purpose (ADR-012). Verifying a sequence
(`gate check`, `current_rounds` when not producing) asks "is this history
settled?": any held retry or ledger violation, retry_unknown included, leaves
it unsettled. Producing in it (dispatch preparation and launch,
`_check_dependencies`) asks "may this lane proceed?": only the lane's own
dependencies matter, and an unknown retry holds its prerequisite rather than
the whole sequence. GateRound owns both: check_history_settled and
check_lane_may_proceed.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.gate import check_history_settled, check_lane_may_proceed

# One retry ledger: compile's retry ended with an unknown outcome, docs is idle.
STATES = [dict(prerequisite='compile', held=True, unknown=True), dict(prerequisite='docs', held=False, unknown=False)]
VIOLATIONS = [dict(code='retry_unknown')]


def answer(function, *args):
    try:
        function(STATES, VIOLATIONS, *args)
        return 'proceeds'
    except Failure as exc:
        return f'refused: {exc.code}'


class GateSequenceDecisionTest(unittest.TestCase):
    def test_the_same_ledger_is_unsettled_history_but_does_not_hold_an_unrelated_lane(self):
        self.assertEqual(dict(
            verify=answer(check_history_settled),
            unrelated_lane=answer(check_lane_may_proceed, lambda: iter(['docs'])),
            dependent_lane=answer(check_lane_may_proceed, lambda: iter(['docs', 'compile'])),
            own_retry=answer(check_lane_may_proceed, lambda: iter(['compile']), 'compile'),
        ), dict(
            verify='refused: invalid_gate',
            unrelated_lane='proceeds',
            dependent_lane='refused: invalid_gate',
            # An unknown outcome holds even the retry's own slot.
            own_retry='refused: invalid_gate',
        ))

    def test_a_held_retry_with_a_known_outcome_holds_others_but_not_its_own_slot(self):
        states = [dict(prerequisite='compile', held=True, unknown=False)]
        with self.assertRaises(Failure):
            check_history_settled(states, [])
        check_lane_may_proceed(states, [], lambda: iter(['compile']), 'compile')
        with self.assertRaises(Failure):
            check_lane_may_proceed(states, [], lambda: iter(['compile']))

    def test_an_invalid_ledger_is_refused_by_both(self):
        for function, args in ((check_history_settled, ()), (check_lane_may_proceed, (lambda: iter(()),))):
            with self.assertRaises(Failure):
                function([], [dict(code='retry_invalid')], *args)
