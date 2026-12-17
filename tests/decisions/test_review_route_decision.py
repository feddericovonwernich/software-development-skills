"""What is the next legal route for a missing contextual review? (#63)

The objective projection recommends a route, `dispatch prepare` admits a
dispatch for it, and `review resolve` decides whether that dispatch may start.
Both the recommendation and the resolver ask the GateRound aggregate
(delivery/gate/model.py) for the route (ADR-004). Prepare stays permissive:
the resolver admits a dispatch before anything is launched.
"""
import sys

from support.cli import FACTORY
from support.review import ReviewFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.gate import contextual_recommendation as _contextual_recommendation


class ReviewRouteDecisionTest(ReviewFixture):
    def prepare(self, writer, attempt):
        return self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', f'review-{attempt}',
                            '--writer', writer, '--attempt', str(attempt), '--body', self.body)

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

        # A dispatch against the recommendation is still prepared, and the resolver holds it.
        self.current = self.prepare(launch['name'], 2)
        self.assertIn('fresh contextual writer', self.resolve('hold')['reason'])
        # Following the recommendation starts the replacement.
        self.current = self.prepare('other', 3)
        self.resolve('replace')

    def test_a_live_original_reviewer_cannot_continue_in_its_own_round(self):
        route = dict(action='continue', writer='original', round='later', reason='Verified the settled contextual session',
                     predecessor='context', previous_round=3, used_writers=['context'])
        same = _contextual_recommendation('round-03', dict(round=3), dict(attempt=1), route)
        self.assertEqual(same['action'], 'hold')
        later = _contextual_recommendation('round-04', dict(round=4), None, route)
        self.assertEqual((later['action'], later['writer'], later['attempt']), ('prepare', 'context', 1))
