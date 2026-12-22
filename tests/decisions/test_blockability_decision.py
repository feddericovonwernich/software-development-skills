"""May this ticket be blocked now?

The objective projection answers it for the coordinator (`canBlock` and the
next actions); `require_blockable` answers it when the ticket report is
published, whether through `assignment block-ticket`, a ticket transition or
an artifact. With an unknown-effect hold both ask TicketDelivery's
effects_unknown and agree (ADR-005): reconcile the effect, and the ticket may
stop meanwhile, as for an uncertain_effects impediment.

#185: an objective whose next dispatch needs an earlier decision approved first
offered its retry actions, while dispatch admission refused that dispatch, so
block-ticket refused a ticket whose only remaining work waited on a review at
the owner's stop. Both now ask awaited_review: the objective waits on that
decision's review and stops where it stops (`waitsFor` in objective inspect).
It waits only when every next action is a dispatch (objective_decision's
dispatches), and by the decisions admission requires approved first (GateRound's
production_prefix). The losing inputs, from review: an unsettled impediment's
repair is the coordinator's, not a dispatch; and a predecessor whose latest
round is a producer round is waited on by its producer, not a later review.
"""
import sys
import unittest

from support.cli import FACTORY
from support.objective import ObjectiveFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.ticket import awaited_review, blockage_rows, check_blockable, waiting_objectives


class BlockabilityDecisionTest(ObjectiveFixture):
    def test_unknown_effect_hold_after_an_unsuccessful_attempt(self):
        self.prepare(1)
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.call(*self.f.block, status=1, violation='recovery_required')
        self.call('hold', 'record', self.f.record, 'unconfirmed-send', '--effect', 'remote write')
        objective = self.inspect()
        self.assertEqual((objective['actions'], objective['canBlock']), (['reconcile'], True))
        # The hold records why; publishing the block report needs no separate --decision.
        self.transition('Blocked')
        self.call(*self.f.block)

    def test_the_repair_of_an_unsettled_impediment_is_not_a_dispatch(self):
        # The coordinator repairs and settles it before any dispatch, so it never waits on a review (#185).
        self.prepare(1)
        self.assertEqual(self.stop('dependency', 'Cannot import fixture', 'Restore local fixture',
                                   '--evidence', self.log), 'IMPEDIMENT')
        objective = self.inspect()
        self.assertEqual((objective['actions'], objective['dispatches']), (['repair', 'ask'], False))
        # Even after a decision at the owner's stop it does not wait: the coordinator's repair is still to do.
        earlier = review('architecture', OWNER)
        route = dict(prefixes={(objective['gate'], objective['scope']): [('architecture', 'ticket')]},
                     reviewed=frozenset([('architecture', 'ticket')]))
        self.assertIsNone(awaited_review(objective, [earlier], route))
        with self.assertRaises(Failure) as caught:
            check_blockable([objective], [], lambda: [earlier], 'Renew reviewer A?', route=lambda: route)
        self.assertEqual(caught.exception.code, 'recovery_required')
        self.record(1, 'resolved', '--reason', 'Local fixture restored', '--expected', 'Empty count is zero')
        self.assertTrue(self.inspect()['dispatches'])


ORDER = [('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket')]
ROUTE = dict(prefixes={key: ORDER[:n] for n, key in enumerate(ORDER)}, reviewed=frozenset(ORDER))
OWNER = dict(action='exhausted', actor='owner', canBlock=True, reason='A spent its strategy.', command=['retry'])
PREPARE = dict(action='prepare', actor='coordinator', canBlock=False, reason='Prepare fresh-b.', command=['dispatch'])


def review(gate, step, *, scope='ticket'):
    return dict(gate=gate, scope=scope, round=f'{gate}/round-05.md', next=step)


def objective(gate, actions=('repair', 'narrow', 'continue', 'replace', 'ask'), *, can_block=False, held=False,
              dispatches=True):
    return dict(gate=gate, scope='ticket', prerequisite=f'{gate}-fix', actions=list(actions), canBlock=can_block,
                dispatches=dispatches, retry=dict(held=held))


