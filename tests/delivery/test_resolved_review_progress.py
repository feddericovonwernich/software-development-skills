"""A review lane whose strategy attempt resolved takes its next required review as verified progress (#187, ADR-041).

The sequence of the issue: contextual Reviewer A stalls twice, and its one different strategy works: A approves and
its verdict is accepted (strategy, prepared, resolved). Fresh Reviewer B asks for one missing record; the decision is
rebound with that evidence only, and B approves the new binding. A must review the new binding too. That review is a
new obligation after a verified resolution, not another equivalent stalled launch: A's original continues on the same
pin, without the owner. The round's counts stay spent, so a later stall still stops the lane for the owner.
"""
import json
from pathlib import Path

from support.handoff import metadata
from support.review import ReviewFixture

LINT = '$ pnpm exec eslint --max-warnings 0 .\nexit 0\n'


class ResolvedReviewProgressTest(ReviewFixture):
    def test_the_next_review_follows_the_resolution_on_the_same_pin(self):
        self.resolved()
        status = self._status()
        budget = status['budgets']['contextual-a']['retry']
        self.assertEqual((budget['haltEquivalent'], budget['resolvedProgress']), (True, True))
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']),
                         ('prepare', 'coordinator', False))
        self.assertNotIn('resetAction', status['next'])
        self.assertEqual(status['seats']['fresh-b']['verdict'], 'APPROVED')
        inspected = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((inspected['roundStalls'], inspected['strategiesUsed'], inspected['upgradesUsed'],
                          inspected['haltEquivalent'], inspected['resolvedAttempt'], inspected['resolvedProgress']),
                         (2, 1, 0, True, dict(assignment='review-first', attempt=1), True))
        # Preparation admits A's continuation, naming the resolution it follows.
        self.current = self._continuation('review-again', 1)
        prepared = self.factory('retry', 'inspect', self.record, 'review')['records'][-1]
        self.assertEqual((prepared['disposition'], prepared['verified_progress'], prepared['resolution'],
                          prepared['continuation']),
                         ('prepared', True, dict(assignment='review-first', attempt=1), True))
        # One dispatch per resolution: another preparation waits on this attempt.
        self._continuation('review-other', 2, status=1, violation='retry_held')
        # Interrupted before its reservation, the route is resolved again, and the same original continues.
        self.resolve('continue')
        launch = self.continue_active()
        # Resumed after it, nothing is submitted twice: the route holds the launch for reconciliation.
        resumed = self.factory('review', 'resolve', self.current['dispatch'])
        self.assertEqual(resumed['action'], 'hold')
        self.assertIn('do not submit again', resumed['reason'])
        self.approve_continuation(launch)
        self._retry('review-again', 1, 'resolved', '--reason', 'Verdict accepted')
        self.factory('gate', 'check', self.new_review, '--binding', metadata(self.new_review)['binding'])
        self.assertEqual([review for review in self.factory('objective', 'inspect', self.record)['reviews']
                          if review['round'] == str(self.new_review)], [])
        # History is kept: the round's stalls and strategy stay spent, and the new resolution replaces the first.
        inspected = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((inspected['roundStalls'], inspected['strategiesUsed'], inspected['totalStalls'],
                          inspected['resolvedAttempt']), (2, 1, 2, dict(assignment='review-again', attempt=1)))

    def test_a_stall_after_the_resolution_stops_the_lane_for_the_owner(self):
        # Rebinding without verified progress waives nothing: A's attempt on the new binding stalls, so the lane is
        # halted again with its strategy spent, and the owner decides (ADR-040).
        self.resolved()
        dispatch = self._continuation('review-again', 1)['dispatch']
        # An ambiguous claim holds the lane first.
        self._retry('review-again', 1, 'unknown')
        self.assertFalse(self._status()['budgets']['contextual-a']['retry'].get('resolvedProgress'))
        self._continuation('review-other', 2, status=1, violation='retry_held')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Host failed')
        self._retry('review-again', 1, 'stalled')
        status = self._status()
        self.assertFalse(status['budgets']['contextual-a']['retry']['resolvedProgress'])
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['lane']['stop']),
                         ('exhausted', 'owner', 'unreachable'))
        self._continuation('review-third', 2, status=1, violation='retry_halted')

    def resolved(self):
        """A's strategy approves the decision and B approves it too; the decision is then rebound with one more
        evidence record only, and B approves the new binding."""
        self.predecessor(live=True, prerequisite='review', prior_stalls=2, strategy=True, verdict='APPROVED')
        self._retry('review-first', 1, 'resolved', '--reason', 'Verdict accepted')
        self.publish(self.review, 'fresh-b', self.evidence, prerequisite='review-b', reserve=True)
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        source = self.root / 'lint.log'
        source.write_text(LINT)
        lint = self.factory('evidence', 'capture', self.record, source,
                            (self.review.parent / 'evidence/lint.log').relative_to(self.delivery))
        inputs['evidence'] = [*inputs.get('evidence', []), {key: lint[key] for key in ('path', 'sha256')}]
        self.new_review = self.bound_review('architecture', 'ticket', 4, 'full', inputs, originals)
        self.publish(self.new_review, 'fresh-b', self.evidence, prerequisite='review-b', attempt=2, reserve=True)
