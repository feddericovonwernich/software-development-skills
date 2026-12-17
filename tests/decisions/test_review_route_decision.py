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
from support.review import ReviewFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.gate import contextual_recommendation as _contextual_recommendation


class ReviewRouteDecisionTest(ReviewFixture):
    def prepare(self, writer, attempt, *, review=None, assignment=None, **expected):
        return self.factory('dispatch', 'prepare', review or self.review, 'contextual-a',
                            '--assignment', assignment or f'review-{attempt}', '--writer', writer,
                            '--attempt', str(attempt), '--body', self.body, **expected)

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

        # A dispatch against the recommendation is refused before it exists (ADR-019).
        before = self.assignments(self.review)
        self.prepare(launch['name'], 2, status=1, violation='writer_mismatch')
        self.assertEqual(self.assignments(self.review), before)
        # Following the recommendation starts the replacement.
        self.current = self.prepare('other', 2)
        self.resolve('replace')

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
        # The original writer cannot continue on its own round: refused before the dispatch exists.
        self.prepare('context', 2, status=1, violation='round_order')
        # A fresh writer could replace A if it were gone, so prepare admits it; the live A holds it.
        self.current = self.prepare('other', 2)
        held = self.resolve('hold')
        self.assertEqual((held['cause'], held['required_action']), ('round_order', 'open_round'))
        self.assertNotIn('reconcile', held['reason'])
        self.assertTrue(held['settlement']['eligible'], held)
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Prepared on the wrong round')

        recovery, = self.factory('objective', 'inspect', self.record, 'ac1')['reviewRecovery']
        binding = metadata(self.review)['binding']
        self.assertEqual((recovery['action'], recovery['nextRound'], recovery['writer'], recovery['binding']),
                         ('open_round', 4, 'context', binding))
        # Following it: the next round on the same binding, the original writer, a distinct assignment.
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        following = self.bound_review('architecture', 'ticket', recovery['nextRound'], 'full', inputs, originals)
        self.assertEqual(metadata(following)['binding'], binding)
        self.prepare('context', 1, review=following, assignment='review-first', status=1, violation='assignment_reused')
        self.current = self.prepare('context', 1, review=following, assignment='review-again')
        self.resolve('continue')
