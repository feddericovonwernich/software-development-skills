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


class ReservedSeatStatusTest(unittest.TestCase):
    """ADR-034: a pending reservation selects its seat's dispatch, but never overrides the contextual resolver."""

    def facts(self, seats, pending, route=None):
        retry = dict(round=1, roundStalls=2, haltEquivalent=True, exhausted=False, held=True, unknown=False,
                     actions=['continue', 'hold'], pending=pending)
        return dict(record='/r/record.md', round='/r/round.md', number=3, gate='architecture', scope='ticket',
                    mode='full', binding='b' * 64, seats=seats, approval={'approved': False},
                    preflight={'ready': True, 'findings': []}, prerequisite='review', retry=retry, route=route)

    def test_the_contextual_route_decides_a_reservation_for_its_own_seat(self):
        pending = dict(assignment='a-3', attempt=3, seat='architectureReviewerA', dispatch='/r/a.md')
        seats = {'contextual-a': dict(state='prepared', dispatch='/r/a.md', assignment='a-3', attempt=3)}
        route = dict(action='request_decision', reason='Confirm inactivity', canBlock=True, dispatch='/r/a.md')
        step = review_status(self.facts(seats, pending, route))['next']
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('request_decision', 'owner', True))
        # Without a route, the prepared reserved dispatch is launched.
        self.assertEqual(review_status(self.facts(seats, pending))['next']['action'], 'launch')

    def test_a_reservation_for_another_seat_comes_first(self):
        pending = dict(assignment='b-3', attempt=3, seat='architectureReviewerB')
        step = review_status(self.facts({}, pending))['next']
        self.assertEqual((step['action'], step['command'][3]), ('prepare', 'fresh-b'))
