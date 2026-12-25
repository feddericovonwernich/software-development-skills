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
from factorylib.cli._review_status import seat
from factorylib.delivery.gate import obligations_footer, review_obligations, review_status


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

        self.publish(review, 'fresh-b', self.evidence, prerequisite='ac1-review-b')
        status, = self.inspect()['reviews']
        # The authoritative budgets are the reviewers' prerequisites, not the producers', one per seat (ADR-035).
        self.assertEqual((status['prerequisite'], status['retry']['exhausted']), ('ac1-review-b', False))
        self.assertEqual({role: budget['prerequisite'] for role, budget in status['budgets'].items()},
                         {'contextual-a': None, 'fresh-b': 'ac1-review-b'})
        self.assertEqual((status['seats']['fresh-b']['state'], status['seats']['fresh-b']['verdict']),
                         ('accepted', 'APPROVED'))
        # B approved and A has no dispatch: the contextual route is the next action, and reviewRecovery is derived from it.
        data = self.inspect()
        self.assertEqual(data['reviewRecovery'], [status['route']])
        self.assertEqual((status['next']['action'], status['route']['action']), ('prepare', 'prepare'))

        self.publish(review, 'contextual-a', self.evidence, prerequisite='ac1-review')
        # An approved round has nothing left to review.
        self.assertEqual(self.inspect()['reviews'], [])

    def test_the_packet_states_the_gate_obligations_and_the_artifact_by_digest(self):
        review = self.review_round('architecture', 'full')
        dispatch = Path(self.factory('dispatch', 'prepare', review, 'fresh-b', '--assignment', 'b-1', '--attempt', '1',
                                     '--body', self.root / 'body.md')['dispatch'])
        item, = metadata(review)['assignments']
        # Historical ledgers could record submission without a separate launch claim.
        self.assertEqual(seat(review, dict(item, launch_state='submitted'))['state'], 'active')
        text = dispatch.read_text()
        self.assertIn('## Review obligations', text)
        self.assertIn('Tests and implementation: their own gates decide them.', text)
        (path, label), = metadata(dispatch)['artifact_roles'].items()
        self.assertIn('sha256 ', label)
        self.assertNotIn(path, label)


