"""Real dispatches and verdicts with isolated native review and runtime observations."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support.continuity import agent
from support.handoff import HandoffFixture, digest, metadata
from support.review import ReviewFixture, _native


class ReviewTest(ReviewFixture):
    def test_vf087(self):
        self.predecessor()
        self.successor()
        originals = {p: digest(p) for p in (self.start, self.host, self.settled, self.claim, Path(self.launch['verdict']))}
        decision = self.resolve('replace')
        self.assertEqual(decision['preceding_verdict_digest'], originals[Path(self.launch['verdict'])])
        self.assertEqual(decision['restart_from'], str(self.start))
        self.assertEqual(decision['name'], 'successor')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        self.assertNotEqual(launch['execution_id'], self.launch['execution_id'])
        self.assertEqual({p: digest(p) for p in originals}, originals)

    def test_vf088(self):
        self.predecessor(prior_boot=True)
        self.successor()
        self.resolve('replace')
        self.observe(self.producer, self.reviewer)
        self.resolve('hold')
        self.observe(self.producer)
        self.factory('hold', 'record', self.record, 'unknown-effect', '--effect', 'remote review submission')
        self.resolve('hold')

    def test_vf089(self):
        self.predecessor(managed=False, other_namespace=True)
        self.successor()
        self.resolve('hold')
        self.factory('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'], status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())

    def test_vf090(self):
        self.predecessor(managed=False, reused=True)
        self.successor()
        decision = self.resolve('replace')
        self.observe(self.producer, self.reviewer)
        self.resolve('hold')
        self.reserve(decision, status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())

    def test_vf091(self):
        self.predecessor(live=True)
        self.successor(writer='context')
        before = self.resolve('continue')
        moved = dict(self.reviewer, pane_id='w3:p1', workspace_id='w3', name=None)
        self.observe(self.producer, moved)
        decision = self.resolve('continue')
        self.assertEqual((decision['pane'], decision['session']), ('w3:p1', self.session))
        self.reserve(before, status=1)
        self.reserve(decision)

    def _retry(self, assignment, n, disposition, *fields, **expected):
        return self.factory('retry', 'record', self.record, 'review', '--assignment', assignment, '--attempt', str(n),
                            '--disposition', disposition, *fields, **expected)

    def _reserve_a(self, n, **expected):
        opus = 'claude-opus-5-5'
        return self._retry(f'retry-{n}', n, 'retained', '--model', opus, '--prior-model', opus,
                           '--seat', 'architectureReviewerA', '--authorizer', 'owner', '--policy', 'approved',
                           '--reason', 'Two stalls', '--expected', 'A verdict', **expected)

    def _status(self):
        status, = [status for status in self.factory('objective', 'inspect', self.record)['reviews']
                   if status['round'] == str(self.new_review)]
        return status

    def _continuation(self, assignment, attempt, prerequisite='review', **expected):
        if not hasattr(self, 'new_review'):
            self._successor_round()
        return self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', assignment,
                            '--writer', 'context', '--attempt', str(attempt), '--body', self.body,
                            '--prerequisite', prerequisite, **expected)

    def _stalls(self, *names, prerequisite='review'):
        # Continuations of the live original that are never launched and stall: Reviewer A's own stalls.
        for n, name in enumerate(names, 1):
            dispatch = self._continuation(name, n, prerequisite)['dispatch']
            self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Host failed')
            self.factory('retry', 'record', self.record, prerequisite, '--assignment', name, '--attempt', str(n),
                         '--disposition', 'stalled')

    def test_reviewer_bs_stalls_never_halt_reviewer_a(self):
        # ADR-035: each review seat has its own budget. B's two stalls halt B's, not A's.
        self.predecessor(live=True, prerequisite='review')
        self._successor_round()
        for n in (1, 2):
            b = self.factory('dispatch', 'prepare', self.new_review, 'fresh-b', '--assignment', f'b-{n}', '--writer',
                             f'b-{n}', '--attempt', str(n), '--body', self.body, '--prerequisite', 'review-b')
            self.factory('dispatch', 'settle', b['dispatch'], '--authorized', '--never-launched', '--reason', 'Failed')
            self.factory('retry', 'record', self.record, 'review-b', '--assignment', f'b-{n}', '--attempt', str(n),
                         '--disposition', 'stalled')
        self.assertTrue(self._status()['budgets']['fresh-b']['retry']['haltEquivalent'])
        # A cannot move to B's budget, nor to a new one; its own admits its continuation.
        self._continuation('review-again', 1, 'review-b', status=1, violation='prerequisite_switched')
        self._continuation('review-again', 1, 'review-2', status=1, violation='prerequisite_switched')
        self.current = self._continuation('review-again', 1)
        self.resolve('continue')

    def test_a_continuing_reviewer_that_spent_its_strategy_goes_to_the_owner(self):
        # A's own continuations stalled twice and its strategy stalled too, with the original still live: the
        # capability slot cannot reach a continuation, so the slot is not offered and the owner decides.
        self.predecessor(live=True, prerequisite='review')
        self._stalls('review-1', 'review-2')
        # Both projections of A's budget, and retry inspect, leave out the capability step (astra rounds 5 and 6).
        status = self._status()
        self.assertEqual(status['retry']['actions'], status['budgets']['contextual-a']['retry']['actions'])
        self.assertNotIn('upgrade', status['retry']['actions'])
        self.assertNotIn('upgrade', self.factory('retry', 'inspect', self.record, 'review')['actions'])
        self._reserve_a(3, status=1, violation='upgrade_not_allowed')
        self._continuation('review-3', 3, status=1, violation='retry_halted')
        # Not under the original's own assignment, which its continuation cannot reuse (astra round 13).
        self._retry('review-first', 3, 'strategy', '--reason', 'Re-review in a new turn', '--expected', 'A verdict',
                    status=1, violation='assignment_reused')
        self._retry('review-3', 3, 'strategy', '--reason', 'Re-review in a new turn', '--expected', 'A verdict')
        dispatch = self._continuation('review-3', 3)['dispatch']
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Host failed')
        self._retry('review-3', 3, 'stalled')
        inspected = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual(inspected['reservableSeats'], [])
        self.assertNotIn('upgrade', inspected['actions'])
        step = self._status()['next']
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('exhausted', 'owner', True))

    def test_a_stalled_claim_before_its_native_reservation_leaves_the_original_continuing(self):
        # The claimed continuation was retired before its native reservation: the series skips it, so the original
        # still continues and its seat is not reserved; its next continuation needs the strategy.
        self.predecessor(live=True, prerequisite='review', prior_stalls=1)
        self.successor('context', '--prerequisite', 'review')
        decision = self.resolve('continue')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        self.factory('execution', 'retire', launch['dispatch'], '--execution-id', launch['execution_id'],
                     '--generation', str(launch['generation']), '--authorized', '--writer-inactive', '--reason', 'Stopped')
        self.factory('dispatch', 'settle', launch['dispatch'], '--authorized', '--writer-inactive',
                     '--reason', 'No publication')
        self._retry('review-again', 1, 'stalled')
        self._reserve_a(3, status=1, violation='upgrade_not_allowed')
        self._continuation('review-third', 2, status=1, violation='retry_halted')
        self._retry('review-third', 2, 'strategy', '--reason', 'Re-review in a new turn', '--expected', 'A verdict')
        self.current = self._continuation('review-third', 2)
        self.assertNotIn('model', self.factory('dispatch', 'inspect', self.current['dispatch']))
        self.resolve('continue')

    def test_a_lost_original_is_replaced_on_its_seats_reserved_model(self):
        # The ledger still says the accepted original could continue, but its process is gone: the series route is
        # replace, so its seat takes the reservation and a fresh writer runs on it (ADR-035).
        self.predecessor(prerequisite='review', prior_stalls=1)
        self.successor('successor', '--prerequisite', 'review', attempt='2')
        self.resolve('replace')
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Host failed')
        self._retry('review-again', 2, 'stalled')
        self._reserve_a(3)
        self.current = self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', 'retry-3',
                                    '--writer', 'fresh-3', '--attempt', '3', '--body', self.body,
                                    '--prerequisite', 'review')
        self.assertEqual(self.factory('dispatch', 'inspect', self.current['dispatch'])['model'], 'claude-opus-5-5')
        self.resolve('replace')

    def test_a_continuation_takes_no_retry_model(self):
        # ADR-035: the original was launched as a fresh session on Reviewer A's retained model. Continuing it keeps
        # that session and its model, so the continuation names none, under the same prerequisite or another.
        opus = 'claude-opus-5-5'
        self.predecessor(live=True, retained=opus)
        self.assertEqual(self.launch['model'], opus)
        self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'resolved', '--actual-model', opus, '--reason', 'Verdict accepted')
        self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-again', '--attempt', '1',
                     '--disposition', 'strategy', '--reason', 'Re-review the correction', '--expected', 'A verdict')
        self.successor('context', '--prerequisite', 'review')
        inspected = self.factory('dispatch', 'inspect', self.current['dispatch'])
        self.assertNotIn('model', inspected)
        self.resolve('continue')

    def test_a_series_that_cannot_be_walked_reserves_nothing(self):
        # Astra round 16: without the original's native settlement no preparation is admitted, so a strategy reserved
        # then could be neither spent nor retired. It is refused, the budget unchanged, until the series is restored.
        opus = 'claude-opus-5-5'
        self.predecessor(live=True, retained=opus)
        self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'resolved', '--actual-model', opus, '--reason', 'Verdict accepted')
        receipt = self.settled.read_bytes()
        self.settled.unlink()
        strategy = ('retry', 'record', self.record, 'review', '--assignment', 'review-again', '--attempt', '1',
                    '--disposition', 'strategy', '--reason', 'Re-review the correction', '--expected', 'A verdict')
        budget = self.factory('retry', 'inspect', self.record, 'review')
        # retry inspect gives the same answer: no strategy is offered while no lane could spend it (astra round 17).
        self.assertIn('strategyHeld', budget)
        self.assertNotIn('narrow', budget['actions'])
        self.factory(*strategy, status=1, violation='review_held')
        self.assertEqual(self.factory('retry', 'inspect', self.record, 'review'), budget)
        self.settled.write_bytes(receipt)
        restored = self.factory('retry', 'inspect', self.record, 'review')
        self.assertNotIn('strategyHeld', restored)
        self.assertIn('narrow', restored['actions'])
        # An ambiguous runtime still lets the walk name the predecessor: the original may continue, so its assignment
        # is refused, and a new one is admitted, as preparation admits it and review resolve holds it.
        self.observe(self.producer, self.reviewer, dict(self.reviewer, pane_id='w2:p9'))
        self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-first', '--attempt', '2',
                     *strategy[8:], status=1, violation='assignment_reused')
        self.observe(self.producer, self.reviewer)
        self.factory(*strategy)
        self.successor('context', '--prerequisite', 'review')
        self.resolve('continue')

    def test_a_continuation_cannot_leave_its_lanes_budget(self):
        # ADR-035: a review lane keeps its prerequisite, so a new one cannot shed a retained model or a halt.
        opus = 'claude-opus-5-5'
        self.predecessor(live=True, retained=opus)
        self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'resolved', '--actual-model', opus, '--reason', 'Verdict accepted')
        self._retry('review-again', 1, 'strategy', '--reason', 'Re-review in a new turn', '--expected', 'A verdict')
        self.current = self._continuation('review-again', 1)
        # Another attempt cannot move to a new budget (astra round 5).
        self._continuation('review-later', 2, 'review-q', status=1, violation='prerequisite_switched')
        self.assertNotIn('model', self.factory('dispatch', 'inspect', self.current['dispatch']))
        self.resolve('continue')

    def test_vf092(self):
        self.predecessor(live=True)
        self.successor(writer='context')
        self.observe(self.producer, self.reviewer, dict(self.reviewer, pane_id='w2:p9'))
        self.resolve('hold')
        self.observe(self.producer, dict(self.reviewer, agent_status='working'))
        self.resolve('wait')
        self.observe(self.producer, dict(self.reviewer, cwd=str(self.root.parent)))
        self.resolve('hold')
        self.observe(self.producer)
        self.resolve('hold')  # The original process is still alive.

    def test_vf093(self):
        self.predecessor(managed=False, prior_boot=True, journal=True)
        self._blocked()
        inventory = self._approve_history()
        self.assertEqual(set(inventory), {self.launch['dispatch']})
        self._handover()
        self.successor()
        self.resolve('replace')
        self.assertFalse((self.delivery / 'review-decisions').exists())
        self.journal.session.write_bytes(self.journal.session.read_bytes().splitlines()[0] + b'\n')
        self.resolve('hold')

    def test_vf094(self):
        self.predecessor(managed=False, prior_boot=True, journal=True, attest_producer=True)
        self.assertNotIn(self.launch['dispatch'], self.inventory)
        self.successor()
        decision = self.resolve('request_decision')
        self.assertEqual(decision['previous_dispatch'], self.launch['dispatch'])
        (self.delivery / 'approval.json').write_bytes(_native(dict(decision, decision='approve_contextual_restart')))
        self.resolve('request_decision')
        self.reserve(decision, status=1)

    def test_vf095(self):
        self.predecessor()
        self.successor()
        decision = self.resolve('replace')
        for path in (self.settled, self.host, self.start, Path(self.launch['verdict']),
                     Path(self.launch['verdict'] + '.receipt.json'), Path(self.launch['audit_manifest'])):
            with self.subTest(path=path):
                raw = path.read_bytes()
                path.unlink()
                self.resolve('hold')
                path.write_bytes(raw + b' ' if path != self.settled else _native(dict(json.loads(raw), verdictDigest='a' * 64)))
                self.resolve('hold')
                path.write_bytes(raw)
        self.assertEqual(self.resolve('replace'), decision)

    def test_superseded_attempt_cannot_be_resolved(self):
        self.predecessor()
        self.successor()
        self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', 'review-newest',
                     '--writer', 'latest', '--attempt', '2', '--body', self.body)
        self.resolve('hold')
        self.factory('dispatch', 'inspect', self.current['dispatch'], status=1, violation='dispatch_stale')

    def test_relocated_continuation_checks_the_last_verified_pane(self):
        self.predecessor(live=True)
        self.successor(writer='context')
        moved = dict(self.reviewer, pane_id='w3:p1', workspace_id='w3')
        self.observe(self.producer, moved)
        launch = self.continue_active()
        path = self.start.parent / 'review-first.1.next.json'
        assignment = json.loads(path.read_bytes())
        with patch.dict(os.environ, self.actor):
            verdict = self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'REQUEST_CHANGES',
                                   '--body', self.body, '--evidence-ref', self.evidence['path'])
            self.factory('execution', 'release', launch['dispatch'])
        receipt = dict(json.loads(self.host.read_bytes()), assignment=assignment, turn='another-turn',
                       hostDigest=digest(self.host), reservationDigest=digest(path), verdictDigest=verdict['sha256'])
        (path.parent / 'review-again.1.settled.json').write_bytes(_native(receipt))
        self.factory('handoff', 'accept', self.new_review, 'review-again', '1', '--writer', 'context',
                     '--digest', verdict['sha256'])
        inputs = json.loads(Path(metadata(self.new_review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        latest = self.bound_review('architecture', 'ticket', 5, 'full', inputs, originals)
        self.current = self.factory('dispatch', 'prepare', latest, 'contextual-a', '--assignment', 'review-final',
                                    '--writer', 'successor', '--attempt', '1', '--body', self.body)
        self.process.communicate(timeout=5)
        self.observe(self.producer, agent('w3:p1', 'other', 'stranger', 'idle', self.root))
        self.resolve('hold')
        self.observe(self.producer, agent(self.pane, 'other', 'stranger', 'idle', self.root))
        self.assertEqual(self.resolve('replace')['restart_from'], str(path))
        workers = self.factory('continuity', 'delivery', self.record)['workers']
        self.assertEqual([(w['pane'], w['runtime']) for w in workers if w['writer'] == 'context'],
                         [('w3:p1', 'missing'), ('w3:p1', 'missing')])

    def test_missing_native_settlement_cannot_downgrade_to_launch_only(self):
        self.predecessor(live=True)
        self.observe(self.producer)
        receipt = json.loads(self.settled.read_bytes())
        del receipt['instance']
        self.settled.unlink()
        for contents in (None, _native(receipt)):
            if contents:
                self.settled.write_bytes(contents)
            workers = self.factory('continuity', 'delivery', self.record)['workers']
            row, = (w for w in workers if w['dispatch'] == self.launch['dispatch'])
            self.assertEqual((row['state'], row['publication']), ('unknown', 'invalid'))
        self.start.parent.rename(self.delivery / 'preserved-series')
        workers = self.factory('continuity', 'delivery', self.record)['workers']
        row, = (w for w in workers if w['dispatch'] == self.launch['dispatch'])
        self.assertEqual((row['state'], row['publication']), ('unknown', 'invalid'))

    def test_native_series_can_follow_offline_standalone_review(self):
        self.predecessor(live=True, offline=True)
        self.successor(writer='context')
        self.resolve('continue')

    def test_revoked_unstarted_claim_does_not_create_a_host(self):
        HandoffFixture.setUp(self)
        review = self.review_round('architecture', 'full')
        prior = self.factory('dispatch', 'prepare', review, 'contextual-a', '--assignment', 'interrupted',
                             '--writer', 'context', '--attempt', '1', '--body', self.root / 'body.md')
        dispatch = prior['dispatch']
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.factory('dispatch', 'reserve', dispatch, '--digest', prior['sha256'])
        retry = ('dispatch', 'prepare', review, 'contextual-a', '--assignment', 'retry',
                 '--writer', 'other', '--attempt', '2', '--body', self.root / 'body.md')
        # ADR-019: the unreconciled reservation holds the series, so no other dispatch is prepared.
        self.factory(*retry, status=1, violation='review_held')
        self.factory('execution', 'retire', dispatch, '--execution-id', launch['execution_id'], '--generation', '1',
                     '--authorized', '--writer-inactive', '--reason', 'Stopped before startup')
        self.factory(*retry, status=1, violation='review_held')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive', '--reason', 'Never activated')
        self.current = self.factory(*retry)
        self.resolve('start')
        self.assertFalse((self.delivery / 'review-control').exists())

    def _retire_without_host(self, launch, attempt, **expected):
        dispatch = launch['dispatch']
        self.factory('execution', 'retire', dispatch, '--execution-id', launch['execution_id'],
                     '--generation', str(launch['generation']), '--authorized', '--writer-inactive', '--reason', 'Stopped')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive', '--reason', 'No publication')
        self.current = self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', f'retry-{attempt}',
                                    '--writer', f'other-{attempt}', '--attempt', str(attempt), '--body', self.body,
                                    **expected)

    def test_retired_hostless_start_and_replacement_keep_the_original_chain(self):
        self.predecessor(unstarted=True)
        self._retire_without_host(self.launch, 2)
        decision = self.resolve('replace')
        self.assertTrue(decision['unstarted'])
        self.assertEqual(decision['preceding_reservation_digest'], digest(self.start))
        self.assertNotIn('host_digest', decision)
        self.assertNotIn('session', decision)
        path = self.start.parent / 'review-first.1.next.json'
        dispatch = self.launch['dispatch']
        for conflict in (self.host, self.settled, path, Path(dispatch + '.launch.host.json'),
                         Path(dispatch + '.execution.active.json'), Path(self.launch['verdict'] + '.receipt.json')):
            with self.subTest(conflict=conflict):
                conflict.write_bytes(b'{}')
                self.resolve('hold')
                self.reserve(decision, status=1)
                self.assertEqual(conflict.read_bytes(), b'{}')
                conflict.unlink()
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        assignment = json.loads(self.start.read_bytes())
        assignment.update({key: launch[key] for key in ('name', 'assignment_id', 'attempt', 'dispatch', 'verdict', 'audit_manifest')},
                          dispatch_digest=launch['sha256'], audit_digest=launch['audit_sha256'], review_token=decision['token'],
                          preceding_assignment_id='review-first', preceding_attempt='1', host_start=str(path),
                          preceding_reservation_digest=decision['preceding_reservation_digest'],
                          preceding_retirement_digest=decision['retirement_digest'], restart_reason=decision['restart_reason'],
                          restart_from=decision['restart_from'])
        path.write_bytes(_native(assignment))
        originals = {p: digest(p) for p in (self.start, path)}
        self._retire_without_host(launch, 3)
        workers = self.factory('continuity', 'delivery', self.record)['workers']
        self.assertEqual([w['publication'] for w in workers if w['writer'] in ('context', launch['name'])],
                         ['retired', 'retired'])
        replacement = self.resolve('replace')
        self.assertEqual(replacement['restart_from'], str(path))
        self.assertEqual(replacement['preceding_reservation_digest'], originals[path])
        self.reserve(replacement)
        self.assertEqual({p: digest(p) for p in originals}, originals)
        self.assertFalse(self.host.exists())

    def test_a_stalled_contextual_reviewer_is_replaced_on_its_seats_reserved_model(self):
        # ADR-035: Reviewer A stalled and was retired, so its seat may be reserved, and only a fresh writer takes it.
        retry = lambda assignment, n, disposition, *fields, **expected: self.factory(
            'retry', 'record', self.record, 'review', '--assignment', assignment, '--attempt', str(n),
            '--disposition', disposition, *fields, **expected)
        self.predecessor(unstarted=True, prerequisite='review', prior_stalls=1)
        dispatch = self.launch['dispatch']
        self.factory('execution', 'retire', dispatch, '--execution-id', self.launch['execution_id'],
                     '--generation', str(self.launch['generation']), '--authorized', '--writer-inactive',
                     '--reason', 'Stopped')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive', '--reason', 'No publication')
        retry('review-first', 1, 'stalled')
        opus = 'claude-opus-5-5'
        reserve = ('--model', opus, '--prior-model', opus, '--authorizer', 'owner', '--policy', 'approved',
                   '--reason', 'Two stalls', '--expected', 'A verdict')
        retry('retry-2', 2, 'retained', *reserve, '--seat', 'architectureReviewerA')
        prepare = ('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', 'retry-2', '--attempt', '2',
                   '--body', self.body, '--prerequisite', 'review')
        self.factory(*prepare, '--writer', 'context', status=1, violation='writer_mismatch')
        self.current = self.factory(*prepare, '--writer', 'fresh')
        self.assertEqual(self.factory('dispatch', 'inspect', self.current['dispatch'])['model'], opus)
        self.resolve('replace')

    def test_retirement_after_activation_cannot_explain_a_missing_host(self):
        self.predecessor(unstarted=True)
        with patch.dict(os.environ, self.actor):
            self.factory('execution', 'activate', self.launch['dispatch'])
        # ADR-019: the series is held at preparation, so no replacement dispatch exists to reserve.
        self._retire_without_host(self.launch, 2, status=1, violation='review_held')
        self.assertNotIn('retry-2', [item['assignment'] for item in metadata(self.review)['assignments']])

    def test_unpublished_retirement_requires_distinct_closed_evidence(self):
        self.predecessor(live=True, finish=False)
        dispatch = self.launch['dispatch']
        self.factory('execution', 'retire', dispatch, '--execution-id', self.launch['execution_id'], '--generation', '1',
                     '--authorized', '--writer-inactive', '--reason', 'Verified stopped without verdict')
        retirement = self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive',
                                  '--reason', 'Independent coordinator confirmed no publication')
        self.current = self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', 'retry-first',
                                    '--writer', 'successor', '--attempt', '2', '--body', self.body)
        self.observe(self.producer, dict(self.reviewer, agent_status='working'))
        self.resolve('wait')
        self.observe(self.producer, self.reviewer)
        decision = self.resolve('replace')
        self.assertEqual(decision['restart_reason'], 'retired')
        self.assertEqual(decision['retirement_digest'], digest(Path(retirement['settlement'])))
        self.assertNotIn('settlement_digest', decision)
        self.assertNotIn('preceding_verdict_digest', decision)
        receipt = dict(json.loads(self.host.read_bytes()), assignment=json.loads(self.start.read_bytes()),
                       turn='interrupted', hostDigest=digest(self.host))
        self.settled.write_bytes(_native(receipt))
        self.reserve(decision, status=1)
        settled = self.resolve('replace')
        self.assertEqual(settled['settlement_digest'], digest(self.settled))
        self.assertNotIn('preceding_verdict_digest', settled)
        self.reserve(settled)
        self.assertFalse(Path(self.launch['verdict']).exists())

    def test_vf106(self):
        self.predecessor(managed=False, prior_boot=True, journal=True)
        self._blocked()
        worker = next(p for p in self.delivery.rglob('dispatch.md') if metadata(p)['role'] == 'author')
        review = self.launch['dispatch']
        for status, expected in (('working', 'hold'), ('done', 'hold'), (None, 'request_legacy')):
            agents = [dict(a, agent_status=status) for a in (self.producer, self.reviewer)] if status else []
            self.observe(*self.coordinators, *agents)
            result = self.factory('execution', 'reconcile', self.record)
            self.assertEqual(result['action'], expected, result)
            if expected != 'hold':
                self.assertEqual(result['writers'][review], result['writers'][str(worker)])
        self.assertEqual(set(self._approve_history()), {review, str(worker)})
        closed = self.factory('execution', 'reconcile', self.record)
        self.assertEqual((closed['writers'][review], closed['writers'][str(worker)]), ('attested', 'attested'))
        self._handover()
        self.successor()
        self.resolve('replace')
