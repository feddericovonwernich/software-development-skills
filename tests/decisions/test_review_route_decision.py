"""What is the next legal route for a missing contextual review? (#63)

The objective projection recommends a route, `dispatch prepare` admits a
dispatch for it, and `review resolve` decides whether that dispatch may start.
After the contextual reviewer is retired without a verdict and fresh-b approves,
the three disagree about whether the original writer may continue.
"""
from support.review import ReviewFixture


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
        # The projection names the round and the attempt, but not that the writer must change.
        self.assertEqual((recovery['round'], recovery['action'], recovery['attempt']), (str(self.review), 'prepare', 2))
        self.assertIn('on this round', recovery['reason'])

        # Preparing it with the original contextual writer is accepted...
        self.current = self.prepare(launch['name'], 2)
        # ...and only then refused: the route needs a fresh contextual writer.
        self.assertIn('fresh contextual writer', self.resolve('hold')['reason'])

        self.current = self.prepare('other', 3)
        self.resolve('replace')
