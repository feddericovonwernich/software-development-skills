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
from factorylib.delivery.ticket import awaited_review, blockage_rows, check_blockable, delivery_next, waiting_objectives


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
        route = {(objective['gate'], objective['scope']): (('architecture', 'ticket'), True)}
        self.assertIsNone(awaited_review(objective, [earlier], route))
        with self.assertRaises(Failure) as caught:
            check_blockable([objective], [], lambda: [earlier], 'Renew reviewer A?', route=lambda listed: route)
        self.assertEqual(caught.exception.code, 'recovery_required')
        self.record(1, 'resolved', '--reason', 'Local fixture restored', '--expected', 'Empty count is zero')
        self.assertTrue(self.inspect()['dispatches'])


ARCHITECTURE = ('architecture', 'ticket')
# GateRound's unsatisfied_predecessor for each decision's producer: architecture's review is pending.
ROUTE = {ARCHITECTURE: None, ('tests', 'ticket'): (ARCHITECTURE, True), ('code', 'ticket'): (ARCHITECTURE, True)}
OWNER = dict(action='exhausted', actor='owner', canBlock=True, reason='A spent its strategy.', command=['retry'])
PREPARE = dict(action='prepare', actor='coordinator', canBlock=False, reason='Prepare fresh-b.', command=['dispatch'])


def review(gate, step, *, scope='ticket', **status):
    return dict(gate=gate, scope=scope, round=f'{gate}/round-05.md', next=step, **status)


def objective(gate, actions=('repair', 'narrow', 'continue', 'replace', 'ask'), *, can_block=False, held=False,
              dispatches=True):
    return dict(gate=gate, scope='ticket', prerequisite=f'{gate}-fix', actions=list(actions), canBlock=can_block,
                dispatches=dispatches, retry=dict(held=held))


class PendingReviewDecisionTest(unittest.TestCase):
    """A review that only waits for its seats is progress. A closure report requires no disposition, so there an
    ordinary untriaged rejection does not decide either; a dispute bound or a held attempt does (ADR-035)."""

    def test_which_pending_reviews_decide_blockage(self):
        rejected = dict(rejected=['fresh-b'], disposition=None)
        held = dict(budgets={'contextual-a': dict(retry=None), 'fresh-b': dict(retry=dict(staleAttempt=dict(dispatch='d')))})
        for status, step, decides, at_closure in (
                (dict(rejected=[], disposition=None), PREPARE, False, False),
                (dict(budgets={'contextual-a': dict(retry=None)}), PREPARE, False, False),
                (rejected, PREPARE, True, False), (dict(rejected, disposition='artifact_defect'), PREPARE, True, True),
                (dict(route='contextual'), PREPARE, True, True), (dict(rejected, route='contextual'), PREPARE, True, True),
                (dict(disputeBound=True), PREPARE, True, True), (dict(rejected, disputeBound=True), PREPARE, True, True),
                (held, PREPARE, True, True), (dict(rejected, **held), PREPARE, True, True), ({}, OWNER, True, True)):
            with self.subTest(status=status, action=step['action']):
                rows = [blockage_rows([], [review('code', step, **status)], **closure) for closure in ({}, dict(closure=True))]
                self.assertEqual([len(found) for found in rows], [decides, at_closure])

    def test_blocking_needs_every_deciding_row_at_a_safe_stop_and_a_named_decision(self):
        stopped, waiting = review('code', OWNER), review('code', PREPARE, rejected=['fresh-b'])
        repair = objective('tests')
        check_blockable([], [{'state': 'unknown'}], None)  # ADR-005: nothing else is asked.
        check_blockable([], [], lambda: [stopped], 'Renew reviewer A?')
        check_blockable([objective('code', ['review'])], [], lambda: [])
        check_blockable([], [], lambda: [review('code', PREPARE, rejected=['fresh-b'], disposition=None)], closure=True)
        for objectives, reviews, decision, code, rows in (
                ([], [stopped], ' ', 'decision_required', [('review', 'exhausted')]),
                ([], [stopped, waiting], 'x', 'review_recovery', [('review', 'prepare')]),
                ([repair], [stopped], 'x', 'recovery_required', [('objective', 'repair, narrow, continue, replace, ask')]),
                ([repair], [waiting], 'x', 'review_recovery',
                 [('review', 'prepare'), ('objective', 'repair, narrow, continue, replace, ask')])):
            with self.subTest(code=code, rows=rows), self.assertRaises(Failure) as caught:
                check_blockable(objectives, [], lambda: reviews, decision)
            self.assertEqual((caught.exception.code, [(row['kind'], row['action']) for row in caught.exception.details['rows']]),
                             (code, rows))

    def test_every_row_and_the_delivery_s_next_action(self):
        idle, stopped = review('code', PREPARE), review('architecture', OWNER)
        verify = dict(eligible=True, requires=None, revision='r1', reason='Already implemented')
        objectives = [objective('final', ['review']), objective('code'), dict(objective('final'), verifyRetained=verify),
                      objective('architecture', ['exhausted'], can_block=True), objective('architecture', ['repair'])]
        self.assertEqual([(row['target'], row['action'], row['actor']) for row in
                          blockage_rows(objectives, [idle, stopped], route=ROUTE)],
                         [('architecture/ticket architecture/round-05.md', 'exhausted', 'owner'),
                          ('code-fix', 'waits for architecture/ticket', 'owner'),
                          ('final-fix', 'verify_retained', 'coordinator'), ('architecture-fix', 'exhausted', 'owner'),
                          ('architecture-fix', 'repair', 'coordinator')])
        # The first pending review comes first, even one that decides no blockage; then the first objective.
        self.assertEqual(delivery_next(objectives, [idle, stopped]), PREPARE)
        self.assertEqual(delivery_next(objectives[3:], [])['action'], 'exhausted')
        self.assertIsNone(delivery_next(objectives[:1], []))


