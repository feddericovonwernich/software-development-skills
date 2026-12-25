"""Impossible contextual dispatches are refused at preparation, and only proven never-submission settles (ADR-019)."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import factory_process
from support.cli import FACTORY
from support.handoff import digest, metadata
from support.review import ReviewFixture


class _Route(ReviewFixture):
    def prepare(self, review, assignment, attempt, **expected):
        return self.factory('dispatch', 'prepare', review, 'contextual-a', '--assignment', assignment,
                            '--attempt', str(attempt), '--body', self.body, **expected)

    def named(self, review, writer, assignment, attempt, **expected):
        """A contextual dispatch an earlier release prepared under a writer its caller chose (prepare_named)."""
        return self.prepare_named(('dispatch', 'prepare', review, 'contextual-a', '--assignment', assignment,
                                   '--attempt', str(attempt), '--body', self.body), writer, **expected)

    def contextual(self, review):
        return [(item['assignment'], item['attempt']) for item in metadata(review)['assignments']
                if item['role'] == 'contextual-a']

    def next_round(self):
        """The next round on the same binding, as the open_round recommendation asks."""
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        return self.bound_review('architecture', 'ticket', 4, 'full', inputs, originals)


class ImpossibleDispatchTest(_Route):
    def test_vf112(self):
        """Settled live A: same-round request, duplicate id and writer mismatch; the later round continues once, as A."""
        self.predecessor(live=True)
        before = self.contextual(self.review)
        self.prepare(self.review, 'reassess', 2, status=1, violation='round_order')
        self.assertEqual(self.contextual(self.review), before)

        following = self.next_round()
        self.prepare(following, 'review-first', 1, status=1, violation='assignment_reused')
        self.assertEqual(self.contextual(following), [])
        # While A continues the factory names its next dispatch after A (ADR-044). An earlier release let its caller name
        # a fresh writer: a fresh writer may replace a lost A, so prepare admits it; the live A holds it as the wrong writer.
        self.current = self.named(following, 'other', 'review-other', 1)
        held = self.resolve('hold')
        self.assertEqual((held['cause'], held['required_action']), ('writer_mismatch', 'continue'))
        self.reserve(held, status=1)
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Prepared for the wrong writer')

        self.current = self.prepare(following, 'review-again', 2)
        self.assertEqual(self.current['writer'], self.launch['name'])
        launch = self.continue_active()
        self.assertEqual((launch['name'], launch['round']), (self.launch['name'], '4'))
        # Continued once: neither the same dispatch nor another continuation can start while it runs.
        self.resolve('hold')
        self.factory('dispatch', 'reserve', launch['dispatch'], '--digest', launch['sha256'], status=1)
        self.prepare(following, 'review-later', 3, status=1, violation='review_held')

    def test_a_lost_original_holds_the_continuation_prepared_for_it(self):
        """The route changes between preparation and launch: the dispatch keeps the writer it was prepared for, so the
        resolver holds it as the wrong writer (ADR-019, ADR-044); prepared again, the replacement takes a fresh name."""
        self.predecessor(live=True)
        following = self.next_round()
        self.current = self.prepare(following, 'review-again', 1)
        self.assertEqual(self.current['writer'], self.launch['name'])
        self.resolve('continue')
        self.process.communicate(timeout=5)
        self.observe(self.producer)
        held = self.resolve('hold')
        self.assertEqual((held['cause'], held['required_action']), ('writer_mismatch', 'replace'))
        self.assertTrue(held['settlement']['eligible'], held)
        self.reserve(held, status=1)
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Prepared for the lost original')
        self.current = self.prepare(following, 'review-other', 2)
        self.assertEqual(self.current['writer'], 'dem-t-001-arch-a-2')
        self.resolve('replace')


class SettlementTest(_Route):
    """VF-113: only a provably never-submitted dispatch settles; one reservation wins; late publication re-routes."""

    @process_policy.real_processes('concurrency')
    def test_vf097_unlaunched_is_eligible_and_a_claim_only_one_reservation_wins_is_not(self):
        self.predecessor(live=True)
        following = self.next_round()
        # A's runtime is ambiguous (two panes claim its session): the dispatch keeps A's name and the resolver holds it.
        self.observe(self.producer, self.reviewer, dict(self.reviewer, pane_id='w2:p9'))
        unlaunched = self.current = self.prepare(following, 'review-other', 1)
        held = self.resolve('hold')
        self.assertEqual(held['settlement'], dict(eligible=True, observed=dict(
            claim=False, host=False, launch_state=None, outcome=False, receipt=False, settled=False,
            execution=held['settlement']['observed']['execution'])))

        self.observe(self.producer, self.reviewer)
        self.current = self.prepare(following, 'review-again', 2)
        decision = self.resolve('continue')
        command = [FACTORY, '--root', self.root, 'dispatch', 'reserve', self.current['dispatch'],
                   '--digest', self.current['sha256'], '--review-token', decision['token']]
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'), ThreadPoolExecutor(2) as pool:
            runs = list(pool.map(lambda _: factory_process.run(command, cwd=self.root, capture_output=True, text=True,
                                                               timeout=30), range(2)))
        self.assertEqual(sorted(run.returncode for run in runs), [0, 1], [run.stdout for run in runs])
        winner, = (json.loads(run.stdout)['data'] for run in runs if run.returncode == 0)
        reserved = self.factory('execution', 'inspect', self.current['dispatch'])
        self.assertEqual((reserved['execution_id'], reserved['state']), (winner['execution_id'], 'reserved'))
        # A claim is ambiguous: the writer may have received it, so it is never eligible to settle as never launched.
        claimed = self.resolve('hold')
        self.assertEqual((claimed['settlement']['eligible'], claimed['settlement']['observed']['claim']), (False, True))
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Ambiguous', status=1, violation='execution_held')
        self.current = unlaunched
        self.factory('dispatch', 'settle', unlaunched['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Held on an ambiguous runtime')

    def test_late_publication_refuses_the_old_token(self):
        self.predecessor(live=True, finish=False)
        dispatch = self.launch['dispatch']
        # While A's execution is open the series is unreconciled: nothing else is prepared.
        self.prepare(self.review, 'retry-first', 2, status=1, violation='review_held')
        self.factory('execution', 'retire', dispatch, '--execution-id', self.launch['execution_id'], '--generation', '1',
                     '--authorized', '--writer-inactive', '--reason', 'Verified stopped without verdict')
        retirement = self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive',
                                  '--reason', 'No publication')
        self.current = self.prepare(self.review, 'retry-first', 2)
        self.observe(self.producer, dict(self.reviewer, agent_status='working'))
        self.resolve('wait')
        self.observe(self.producer, self.reviewer)
        before = self.resolve('replace')
        self.assertEqual((before['restart_reason'], before['retirement_digest']),
                         ('retired', digest(Path(retirement['settlement']))))
        self.assertFalse({'settlement_digest', 'preceding_verdict_digest'} & set(before))
        # A's last turn is recorded late: the route changes and the earlier token no longer reserves.
        receipt = dict(json.loads(self.host.read_bytes()), assignment=json.loads(self.start.read_bytes()),
                       turn='interrupted', hostDigest=digest(self.host))
        self.settled.write_bytes(json.dumps(receipt, separators=(',', ':')).encode())
        self.reserve(before, status=1)
        after = self.resolve('replace')
        self.assertNotEqual(after['token'], before['token'])
        self.assertEqual(after['settlement_digest'], digest(self.settled))
        self.assertNotIn('preceding_verdict_digest', after)
        self.reserve(after)
        self.reserve(after, status=1)
        self.assertFalse(Path(self.launch['verdict']).exists())
