"""A contextual reviewer interrupted between its accepted verdict and its turn settlement (#189, ADR-043)."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support.continuity import agent, bind
from support.execution import authority
from support.handoff import digest
from support.retry import capability
from support.review import ReviewFixture, _fingerprint, _native


class InterruptedSettlementTest(ReviewFixture):
    def interrupted(self, *, gone=True, **options):
        self.predecessor(**options)
        self.raw = self.settled.read_bytes()
        self.settled.unlink()
        if not gone:
            # Neither name is safe to give yet, so nothing is prepared. An earlier release prepared under the
            # original's name, as the factory does once its turn is settled: that dispatch is the one held.
            refused = self.successor(status=1, violation='review_held')
            self.assertFalse(self.new_review.parent.joinpath('contextual-a').exists(), refused)
            self.settled.write_bytes(self.raw)
        self.successor()
        self.settled.unlink(missing_ok=True)
        self.assertEqual(self.current['writer'] == self.launch['name'], not gone)

    def worker(self):
        workers = self.factory('continuity', 'delivery', self.record)['workers']
        return next(w for w in workers if w['dispatch'] == self.launch['dispatch'])

    def held(self, step):
        """The series holds, names the next action the evidence allows, and reserves no reviewer."""
        decision = self.resolve('hold')
        self.assertIn(step, decision['reason'])
        self.reserve(decision, status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())
        worker = self.worker()
        self.assertEqual((worker['state'], worker['publication']), ('unknown', 'invalid'))
        self.assertIn('turn is not settled', worker['reason'])

    def replaced(self, **options):
        self.interrupted(**options)
        decision = self.resolve('replace')
        self.assertEqual(decision['restart_reason'], 'pane_lost')
        self.assertEqual(decision['preceding_verdict_digest'], digest(Path(self.launch['verdict'])))
        self.assertNotIn('settlement_digest', decision)
        worker = self.worker()
        self.assertEqual((worker['state'], worker['publication']), ('settled', 'accepted'))
        self.reserve(decision)
        self.assertFalse(self.settled.exists())

    def test_a_reviewer_proven_gone_is_replaced_and_its_verdict_kept(self):
        self.replaced()

    def test_a_reviewer_from_another_boot_is_replaced_and_its_verdict_kept(self):
        self.replaced(prior_boot=True)

    def test_the_original_writer_cannot_replace_itself(self):
        self.interrupted(live=True, gone=False)
        self.process.communicate(timeout=5)
        self.observe(self.producer)
        held = self.resolve('hold')
        self.assertEqual((held['cause'], held['required_action']), ('writer_mismatch', 'replace'))
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched', '--reason', 'Gone')
        self.current = self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', 'review-fresh',
                                    '--attempt', '2', '--body', self.body)
        self.assertNotEqual(self.current['writer'], self.launch['name'])
        self.reserve(self.resolve('replace'))

    def test_a_live_reviewer_holds_until_its_turn_settles(self):
        self.interrupted(live=True, gone=False)
        self.held('the owner checks the recorded pane')
        self.observe(self.producer, dict(self.reviewer, agent_status='working'))
        self.resolve('wait')
        self.observe(self.producer, self.reviewer)
        self.settled.write_bytes(self.raw)
        self.assertEqual(self.resolve('continue')['settlement_digest'], digest(self.settled))

    def test_a_live_process_without_its_pane_holds(self):
        self.interrupted(live=True, gone=False)
        self.observe(self.producer)
        self.held('verifies that process and ends it')

    def test_an_unknown_process_holds(self):
        self.interrupted(other_namespace=True, gone=False)
        self.held('resolve from the container or PID namespace it ran in')

    def test_another_agent_in_the_pane_holds(self):
        self.interrupted()
        self.observe(self.producer, agent(self.pane, 'other', 'stranger', 'idle', self.root))
        self.held('waits until whoever uses it now has left it')

    def test_an_unsettled_turn_reserves_no_strategy(self):
        # Neither writer is safe to name: the original may settle and continue, or be proven gone and replaced.
        opus = capability('architectureReviewerA')[1]
        self.predecessor(live=True, retained=opus)
        self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'resolved', '--actual-model', opus, '--reason', 'Verdict accepted')
        self.settled.unlink()
        strategy = ('retry', 'record', self.record, 'review', '--assignment', 'review-again', '--attempt', '1',
                    '--disposition', 'strategy', '--reason', 'Re-review the correction', '--expected', 'A verdict')
        for reviewer in (self.reviewer, dict(self.reviewer, agent_status='working')):
            self.observe(self.producer, reviewer)
            budget = self.factory('retry', 'inspect', self.record, 'review')
            self.assertIn('strategyHeld', budget)
            self.assertNotIn('narrow', budget['actions'])
            self.factory(*strategy, status=1, violation='review_held')
            self._reserve_a(1, runs=opus, status=1, violation='review_held')
        self.process.communicate(timeout=5)
        self.observe(self.producer)
        self.assertNotIn('strategyHeld', self.factory('retry', 'inspect', self.record, 'review'))
        self.factory(*strategy)
        self.successor('--prerequisite', 'review')
        self.resolve('replace')

    def next_step(self):
        """The status's next action, and its command as one line."""
        step = self._status()['next']
        return step, ' '.join(str(part) for part in step['command'] or [])

    def test_the_status_never_offers_a_preparation_that_is_refused(self):
        self.predecessor(live=True)
        raw = self.settled.read_bytes()
        self.settled.unlink()
        self._successor_round()
        for reviewer in (self.reviewer, dict(self.reviewer, agent_status='working')):
            with self.subTest(status=reviewer['agent_status']):
                self.observe(self.producer, reviewer)
                self.successor(status=1, violation='review_held')
                step, command = self.next_step()
                self.assertEqual(step['action'], 'prepare')
                self.assertIn(' fresh-b ', command)
                self.assertIn('contextual-a waits', step['reason'])
        self.observe(self.producer, self.reviewer)
        self.settled.write_bytes(raw)
        self.assertIn(' contextual-a ', self.next_step()[1])
        self.successor()

    def test_a_disputed_rejection_waits_for_the_unsettled_reviewer(self):
        self.predecessor(live=True)
        self.settled.unlink()
        self.publish(self.review, 'fresh-b', self.evidence)
        self.factory('review', 'dispose', self.review, '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'disputed_timing', '--reason', 'Belongs to the code gate', '--finding', 'F1')
        self.new_review = self.review
        for reviewer in (self.reviewer, dict(self.reviewer, agent_status='working')):
            self.observe(self.producer, reviewer)
            self.successor(attempt='2', status=1, violation='review_held')
            self.assertEqual(self.next_step()[0]['action'], 'reconcile')
        self.process.communicate(timeout=5)
        self.observe(self.producer)
        step, command = self.next_step()
        self.assertEqual(step['action'], 'rereview')
        self.assertIn(' contextual-a ', command)
        self.successor(attempt='2')
        self.resolve('replace')

    def test_a_reviewer_retired_after_publishing_is_replaced(self):
        # The documented recovery of an await_release outcome: retire the writer proven gone, then judge the original.
        self.predecessor(finish=False)
        with patch.dict(os.environ, self.actor):
            verdict = self.factory('artifact', 'verdict', self.launch['dispatch'], '--verdict', 'REQUEST_CHANGES',
                                   '--body', self.body, '--evidence-ref', self.evidence['path'])
        self.factory('execution', 'retire', self.launch['dispatch'], '--execution-id', self.launch['execution_id'],
                     '--generation', str(self.launch['generation']), '--authorized', '--writer-inactive', '--reason', 'Gone')
        self.factory('handoff', 'accept', self.review, 'review-first', '1', '--writer', self.launch['name'],
                     '--digest', verdict['sha256'])
        self.successor()
        self.assertEqual(self.resolve('replace')['preceding_verdict_digest'], verdict['sha256'])

    def replacement(self):
        """The fresh reviewer's native reservation and host, active; another agent then takes the original's pane."""
        self.interrupted()
        decision = self.resolve('replace')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        bind(launch['dispatch'], 'w2:p8', 'replacement-session')
        self.next = self.start.parent / 'review-first.1.next.json'
        assignment = {**json.loads(self.start.read_bytes()), **{key: launch[key] for key in (
            'name', 'assignment_id', 'attempt', 'round', 'review_binding_id', 'dispatch', 'verdict', 'audit_manifest')}}
        assignment.update(
            dispatch_digest=launch['sha256'], audit_digest=launch['audit_sha256'], host_start=str(self.next),
            review_pair_id=_fingerprint(launch['run'], launch['ticket'], launch['gate'], launch['round'],
                                        launch['review_binding_id']),
            review_token=decision['token'], restart_from=str(self.start), restart_reason='pane_lost',
            preceding_assignment_id='review-first', preceding_attempt='1', preceding_host_digest=digest(self.host),
            preceding_reservation_digest=digest(self.start), preceding_verdict_digest=digest(Path(self.launch['verdict'])))
        self.next.write_bytes(_native(assignment))
        self.replacement_host = dict(json.loads(self.host.read_bytes()), pane='w2:p8', session='replacement-session',
                                     name=launch['name'], reservationDigest=digest(self.next))
        Path(str(self.next) + '.host.json').write_bytes(_native(self.replacement_host))
        self.actor.update({'SOFTWARE_FACTORY_WORKER_NAME': launch['name'], 'HERDR_PANE_ID': 'w2:p8',
                           'SOFTWARE_FACTORY_ASSIGNMENT_ID': launch['assignment_id'],
                           'SOFTWARE_FACTORY_DISPATCH': launch['dispatch'], **authority(launch)})
        with patch.dict(os.environ, self.actor):
            self.factory('execution', 'activate', launch['dispatch'])
        self.observe(self.producer, agent(self.pane, 'other', 'stranger', 'idle', self.root),
                     agent('w2:p8', 'replacement-session', launch['name'], 'working', self.root))
        return launch, assignment

    def original(self):
        worker = self.worker()
        return worker['state'], worker['publication']

    def test_a_reserved_replacement_ends_the_question_of_its_predecessor(self):
        # The original was proven gone when it was replaced: a later occupant of its pane does not reopen that.
        launch, assignment = self.replacement()
        self.assertEqual(self.original(), ('settled', 'accepted'))
        with patch.dict(os.environ, self.actor):
            self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'APPROVED', '--body', self.body,
                         '--evidence-ref', self.evidence['path'])
            self.factory('execution', 'release', launch['dispatch'])
        self.assertEqual(self.original(), ('settled', 'accepted'))
        workers = self.factory('continuity', 'delivery', self.record)['workers']
        self.assertEqual([w['publication'] for w in workers if w['dispatch'] == launch['dispatch']], ['ready'])
        # A reservation of another predecessor answers nothing about this one.
        for change in (dict(preceding_reservation_digest='a' * 64), dict(restart_from='/other/start.json')):
            self.next.write_bytes(_native({**assignment, **change}))
            self.assertEqual(self.original(), ('unknown', 'invalid'))

    def test_the_replacement_records_the_loss_and_a_late_settlement_is_refused(self):
        launch, assignment = self.replacement()
        with patch.dict(os.environ, self.actor):
            verdict = self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'APPROVED', '--body', self.body,
                                   '--evidence-ref', self.evidence['path'])
            self.factory('execution', 'release', launch['dispatch'])
        host = self.replacement_host
        (self.next.parent / 'review-again.1.settled.json').write_bytes(_native(dict(
            host, assignment=assignment, turn='replacement-turn', hostDigest=digest(Path(str(self.next) + '.host.json')),
            verdictDigest=verdict['sha256'])))
        self.factory('handoff', 'accept', self.new_review, 'review-again', '1', '--writer', launch['name'],
                     '--digest', verdict['sha256'])
        self.assertEqual(self.original(), ('settled', 'accepted'))
        self.settled.write_bytes(self.raw)
        self.assertEqual(self.original(), ('unknown', 'invalid'))