class WaitingObjectiveDecisionTest(unittest.TestCase):
    def blocked(self, objectives, reviews, decision=None, route=ROUTE):
        check_blockable(objectives, [], lambda: reviews, decision, route=lambda listed: route)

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
        listed, = waiting_objectives([objective('architecture')], [architecture], ROUTE)
        self.assertIsNone(listed['waitsFor'])
        # Waiting on a review in progress still holds the ticket.
        failure = self.refused('recovery_required', [objective('code')], [review('architecture', PREPARE)])
        self.assertIn('objective code-fix: waits for architecture/ticket', str(failure))

    def test_a_predecessor_no_review_can_satisfy_now_is_waited_on_by_its_own_work(self):
        # Architecture's latest round is a producer round, a review round a renewal superseded, or one that predates
        # the decision before it: admission refuses on it, and no pending review satisfies it, so renewing a later
        # review would not unblock the code objective (Opus and Astra reviews of #186).
        code, tests = objective('code'), review('tests', OWNER)
        route = {**ROUTE, ('code', 'ticket'): (ARCHITECTURE, False)}
        for reviews in ([tests], [review('architecture', OWNER), tests]):
            self.assertIsNone(awaited_review(code, reviews, route))
            self.refused('recovery_required', [code], reviews, 'Renew reviewer A?', route=route)
        # Every predecessor current: admission admits the dispatch, so nothing waits.
        self.assertIsNone(awaited_review(code, [], {**ROUTE, ('code', 'ticket'): None}))

    def test_an_objective_that_waits_on_nothing_still_holds_the_ticket(self):
        tests, architecture = objective('tests'), review('architecture', OWNER)
        for name, case, stopped, route in (
                ('work on the stopped decision itself', objective('architecture'), architecture, ROUTE),
                ('work before it', tests, review('code', OWNER), {**ROUTE, ('tests', 'ticket'): None}),
                ('settling', objective('tests', ['settle'], dispatches=False), architecture, ROUTE),
                ('reconciling', objective('tests', ['reconcile'], dispatches=False), architecture, ROUTE),
                ('a repair that is no dispatch', objective('tests', ['repair', 'ask'], dispatches=False), architecture, ROUTE),
                ('a held attempt', objective('tests', held=True), architecture, ROUTE),
                ('no route', tests, architecture, None),
                ('a decision off the route', tests, architecture, {('final', 'ticket'): None})):
            with self.subTest(name):
                self.assertIsNone(awaited_review(case, [stopped], route))
                failure = self.refused('recovery_required', [case], [stopped], 'Renew reviewer A?', route=route)
                self.assertIn(f"objective {case['prerequisite']}: {case['actions'][0]}", str(failure))
        # An objective at its own safe stop keeps it.
        for actions, dispatches in ((['exhausted'], False), (['ask'], True)):
            stopped = objective('tests', actions, can_block=True, dispatches=dispatches)
            self.assertIsNone(awaited_review(stopped, [architecture], ROUTE))
            self.blocked([stopped], [architecture], 'Renew reviewer A?')


if __name__ == '__main__':
    unittest.main()