class WaitingObjectiveDecisionTest(unittest.TestCase):
    def blocked(self, objectives, reviews, decision=None, route=ROUTE):
        check_blockable(objectives, [], lambda: reviews, decision, route=lambda: route)

    def refused(self, code, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            self.blocked(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_an_objective_after_a_decision_at_the_owners_stop_waits_on_it(self):
        tests, architecture = objective('tests'), review('architecture', OWNER)
        self.assertIs(awaited_review(tests, [architecture], ROUTE), architecture)
        row, waiting = blockage_rows([tests], [architecture], route=ROUTE)
        self.assertEqual((waiting['kind'], waiting['action'], waiting['actor'], waiting['canBlock']),
                         ('objective', 'waits for architecture/ticket', 'owner', True))
        self.assertIn('dispatches nothing until architecture/ticket is approved', waiting['reason'])
        self.assertEqual(row['action'], 'exhausted')
        failure = self.refused('decision_required', [tests], [architecture])
        self.assertIn('objective tests-fix: waits for architecture/ticket', str(failure))
        self.blocked([tests], [architecture], 'Renew reviewer A?')
        listed, = waiting_objectives([tests], [architecture], ROUTE)
        self.assertEqual(listed['waitsFor'], dict(gate='architecture', scope='ticket', round='architecture/round-05.md'))

    def test_waiting_on_a_review_in_progress_still_holds_the_ticket(self):
        failure = self.refused('recovery_required', [objective('code')], [review('architecture', PREPARE)])
        self.assertIn('objective code-fix: waits for architecture/ticket', str(failure))
        # The first unapproved decision decides: code waits on architecture before tests.
        self.assertEqual(awaited_review(objective('code'), [review('tests', OWNER), review('architecture', PREPARE)],
                                        ROUTE)['gate'], 'architecture')

    def test_a_predecessor_at_a_producer_round_is_waited_on_by_its_producer(self):
        # Architecture's latest round is a producer round, or a review round a renewal superseded (not reviewed):
        # admission refuses on it first, and renewing the later review would not unblock the code objective (Opus
        # and Astra reviews of #186).
        code, tests = objective('code'), review('tests', OWNER)
        route = dict(ROUTE, reviewed=frozenset(ORDER[1:]))
        self.assertIsNone(awaited_review(code, [tests], route))
        self.refused('recovery_required', [code], [tests], 'Renew reviewer A?', route=route)
        # Every predecessor approved: admission admits the dispatch, so nothing waits.
        self.assertIsNone(awaited_review(code, [], ROUTE))

    def test_independent_actionable_work_still_holds_the_ticket(self):
        # Work on the stopped decision itself, or before it, does not wait on it.
        architecture = review('architecture', OWNER)
        for independent in (objective('architecture'), objective('tests')):
            reviews = [architecture] if independent['gate'] == 'architecture' else [review('code', OWNER)]
            with self.subTest(gate=independent['gate']):
                self.assertIsNone(awaited_review(independent, reviews, ROUTE))
                failure = self.refused('recovery_required', [independent], reviews, 'Renew reviewer A?')
                self.assertIn(f"objective {independent['prerequisite']}: repair", str(failure))

    def test_only_an_objective_whose_every_action_dispatches_waits(self):
        architecture = review('architecture', OWNER)
        for case in (objective('tests', ['settle'], dispatches=False), objective('tests', ['reconcile'], dispatches=False),
                     objective('tests', ['repair', 'ask'], dispatches=False), objective('tests', held=True)):
            with self.subTest(actions=case['actions'], held=case['retry']['held']):
                self.assertIsNone(awaited_review(case, [architecture], ROUTE))
                self.refused('recovery_required', [case], [architecture], 'Renew reviewer A?')
        # An objective at its own safe stop keeps it.
        stopped = objective('tests', ['exhausted'], can_block=True, dispatches=False)
        self.assertIsNone(awaited_review(stopped, [architecture], ROUTE))
        self.blocked([stopped], [architecture], 'Renew reviewer A?')

    def test_nothing_waits_without_its_decisions_prefix(self):
        tests, architecture = objective('tests'), review('architecture', OWNER)
        for route in (None, dict(prefixes={('final', 'ticket'): []}, reviewed=frozenset())):
            with self.subTest(route=route):
                self.assertIsNone(awaited_review(tests, [architecture], route))
                self.refused('recovery_required', [tests], [architecture], 'Renew reviewer A?', route=route)


if __name__ == '__main__':
    unittest.main()
