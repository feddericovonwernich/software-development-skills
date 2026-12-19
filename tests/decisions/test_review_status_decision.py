"""What does this gate decision's review still need, and who acts next? (#63, EP-039)

Before ADR-016 the coordinator assembled the answer from several surfaces: the
round ledger, `review check`, `gate check`, `reviewRecovery`, `retry inspect`
and the reviewer packet. In the incident it read the wrong retry budget and a
generic packet footer asked the tests reviewer for candidate results.

GateRound's review_status now answers once. `objective inspect` lists it under
`reviews`, one entry per pending decision; `reviewRecovery` is the subset of its
contextual routes, and the reviewer packet states the gate's obligations from
review_obligations.
"""
from pathlib import Path
import sys
import unittest

from support.cli import FACTORY
from support.handoff import HandoffFixture, metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.gate import review_obligations, review_status


class ReviewStatusDecisionTest(HandoffFixture):
    initial_gate = 'architecture'

    def inspect(self):
        return self.factory('objective', 'inspect', self.record)

    def test_one_status_per_pending_decision(self):
        review = self.review_round('architecture', 'full')
        data = self.inspect()
        status, = data['reviews']
        self.assertEqual((status['round'], status['gate'], status['scope'], status['seats'], status['preflight']),
                         (str(review), 'architecture', 'ticket', {}, {'ready': True, 'findings': []}))
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']),
                         ('prepare', 'coordinator', False))
        self.assertEqual(data['reviewRecovery'], [])

        self.publish(review, 'fresh-b', self.evidence, prerequisite='ac1-review')
        status, = self.inspect()['reviews']
        # The authoritative budget is the reviewers' prerequisite, not the producers'.
        self.assertEqual((status['prerequisite'], status['retry']['exhausted']), ('ac1-review', False))
        self.assertEqual((status['seats']['fresh-b']['state'], status['seats']['fresh-b']['verdict']),
                         ('accepted', 'APPROVED'))
        # B approved and A has no dispatch: the contextual route is the next action, and reviewRecovery is derived from it.
        data = self.inspect()
        self.assertEqual(data['reviewRecovery'], [status['route']])
        self.assertEqual((status['next']['action'], status['route']['action']), ('prepare', 'prepare'))

        self.publish(review, 'contextual-a', self.evidence, prerequisite='ac1-review')
        # An approved round has nothing left to review.
        self.assertEqual(self.inspect()['reviews'], [])

    def test_a_rejection_needs_its_disposition(self):
        review = self.review_round('architecture', 'full')
        self.publish(review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', prerequisite='ac1-review')
        status, = self.inspect()['reviews']
        self.assertEqual(status['rejected'], ['fresh-b'])
        self.assertEqual((status['next']['action'], status['next']['canBlock']), ('triage', False))

    def test_the_packet_states_the_gate_obligations_and_the_artifact_by_digest(self):
        review = self.review_round('architecture', 'full')
        dispatch = Path(self.factory('dispatch', 'prepare', review, 'fresh-b', '--assignment', 'b-1', '--attempt', '1',
                                     '--writer', 'reviewer-b', '--body', self.root / 'body.md')['dispatch'])
        text = dispatch.read_text()
        self.assertIn('## Review obligations', text)
        self.assertIn('Tests and implementation: their own gates decide them.', text)
        (path, label), = metadata(dispatch)['artifact_roles'].items()
        self.assertIn('sha256 ', label)
        self.assertNotIn(path, label)


class ReviewStatusModelTest(unittest.TestCase):
    """The branches no CLI history reaches any more: a binding the preflight refuses, and an exhausted budget."""

    def facts(self, **changes):
        facts = dict(record='layout.json', round='round.md', number=3, gate='tests', scope='slice-01', mode='full',
                     binding='b' * 64, seats={}, approval=dict(approved=False, failure=None),
                     preflight=dict(ready=True, findings=[]), prerequisite='slice-01-review',
                     retry=dict(exhausted=False, haltEquivalent=False, held=False, unknown=False, actions=[]),
                     route=None, effects_unknown=False)
        facts.update(changes)
        return facts

    def test_tests_obligations_leave_candidate_green_to_the_code_gate(self):
        obligations = review_obligations('tests', 'slice-01', True, False)
        self.assertTrue(any('exact predecessor revision' in item for item in obligations['now']))
        self.assertTrue(any('Candidate GREEN' in item and 'Do not request' in item for item in obligations['later']))
        self.assertFalse(any('Candidate GREEN' in item for item in obligations['now']))

    def test_preflight_before_seats(self):
        finding = dict(code='proof_missing', field='proof', reason='', remedy='rebind', candidates=[])
        status = review_status(self.facts(preflight=dict(ready=False, findings=[finding])))
        self.assertEqual((status['next']['action'], status['next']['command'][:2]), ('rebind', ['round', 'create']))

    def test_only_the_review_budget_escalates_a_review(self):
        exhausted = dict(exhausted=True, haltEquivalent=True, held=False, unknown=False, actions=['ask', 'exhausted'])
        status = review_status(self.facts(retry=exhausted))
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']),
                         ('exhausted', 'owner', True))
        unknown = dict(exhausted=False, haltEquivalent=False, held=True, unknown=True, actions=['hold'])
        self.assertEqual(review_status(self.facts(retry=unknown))['next']['action'], 'reconcile')
        self.assertEqual(review_status(self.facts())['next']['action'], 'prepare')
        held = review_status(self.facts(effects_unknown=True))['next']
        self.assertEqual((held['action'], held['canBlock']), ('hold', True))

    def test_a_continuation_whose_seat_did_not_stall_keeps_its_route_on_a_halted_budget(self):
        # ADR-035: preparation admits the live original without a reservation while its seat has not stalled in
        # this round, so the status keeps its route, halted or exhausted; a fresh-session route still escalates.
        route = dict(round='round.md', action='prepare', canBlock=False, attempt=2, writer='context',
                     excludeWriters=[], reason='Verified the settled contextual session.')
        for exhausted in (False, True):
            retry = dict(exhausted=exhausted, haltEquivalent=True, held=False, unknown=False,
                         actions=['ask', 'exhausted'] if exhausted else ['repair', 'ask', 'upgrade'],
                         continuationExempt=True)
            with self.subTest(exhausted=exhausted):
                self.assertEqual(review_status(self.facts(retry=retry, route=route))['next']['action'], 'prepare')
                stalled = dict(retry, continuationExempt=False)
                self.assertEqual(review_status(self.facts(retry=stalled, route=route))['next']['action'],
                                 'exhausted' if exhausted else 'retry')
                fresh = dict(route, writer=None)
                self.assertEqual(review_status(self.facts(retry=retry, route=fresh))['next']['action'],
                                 'exhausted' if exhausted else 'retry')

    def test_a_disputed_verdicts_new_round_with_the_original_keeps_its_route(self):
        # The continuation comes from the disputed rejection, not the contextual route: it is still exempt.
        seats = {'contextual-a': dict(state='accepted', verdict='REQUEST_CHANGES', assignment='a', attempt=1)}
        opening = dict(action='open_round', actor='coordinator', canBlock=False, reason='Disputed.',
                       command=['round', 'create'], writer='context', seats=['contextual-a', 'fresh-b'])
        retry = dict(exhausted=False, haltEquivalent=True, held=False, unknown=False,
                     actions=['repair', 'ask', 'upgrade'], continuationExempt=True)
        status = review_status(self.facts(seats=seats, rejection=opening, retry=retry))
        self.assertEqual(status['next']['action'], 'open_round')
        rereview = dict(opening, action='rereview', writer=None)
        self.assertEqual(review_status(self.facts(seats=seats, rejection=rereview, retry=retry))['next']['action'],
                         'retry')
