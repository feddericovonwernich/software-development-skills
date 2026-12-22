"""A review lane whose strategy attempt resolved takes its next review as verified progress (#187, ADR-041).

The retry sequence of the issue, on an architecture decision: contextual Reviewer A stalls twice, and its one different
strategy works: A approves and its verdict is accepted (strategy, prepared, resolved). Fresh Reviewer B asks for one
missing record; the decision is rebound with that evidence only, and B approves the new binding. A must review the new
binding too. That review is a new obligation after a verified resolution, not another equivalent stalled launch: A's
original continues on the same pin, without the owner. The round's counts stay spent, so a later stall, with A's
strategy spent and its capability slot out of reach, stops the lane for the owner.

The issue's run was on a staged code slice. The decision this change adds reads only the lane's retry ledger and its
accepted verdicts, never the gate: the staged code checks (revision, GREEN proof, source snapshot) are the round's and
the gate check's, unchanged, and tested with them.
"""
import json
import os
from pathlib import Path

from support.handoff import metadata
from support.review import ReviewFixture

LINT = '$ pnpm exec eslint --max-warnings 0 .\nexit 0\n'


class ResolvedReviewProgressTest(ReviewFixture):
    def test_the_next_review_follows_the_resolution_on_the_same_pin(self):
        self.resolved()
        first = dict(assignment='review-first', attempt=1, dispatch=self.launch['dispatch'])
        status = self._status()
        budget = status['budgets']['contextual-a']['retry']
        self.assertEqual((budget['haltEquivalent'], budget['resolvedProgress']), (True, True))
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']),
                         ('prepare', 'coordinator', False))
        self.assertNotIn('resetAction', status['next'])
        self.assertEqual(status['seats']['fresh-b']['verdict'], 'APPROVED')
        # A's verdict on the earlier binding does not approve this one: both seats are still required.
        binding = ('--binding', metadata(self.new_review)['binding'])
        self.factory('gate', 'check', self.new_review, *binding, status=1, violation='review_seats')
        inspected = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((inspected['roundStalls'], inspected['strategiesUsed'], inspected['upgradesUsed'],
                          inspected['haltEquivalent'], inspected['resolvedAttempt'], inspected['resolvedProgress']),
                         (2, 1, 0, True, first, True))
        # The progress needs a new identity, as a reservation does: one some round registered would settle it.
        self._continuation('fresh-b-1', 1, status=1, violation='assignment_reused')
        # Preparation admits A's continuation, naming the resolution it follows.
        self.current = self._continuation('review-again', 1)
        prepared = self.factory('retry', 'inspect', self.record, 'review')['records'][-1]
        self.assertEqual((prepared['disposition'], prepared['verified_progress'], prepared['resolution'],
                          prepared['continuation']), ('prepared', True, first, True))
        # One dispatch per resolution: another preparation waits on this attempt.
        self._continuation('review-other', 2, status=1, violation='retry_held')
        # Interrupted before its reservation, the route is resolved again, and the same original continues.
        self.resolve('continue')

        def interrupted(decision):
            # Resumed after its reservation, nothing is submitted twice: the route holds the launch, and the
            # reservation is not taken again.
            resumed = self.factory('review', 'resolve', self.current['dispatch'])
            self.assertEqual(resumed['action'], 'hold')
            self.assertIn('do not submit again', resumed['reason'])
            self.reserve(decision, status=1, violation='review_held')

        self.approve_continuation(self.continue_active(interrupted))
        self._retry('review-again', 1, 'resolved', '--reason', 'Verdict accepted')
        self.factory('gate', 'check', self.new_review, *binding)
        self.assertEqual([review for review in self.factory('objective', 'inspect', self.record)['reviews']
                          if review['round'] == str(self.new_review)], [])
        # History is kept: the round's stalls and strategy stay spent, and the new resolution replaces the first.
        inspected = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((inspected['roundStalls'], inspected['strategiesUsed'], inspected['totalStalls'],
                          inspected['resolvedAttempt']),
                         (2, 1, 2, dict(assignment='review-again', attempt=1, dispatch=self.current['dispatch'])))

    def test_a_stall_after_the_resolution_stops_the_lane_for_the_owner(self):
        # Rebinding without verified progress waives nothing: A's attempt on the new binding stalls, so the lane is
        # halted again with its strategy spent, and the owner decides (ADR-040), on this binding and the next.
        self.resolved()
        dispatch = self._continuation('review-again', 1)['dispatch']
        # An ambiguous claim holds the lane first.
        self._retry('review-again', 1, 'unknown')
        self.assertFalse(self._status()['budgets']['contextual-a']['retry'].get('resolvedProgress'))
        self._continuation('review-other', 2, status=1, violation='retry_held')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Host failed')
        self._retry('review-again', 1, 'stalled')
        self.owner_stop()
        self._continuation('review-third', 2, status=1, violation='retry_halted')
        self.rebind(5, attempt=3)
        self.owner_stop()
        self._continuation('review-fourth', 3, status=1, violation='retry_halted')

    def test_a_verdict_accepted_before_the_halt_is_no_progress(self):
        # A approves on an ordinary dispatch, so the ledger records nothing; after the rebind A stalls twice, and the
        # earlier verdict is recorded as resolved. The halted budget never admitted it: no progress, and the round's
        # strategy is still the next step.
        self.predecessor(live=True, prerequisite='review', verdict='APPROVED')
        self.rebind(b_verdict='APPROVED')
        self._stalls('stall-1', 'stall-2')
        self._retry('review-first', 1, 'resolved', '--reason', 'Verdict accepted')
        inspected = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((inspected['haltEquivalent'], inspected['strategiesUsed'], inspected['resolvedAttempt'],
                          inspected['resolvedProgress']), (True, 0, None, False))
        status = self._status()
        self.assertFalse(status['budgets']['contextual-a']['retry']['resolvedProgress'])
        self.assertEqual(status['next']['action'], 'retry')
        self._continuation('stall-3', 3, status=1, violation='retry_halted')

    def test_changed_evidence_refuses_the_preparation(self):
        # The progress admits the lane's next review of the binding as captured, never of changed evidence.
        self.resolved()
        target = self.delivery / self.lint['path']
        os.chmod(target, 0o644)
        target.write_text('exit 1\n')
        self._continuation('review-again', 1, status=1, violation='digest_mismatch')

    def owner_stop(self):
        status = self._status()
        self.assertFalse(status['budgets']['contextual-a']['retry']['resolvedProgress'])
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['lane']['stop']),
                         ('exhausted', 'owner', 'unreachable'))

    def resolved(self):
        """A's strategy approves the decision; B asks for one missing record. The decision is then rebound with that
        evidence only, and B approves the new binding."""
        self.predecessor(live=True, prerequisite='review', prior_stalls=2, strategy=True, verdict='APPROVED')
        self._retry('review-first', 1, 'resolved', '--reason', 'Verdict accepted')
        self.rebind()

    def rebind(self, number=4, *, attempt=2, b_verdict='REQUEST_CHANGES'):
        """Rebind the decision with one more evidence record, after B's verdict on the current round, and have B
        approve the new binding."""
        current = getattr(self, 'new_review', self.review)
        if current is self.review:
            self.publish(self.review, 'fresh-b', self.evidence, prerequisite='review-b', reserve=True, verdict=b_verdict)
        inputs = json.loads(Path(metadata(current)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        source = self.root / f'lint-{number}.log'
        source.write_text(LINT)
        self.lint = self.factory('evidence', 'capture', self.record, source,
                                 (current.parent / f'evidence/lint-{number}.log').relative_to(self.delivery))
        inputs['evidence'] = [*inputs.get('evidence', []), {key: self.lint[key] for key in ('path', 'sha256')}]
        self.new_review = self.bound_review('architecture', 'ticket', number, 'full', inputs, originals)
        self.publish(self.new_review, 'fresh-b', self.evidence, prerequisite='review-b', attempt=attempt, reserve=True)
