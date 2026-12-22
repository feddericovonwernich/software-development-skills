"""What is the next legal route for a missing contextual review? (#63)

The objective projection recommends a route, `dispatch prepare` admits a
dispatch for it, and `review resolve` decides whether that dispatch may start.
All three ask the GateRound aggregate (delivery/gate/model/series.py) for the
route (ADR-004). Prepare refuses, from the ledger alone, a dispatch that no
route could admit; the resolver holds one the current route does not admit,
with its cause, required action and settlement eligibility (ADR-019).
"""
import json
from pathlib import Path
import sys

from support.cli import FACTORY
from support.handoff import metadata
from support.review import ReviewFixture, agent

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.gate import contextual_recommendation as _contextual_recommendation


class ReviewRouteDecisionTest(ReviewFixture):
    def prepare(self, attempt, *, review=None, assignment=None, **expected):
        return self.factory('dispatch', 'prepare', review or self.review, 'contextual-a', '--assignment',
                            assignment or f'review-{attempt}', '--attempt', str(attempt), '--body', self.body,
                            **expected)

    def named(self, writer, attempt, *, review=None, assignment=None, **expected):
        """A contextual dispatch an earlier release prepared under a writer its caller chose (prepare_named)."""
        return self.prepare_named(('dispatch', 'prepare', review or self.review, 'contextual-a', '--assignment',
                                   assignment or f'review-{attempt}', '--attempt', str(attempt), '--body', self.body),
                                  writer, **expected)

    def assignments(self, review):
        return [(item['assignment'], item['attempt']) for item in metadata(review)['assignments']
                if item['role'] == 'contextual-a']

    def test_retired_contextual_reviewer_after_an_approving_fresh_review(self):
        self.predecessor(finish=False)
        launch = self.launch
        self.factory('execution', 'retire', launch['dispatch'], '--execution-id', launch['execution_id'],
                     '--generation', str(launch['generation']), '--authorized', '--writer-inactive', '--reason', 'Stopped')
        self.factory('dispatch', 'settle', launch['dispatch'], '--authorized', '--writer-inactive',
                     '--reason', 'No publication')
        self.publish(self.review, 'fresh-b', self.evidence)

        recovery, = self.factory('objective', 'inspect', self.record, 'ac1')['reviewRecovery']
        # The projection names the route the resolver will admit: this round, a fresh writer.
        self.assertEqual((recovery['round'], recovery['action'], recovery['attempt'], recovery['writer']),
                         (str(self.review), 'prepare', 2, None))
        self.assertEqual(recovery['excludeWriters'], [launch['name']])

        # A dispatch an earlier release prepared against the recommendation, for the retired original, is refused before
        # the round registers it (ADR-019).
        before = self.assignments(self.review)
        self.named(launch['name'], 2, status=1, violation='writer_mismatch')
        self.assertEqual(self.assignments(self.review), before)
        # Preparation follows the recommendation: the factory names the replacement after the lane's sessions, never
        # the retired original (ADR-044), and the resolver starts it.
        self.current = self.prepare(2)
        self.assertEqual(self.current['writer'], 'dem-t-001-arch-a-2')
        self.assertNotIn(self.current['writer'], recovery['excludeWriters'])
        self.resolve('replace')

    def test_a_retired_reviewer_still_observed_working_is_never_named_again(self):
        # A retired original can only be replaced, whatever its runtime shows while it winds down: the factory names a
        # fresh session, not the retired one a route that waits on it would point at (ADR-044).
        self.predecessor(live=True, finish=False)
        launch = self.launch
        self.factory('execution', 'retire', launch['dispatch'], '--execution-id', launch['execution_id'],
                     '--generation', str(launch['generation']), '--authorized', '--writer-inactive', '--reason', 'Stopped')
        self.factory('dispatch', 'settle', launch['dispatch'], '--authorized', '--writer-inactive',
                     '--reason', 'No publication')
        self.publish(self.review, 'fresh-b', self.evidence)
        self.observe(*self.coordinators, self.producer, agent(self.pane, self.session, launch['name'], 'working', self.root))
        # Every consumer of the series asks the same continuability: retry reservation and status see a fresh session
        # (original_continues), the reservation check no continuing assignment, and preparation names a fresh one.
        from factorylib._layout import layout
        from factorylib.cli import _review_continuation as series
        from factorylib.delivery.ticket import read_brief
        opened = layout('open', str(self.record))
        brief, _ = read_brief(Path(opened['ticket_run']))
        answers = [series.original_continues(opened, brief, 'architecture', 'ticket'),
                   series.continuing_assignment(opened, brief, 'architecture', 'ticket'),
                   series.continuing_writer(opened, brief, 'architecture', 'ticket')]
        self.assertEqual(answers, [False, None, None])
        self.current = self.prepare(2)
        self.assertEqual(self.current['writer'], 'dem-t-001-arch-a-2')

    def test_a_live_original_reviewer_reassesses_in_the_next_round(self):
        route = dict(action='continue', writer='original', round='later', reason='Verified the settled contextual session',
                     predecessor='context', previous_round=3, previous_assignment='review-first', used_writers=['context'])
        same = _contextual_recommendation('round-03', dict(round=3, binding='b' * 64), dict(attempt=1), route)
        self.assertEqual((same['action'], same['nextRound'], same['binding'], same['writer'], same['excludeAssignments'],
                          same['seats'], same['canBlock']),
                         ('open_round', 4, 'b' * 64, 'context', ['review-first'], ['contextual-a', 'fresh-b'], False))
        later = _contextual_recommendation('round-04', dict(round=4, binding='b' * 64), None, route)
        self.assertEqual((later['action'], later['writer'], later['attempt']), ('prepare', 'context', 1))

    def test_objective_prepare_and_resolver_agree_on_a_live_original(self):
        """#63 item 3: a same-round attempt for a healthy A is refused, and the next round continues it."""
        self.predecessor(live=True)
        self.publish(self.review, 'fresh-b', self.evidence)
        # The original cannot continue on its own round, and while it continues the factory names A's next dispatch
        # after it (ADR-044): an attempt there is refused before the dispatch exists, under any assignment, so no
        # contextual seat is left outstanding to recover.
        before = self.assignments(self.review)
        self.prepare(2, status=1, violation='round_order')
        self.prepare(2, assignment='review-other', status=1, violation='round_order')
        self.assertEqual(self.assignments(self.review), before)
        # So no contextual seat is left outstanding to recover. (A fresh writer an earlier release prepared on this round
        # is held as round_order by the same admit_contextual: tests/delivery/test_gate_series.py.)
        self.assertEqual(self.factory('objective', 'inspect', self.record, 'ac1')['reviewRecovery'], [])
        # A's disputed rejection is reassessed by the live original: the objective names the next round (ADR-017).
        self.factory('review', 'dispose', self.review, '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'disputed_scope', '--reason', 'Belongs to the code gate', '--finding', 'F1')
        review, = self.factory('objective', 'inspect', self.record, 'ac1')['reviews']
        recovery, binding = review['next'], metadata(self.review)['binding']
        self.assertEqual((recovery['action'], recovery['nextRound'], recovery['writer'], recovery['binding'],
                          recovery['excludeAssignments']),
                         ('open_round', 4, self.launch['name'], binding, ['review-first']))
        # Following it: the next round on the same binding, the original writer, a distinct assignment.
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        following = self.bound_review('architecture', 'ticket', recovery['nextRound'], 'full', inputs, originals)
        self.assertEqual(metadata(following)['binding'], binding)
        self.prepare(1, review=following, assignment='review-first', status=1, violation='assignment_reused')
        self.current = self.prepare(1, review=following, assignment='review-again')
        self.assertEqual(self.current['writer'], recovery['writer'])
        self.resolve('continue')