class ReviewStatusModelTest(unittest.TestCase):
    """The branches no CLI history reaches any more: a binding the preflight refuses, and an exhausted budget."""

    def facts(self, budget=None, role='contextual-a', **changes):
        retry = dict(exhausted=False, haltEquivalent=False, held=False, unknown=False, actions=[])
        facts = dict(record='layout.json', round='round.md', number=3, gate='tests', scope='slice-01', mode='full',
                     binding='b' * 64, seats={}, approval=dict(approved=False, failure=None),
                     preflight=dict(ready=True, findings=[]), prerequisite='slice-01-review', retry=retry,
                     budgets={'contextual-a': dict(prerequisite='slice-01-review-a', retry=retry),
                              'fresh-b': dict(prerequisite='slice-01-review-b', retry=retry)},
                     route=None, effects_unknown=False)
        if budget is not None:
            facts['budgets'][role] = dict(facts['budgets'][role], retry=budget)
        facts.update(changes)
        return facts

    def test_each_decision_states_what_it_decides_now_and_what_it_leaves(self):
        green, whole, own = 'Candidate GREEN', 'whole-ticket baseline', 'Only slice slice-01'
        predecessor, checklist = 'exact predecessor revision', 'verifies a checklist'
        for arguments, now, later in (
                (('tests', 'slice-01', True, False), {own, predecessor, whole, 'tests express'}, {green}),
                (('tests', 'ticket', False, False), {'tests express'}, {green}),
                (('tests', 'plan', True, False), {'staged plan'}, {green.replace('C', 'c')}),
                (('code', 'slice-01', True, False), {own, green}, {'Whole-ticket acceptance'}),
                (('code', 'cumulative', True, False), {green}, {'Whole-ticket acceptance'}),
                (('final', 'ticket', False, True), {checklist, 'whole ticket'}, set())):
            with self.subTest(arguments=arguments):
                obligations = review_obligations(*arguments)
                stated = '\n'.join(obligations['now'])
                phrases = {green, whole, own, predecessor, checklist, 'staged plan', 'tests express', 'whole ticket'}
                self.assertEqual({phrase for phrase in phrases if phrase in stated}, now)
                self.assertIn('technical artifact by its role and digest', stated)
                self.assertEqual({phrase for phrase in later if any(phrase in item for item in obligations['later'])}, later)
                if green in later:
                    self.assertTrue(any(green in item and 'Do not request' in item for item in obligations['later']))
                self.assertEqual('Not this decision:' in obligations_footer(obligations), bool(later))

    def test_preflight_before_seats(self):
        finding = dict(code='proof_missing', field='proof', reason='', remedy='rebind', candidates=[])
        status = review_status(self.facts(preflight=dict(ready=False, findings=[finding])))
        self.assertEqual((status['next']['action'], status['next']['command']), (
            'rebind', ['round', 'create', 'layout.json', 'tests', '4', '--scope', 'slice-01']))

    def test_the_next_step_follows_the_seats(self):
        approved = dict(state='accepted', verdict='APPROVED', assignment='a', attempt=1)
        waiting = dict(assignment='b', attempt=2, dispatch='b.md')
        route = dict(action='request_decision', reason='Confirm.', canBlock=True)
        for name, changes, expected in (
                ('settled', dict(seats={'contextual-a': approved, 'fresh-b': dict(waiting, state='settled')}),
                 ('prepare', 'coordinator')),
                ('prepared', dict(seats={'contextual-a': approved, 'fresh-b': dict(waiting, state='prepared')}),
                 ('launch', 'coordinator')),
                ('active', dict(seats={'contextual-a': approved, 'fresh-b': dict(waiting, state='active')}),
                 ('await', 'reviewer')),
                # A verdict counts once it is accepted.
                ('submitted', dict(seats={'contextual-a': approved, 'fresh-b': dict(
                    waiting, state='submitted', verdict='REQUEST_CHANGES')}), ('accept', 'coordinator')),
                ('fresh rejection before A', dict(seats={'fresh-b': dict(approved, verdict='REQUEST_CHANGES')}),
                 ('triage', 'coordinator')),
                ('rejected', dict(seats={'contextual-a': approved, 'fresh-b': dict(approved, verdict='BLOCKED')}),
                 ('triage', 'coordinator')),
                ('approved seats of a round its check refuses', dict(seats={
                    'contextual-a': approved, 'fresh-b': approved}), ('reconcile', 'coordinator')),
                ('historical reviewer', dict(route=route), ('request_decision', 'owner')),
                ('historical reviewer under a held dispute', dict(route=dict(route, action='hold'), disputeBound=True),
                 ('hold', 'coordinator')),
                ('unknown effect under a held dispute', dict(effects_unknown=True, disputeBound=True),
                 ('hold', 'coordinator'))):
            with self.subTest(name):
                status = review_status(self.facts(**changes))
                step = status['next']
                self.assertEqual((step['action'], step['actor']), expected)
                if expected[0] == 'triage':
                    self.assertEqual((status['rejected'], step['canBlock']), (['fresh-b'], False))
        seats = {'contextual-a': approved, 'fresh-b': approved}
        refused = dict(approved=False, failure=dict(message='Reviewers must be distinct'))
        self.assertIn('Reviewers must be distinct', review_status(self.facts(seats=seats, approval=refused))['next']['reason'])

    def test_a_held_series_holds_only_its_own_seat(self):
        held = dict(self.facts()['retry'], seriesHeld='missing native settlement')
        step = review_status(self.facts(held))['next']
        self.assertEqual((step['action'], step['command'][3]), ('prepare', 'fresh-b'))
        self.assertIn('contextual-a waits: missing native settlement', step['reason'])
        seats = {'fresh-b': dict(state='active', assignment='b', attempt=1)}
        self.assertEqual(review_status(self.facts(held, seats=seats))['next']['action'], 'reconcile')
        # A seat never dispatched has no budget yet: its command leaves the prerequisite to name.
        facts = self.facts()
        facts['budgets']['contextual-a'] = dict(prerequisite=None, retry=None)
        step = review_status(facts)['next']
        self.assertEqual(step['action'], 'prepare')
        self.assertNotIn('waits', step['reason'])
        self.assertIn('PREREQUISITE', step['command'])

    def test_a_lane_stops_only_while_its_own_budget_does(self):
        route = dict(round='round.md', action='prepare', canBlock=False, attempt=2, writer='context', reason='Settled.')
        stale = dict(dispatch='a.md', round='round-02/round.md', assignment='a-2', attempt=2)
        spent = dict(exhausted=False, haltEquivalent=True, held=False, unknown=False, actions=['repair', 'ask'],
                     reservable=False, strategiesUsed=1)
        for name, change, action in (
                ('spent', {}, 'exhausted'), ('not halted', {'haltEquivalent': False}, 'prepare'),
                ('a strategy reserved', {'held': True}, 'prepare'),
                ('not halted, on a held series', {'haltEquivalent': False, 'reservable': None}, 'prepare'),
                ('a strategy reserved, on a held series', {'held': True, 'reservable': None}, 'prepare'),
                ('halted, on a held series', {'reservable': None}, 'reconcile'),
                ('verified progress', {'exhausted': True, 'resolvedProgress': True}, 'prepare'),
                ('exhausted by its own unrecorded attempt', {'exhausted': True, 'staleAttempt': stale}, 'exhausted')):
            with self.subTest(name):
                self.assertEqual(review_status(self.facts(dict(spent, **change), route=route))['next']['action'], action)
        # A lane whose budget offers no strategy to reserve still has its other actions.
        halted = {key: value for key, value in spent.items() if key != 'reservable'}
        seats = {'contextual-a': dict(state='accepted', verdict='APPROVED', assignment='a', attempt=1)}
        self.assertEqual(review_status(self.facts(halted, 'fresh-b', seats=seats))['next']['action'], 'retry')
        # A route for A does not make B's rereview A's.
        rereview = dict(action='rereview', actor='coordinator', canBlock=False, reason='Disputed.',
                        command=['dispatch', 'prepare', 'round.md', 'fresh-b', '--attempt', '2'])
        seats = {'fresh-b': dict(state='accepted', verdict='REQUEST_CHANGES', assignment='b', attempt=1)}
        self.assertEqual(review_status(self.facts(spent, route=route, seats=seats, rejection=rereview))['next']['action'],
                         'rereview')

    def test_only_the_seats_own_budget_escalates_its_review(self):
        exhausted = dict(exhausted=True, haltEquivalent=True, held=False, unknown=False, actions=['ask', 'exhausted'])
        status = review_status(self.facts(exhausted))
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']),
                         ('exhausted', 'owner', True))
        self.assertIn('slice-01-review-a', status['next']['reason'])
        # #185: the owner may renew that lane's budget, and the step names it.
        self.assertEqual((status['next']['resetAction'], status['next']['lane']),
                         ('request_reset', dict(role='contextual-a', prerequisite='slice-01-review-a', stop='exhausted')))
        # Not a lane whose decision the active route no longer has: it is never dispatched again (Astra review of #186).
        off = review_status(self.facts(exhausted, onRoute=False))['next']
        self.assertEqual((off['action'], off['canBlock']), ('exhausted', True))
        self.assertFalse({'resetAction', 'lane'} & off.keys())
        # Nor a lane whose prerequisite, shared before ADR-035, governs another lane: no reset renews it alone.
        facts = self.facts(exhausted)
        facts['budgets']['contextual-a']['renewable'] = False
        shared = review_status(facts)['next']
        self.assertEqual((shared['action'], shared['canBlock']), ('exhausted', True))
        self.assertFalse({'resetAction', 'lane'} & shared.keys())
        self.assertIn('no reset renews it', shared['reason'])
        # ADR-035: B's exhausted budget does not hold A's dispatch, only its own.
        self.assertEqual(review_status(self.facts(exhausted, 'fresh-b'))['next']['action'], 'prepare')
        seats = {'contextual-a': dict(state='accepted', verdict='APPROVED', assignment='a', attempt=1)}
        step = review_status(self.facts(exhausted, 'fresh-b', seats=seats))['next']
        self.assertEqual(step['action'], 'exhausted')
        self.assertIn('slice-01-review-b', step['reason'])
        unknown = dict(exhausted=False, haltEquivalent=False, held=True, unknown=True, actions=['hold'])
        self.assertEqual(review_status(self.facts(unknown, 'fresh-b'))['next']['action'], 'reconcile')
        # The prepare command names the seat's own prerequisite.
        step = review_status(self.facts())['next']
        self.assertEqual(step['action'], 'prepare')
        self.assertIn('slice-01-review-a', step['command'])
        held = review_status(self.facts(effects_unknown=True))['next']
        self.assertEqual((held['action'], held['canBlock']), ('hold', True))

    def test_a_continuing_reviewer_that_spent_its_strategy_goes_to_the_owner(self):
        # A's budget is halted, its strategy is spent, and its capability slot cannot reach the continuing original.
        route = dict(round='round.md', action='prepare', canBlock=False, attempt=2, writer='context',
                     excludeWriters=[], reason='Verified the settled contextual session.')
        spent = dict(exhausted=False, haltEquivalent=True, held=False, unknown=False,
                     actions=['repair', 'ask'], reservable=False, strategiesUsed=1)
        step = review_status(self.facts(spent, route=route))['next']
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('exhausted', 'owner', True))
        self.assertEqual((step['resetAction'], step['lane']['stop']), ('request_reset', 'unreachable'))
        self.assertEqual(review_status(self.facts(dict(spent, reservable=True), route=route))['next']['action'], 'retry')
        # Before the strategy is spent, the strategy is still the coordinator's step.
        self.assertEqual(review_status(self.facts(dict(spent, strategiesUsed=0), route=route))['next']['action'], 'retry')
        # An attempt held from an earlier round is settled before either (opus round 8).
        held = dict(dispatch='round-02/b/dispatch.md', round='round-02/round.md', assignment='b-3', attempt=3)
        stale = review_status(self.facts(dict(spent, staleAttempt=held), route=route))['next']
        self.assertEqual((stale['action'], stale['command']), ('reconcile', ['assignment', 'reconcile', 'round-02/round.md']))
        # So is B's accepted attempt still to record: the owner's stop on A would hide it, and the reset waits on it
        # (Astra review of #186).
        facts = self.facts(spent, route=route)
        facts['budgets']['fresh-b'] = dict(facts['budgets']['fresh-b'], retry=dict(facts['retry'], staleAttempt=dict(
            stale_b := dict(dispatch='b/dispatch.md', round=None, assignment='b-2', attempt=2))))
        peer = review_status(facts)['next']
        self.assertEqual((peer['action'], peer['actor'], peer['canBlock'], peer['command']),
                         ('reconcile', 'coordinator', False, ['retry', 'inspect', 'layout.json', 'slice-01-review-b']))
        self.assertIn(f"attempt 2 of {stale_b['assignment']}", peer['reason'])
        self.assertNotIn('resetAction', peer)
        # A held series is reconciled before either.
        held = review_status(self.facts(dict(spent, reservable=None), route=route))['next']
        self.assertEqual((held['action'], held['canBlock']), ('reconcile', False))
        # A series that cannot be walked is reconciled, with only the strategy left or a strategy already reserved:
        # preparation would refuse the dispatch (opus and astra round 16).
        unwalked = dict(spent, reservable=True, strategiesUsed=0, seriesHeld='missing native settlement')
        for budget in (unwalked, dict(unwalked, held=True, actions=['continue', 'hold'])):
            with self.subTest(held=budget['held']):
                step = review_status(self.facts(budget, route=route))['next']
                self.assertEqual((step['action'], step['actor']), ('reconcile', 'coordinator'))
        # A disputed verdict's new round with the original writer is A's dispatch too.
        seats = {'contextual-a': dict(state='accepted', verdict='REQUEST_CHANGES', assignment='a', attempt=1)}
        opening = dict(action='open_round', actor='coordinator', canBlock=False, reason='Disputed.',
                       command=['round', 'create'], writer='context', seats=['contextual-a', 'fresh-b'])
        self.assertEqual(review_status(self.facts(spent, seats=seats, rejection=opening))['next']['action'], 'exhausted')
        # A rereview of B is held by B's budget only.
        rereview = dict(opening, action='rereview', writer=None,
                        command=['dispatch', 'prepare', 'round.md', 'fresh-b', '--attempt', '2'])
        seats = {'fresh-b': dict(state='accepted', verdict='REQUEST_CHANGES', assignment='b', attempt=1)}
        self.assertEqual(review_status(self.facts(spent, seats=seats, rejection=rereview))['next']['action'],
                         'rereview')
        # Unless the binding's disputes reached the bound through another seat: no reviewer is admitted (astra round
        # 11), so the owner adjudicates; a route that changes the binding stays.
        bound = review_status(self.facts(spent, seats=seats, rejection=rereview, disputeBound=True))['next']
        self.assertEqual((bound['action'], bound['actor'], bound['canBlock']), ('adjudicate', 'owner', True))
        # A prepared reviewer does not launch under it, nor does a contextual hold for it stay the coordinator's
        # (astra round 12).
        prepared = {'contextual-a': dict(state='accepted', verdict='APPROVED', assignment='a', attempt=1),
                    'fresh-b': dict(state='prepared', assignment='b', attempt=3, dispatch='b.md')}
        launch = review_status(self.facts(spent, seats=prepared))['next']['action']
        bound = review_status(self.facts(spent, seats=prepared, disputeBound=True))['next']
        self.assertEqual((launch, bound['action'], bound['canBlock']), ('launch', 'adjudicate', True))
        hold = dict(action='hold', cause='dispute_bound', required_action='adjudicate', reason='Bound.', canBlock=False)
        held = review_status(self.facts(spent, route=hold, disputeBound=True))['next']
        self.assertEqual((held['action'], held['actor']), ('adjudicate', 'owner'))
        correct = dict(rereview, action='correct', command=None)
        for under in (None, hold):
            corrected = self.facts(spent, route=under, seats=seats, rejection=correct, disputeBound=True)
            self.assertEqual(review_status(corrected)['next']['action'], 'correct')
