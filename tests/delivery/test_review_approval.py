"""Exercise the installed reservation, owner-decision and publication boundaries."""
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import cli
from support import execution
from support.continuity import agent, bind
from support.handoff import digest, metadata
from support.review import ReviewFixture, _fingerprint, _native


class ReviewTransitionTest(ReviewFixture):
    def pending(self, *, history=None):
        self.predecessor(managed=False, prior_boot=True, journal=True)
        if history:
            self.legacy_second_turn(history)
        else:
            self.successor()
        self.resolve('request_decision')
        self.request = ('review', 'inactivity-request', self.record, self.current['dispatch'])
        self.apply = ('review', 'inactivity-apply', self.record, self.current['dispatch'], '--request')

    def answer(self, request):
        call = dict(type='toolCall', name='ask', id=request['request'], arguments=dict(html=request['form']))
        answer = dict(name='review_inactive', answer='Confirm this historical reviewer is inactive')
        response = dict(role='toolResult', toolName='ask', toolCallId=call['id'], isError=False,
                        details=dict(answers=[answer]), content=[dict(type='text', text='User answers:\n{"review_inactive":"approve"}')])
        with self.journal.session.open('a') as out:
            for message in [dict(role='assistant', content=[call]), response]:
                print(json.dumps(dict(type='message', message=message)), file=out)

    def test_vf096(self):
        self.pending()
        owner = self.journal.cli
        first = owner(*self.request)
        second = owner(*self.request)
        self.answer(first)
        owner(*self.apply, second['request'], status=1, violation='approval_required')
        self.resolve('request_decision')
        accepted = owner(*self.apply, first['request'])
        self.assertEqual(owner(*self.apply, first['request']), accepted)
        replacement = self.resolve('replace')
        self.assertEqual(replacement['restart_reason'], 'owner_approved')
        self.journal.session.write_text(self.journal.session.read_text().replace('Confirm this historical reviewer', 'Reject this reviewer'))
        self.factory('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'],
                     '--review-token', replacement['token'], status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())

    def next_reservation(self, launch, previous):
        prior = json.loads(previous.read_bytes())
        path = previous.parent / f"{prior['assignment_id']}.1.next.json"
        assignment = json.loads(self.start.read_bytes())
        assignment.update({key: launch[key] for key in ('name', 'assignment_id', 'round', 'dispatch', 'verdict', 'audit_manifest')})
        assignment.update(dispatch_digest=launch['sha256'], audit_digest=launch['audit_sha256'],
                          review_binding_id=launch['review_binding_id'],
                          review_pair_id=_fingerprint(launch['run'], launch['ticket'], launch['gate'], launch['round'], launch['review_binding_id']),
                          preceding_assignment_id=prior['assignment_id'], preceding_attempt='1',
                          preceding_reservation_digest=digest(previous), preceding_verdict_digest=digest(Path(prior['verdict'])))
        return path, assignment

    def legacy_second_turn(self, history):
        same = history == 'continued'
        self.successor(writer='context' if same else 'other-context')
        dispatch = self.current['dispatch']
        launch = self.factory('dispatch', 'inspect', dispatch)
        Path(dispatch + '.launch.json').write_bytes(_native(dict(dispatch=dispatch, outcome=launch['outcome'],
                                                                 name=launch['name'], assignment=launch['assignment_id'])))
        path, assignment = self.next_reservation(launch, self.start)
        host = json.loads(self.host.read_bytes())
        if not same:
            assignment.update(restart_reason='pane_lost', restart_from=str(self.start), host_start=str(path))
            host.update(name=launch['name'], pane='w2:p6', session='other-context')
        path.write_bytes(_native(assignment))
        host.update(reservationDigest=digest(path))
        if not same:
            self.host = Path(str(path) + '.host.json')
            self.host.write_bytes(_native(host))
        bind(dispatch, host['pane'], host['session'])
        actor = dict(self.actor, SOFTWARE_FACTORY_ASSIGNMENT_ID=launch['assignment_id'], SOFTWARE_FACTORY_DISPATCH=dispatch,
                     SOFTWARE_FACTORY_WORKER_NAME=launch['name'], HERDR_PANE_ID=host['pane'])
        with patch.dict(os.environ, actor):
            verdict = self.factory('artifact', 'verdict', dispatch, '--verdict', 'REQUEST_CHANGES', '--body', self.body,
                                   '--evidence-ref', self.evidence['path'])
        self.settled = path.parent / 'review-again.1.settled.json'
        self.settled.write_bytes(_native(dict(host, assignment=assignment, turn='second-turn', hostDigest=digest(self.host),
                                              verdictDigest=verdict['sha256'])))
        self.factory('handoff', 'accept', self.new_review, 'review-again', '1', '--writer', launch['name'], '--digest', verdict['sha256'])
        inputs = json.loads(Path(metadata(self.new_review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        self.new_review = self.bound_review('architecture', 'ticket', 5, 'full', inputs, originals)
        self.current = self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', 'review-third',
                                    '--writer', 'successor', '--attempt', '1', '--body', self.body)

    def approved_restart(self, *, history=None):
        self.pending(history=history)
        request = self.journal.cli(*self.request)
        self.answer(request)
        self.journal.cli(*self.apply, request['request'])
        decision = self.resolve('replace')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        dispatch = launch['dispatch']
        pane, session = 'w2:p8', 'replacement-session'
        bind(dispatch, pane, session)
        path, assignment = self.next_reservation(launch, Path(decision['restart_from']))
        assignment.update({key: decision[key] for key in ('restart_from', 'restart_reason', 'restart_approval_digest')})
        assignment.update(host_start=str(path), review_token=decision['token'],
                          preceding_host_digest=digest(self.host), preceding_settlement_digest=digest(self.settled))
        path.write_bytes(_native(assignment))
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        instance = dict(pid=os.getpid(), start=Path('/proc/self/stat').read_text().rsplit(') ', 1)[1].split()[19],
                        scope=f"{boot}/{os.readlink('/proc/self/ns/pid')}")
        host = dict(pane=pane, workspace='w2', session=session, name=launch['name'],
                    reservationDigest=digest(path), instance=instance)
        Path(str(path) + '.host.json').write_bytes(_native(host))
        live = agent(pane, session, launch['name'], 'idle', self.root)
        stop = ('continuity', 'worker', dispatch, '--stop', session, str(self.root / 'session.jsonl'))
        with patch.dict(os.environ, execution.authority(launch), SOFTWARE_FACTORY_COMPONENT='worker'):
            self.factory('execution', 'activate', dispatch)
        return launch, live, stop, assignment, path, host

    def test_approved_restart_does_not_cover_a_different_legacy_host(self):
        launch, live, stop, *_ = self.approved_restart(history='restarted')
        self.observe(*self.coordinators, self.producer, live)
        with patch.dict(os.environ, execution.authority(launch), SOFTWARE_FACTORY_COMPONENT='worker'):
            self.factory(*stop, status=1, violation='continuity_held')
        self.assertFalse(Path(launch['dispatch'] + '.continuity.continue.json').exists())

    def test_approved_restart_can_continue_only_with_original_evidence(self):
        launch, live, stop, *_ = self.approved_restart(history='continued')
        with patch.dict(os.environ, execution.authority(launch), SOFTWARE_FACTORY_COMPONENT='worker'):
            self.observe(*self.coordinators, self.producer, live, self.reviewer)
            self.factory(*stop, status=1, violation='continuity_held')
            self.observe(*self.coordinators, self.producer, live)
            claim = self.factory(*stop)
            self.assertEqual(claim['action'], 'continue_current_assignment')
            self.journal.session.write_text(self.journal.session.read_text().replace('Confirm this historical reviewer', 'Reject this reviewer'))
            self.factory(*stop, '--resumed', claim['stop_sha256'], status=1, violation='approval_required')
            self.assertFalse(Path(launch['dispatch'] + '.continuity.exit.json').exists())

    def test_a_verdict_published_before_release_is_accepted_once_its_vanished_host_is_retired(self):
        # Recovery guide, retirement authority: a published outcome waits for release; a working writer is
        # never retired; when its host is gone only the open execution is retired, then the original is accepted.
        launch, live, _, assignment, path, host = self.approved_restart()
        with patch.dict(os.environ, execution.authority(launch), SOFTWARE_FACTORY_COMPONENT='worker'):
            verdict = self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'REQUEST_CHANGES',
                                   '--body', self.body, '--evidence-ref', self.evidence['path'])
        receipt = dict(host, assignment=assignment, turn='another-turn', hostDigest=digest(Path(str(path) + '.host.json')),
                       verdictDigest=verdict['sha256'])
        (path.parent / 'review-again.1.settled.json').write_bytes(_native(receipt))
        accept = ('handoff', 'accept', self.new_review, 'review-again', '1', '--writer', launch['name'],
                  '--digest', verdict['sha256'])
        retire = ('execution', 'retire', launch['dispatch'], '--execution-id', launch['execution_id'],
                  '--generation', '1', '--authorized', '--writer-inactive', '--reason', 'Host gone after publication')
        self.factory(*accept, status=1, violation='execution_held')
        self.observe(*self.coordinators, self.producer, dict(live, agent_status='working'))
        self.factory(*retire, status=1, violation='execution_held')
        self.observe(*self.coordinators, self.producer)
        self.factory(*retire)
        self.factory(*accept)
        self.assertEqual(metadata(Path(verdict['outcome']))['verdict'], 'REQUEST_CHANGES')

    def test_restart_approval_covers_peer_continuation_not_ticket_transfer(self):
        launch, live, _, assignment, path, host = self.approved_restart()
        prepared = self.factory('dispatch', 'prepare', self.new_review, 'fresh-b', '--assignment', 'other',
                                '--writer', 'independent-b', '--attempt', '1', '--body', self.body)
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            peer = self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        bind(peer['dispatch'], 'w2:p9', 'other-session')
        self.observe(*self.coordinators, self.producer, live, agent('w2:p9', 'other-session', peer['name'], 'idle', self.root))
        actor = dict(execution.authority(peer), SOFTWARE_FACTORY_COMPONENT='worker')
        stop = ('continuity', 'worker', peer['dispatch'], '--stop', 'other-session', str(self.root / 'other.jsonl'))
        with patch.dict(os.environ, actor):
            self.factory('execution', 'activate', peer['dispatch'])
            claim = self.factory(*stop)
        with patch.dict(os.environ, execution.authority(launch), SOFTWARE_FACTORY_COMPONENT='worker'):
            verdict = self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'REQUEST_CHANGES',
                                   '--body', self.body, '--evidence-ref', self.evidence['path'])
            self.factory('execution', 'release', launch['dispatch'])
        receipt = dict(host, assignment=assignment, turn='another-turn', hostDigest=digest(Path(str(path) + '.host.json')),
                       verdictDigest=verdict['sha256'])
        (path.parent / 'review-again.1.settled.json').write_bytes(_native(receipt))
        self.factory('handoff', 'accept', self.new_review, 'review-again', '1', '--writer', launch['name'], '--digest', verdict['sha256'])
        with patch.dict(os.environ, actor):
            self.assertEqual(self.factory(*stop, '--resumed', claim['stop_sha256'])['action'], 'reconcile_retirement')
        self.factory('execution', 'retire', peer['dispatch'], '--execution-id', peer['execution_id'], '--generation', '1',
                     '--authorized', '--writer-inactive', '--reason', 'Stopped without verdict')
        self.factory('dispatch', 'settle', peer['dispatch'], '--authorized', '--writer-inactive', '--reason', 'No publication')
        self._blocked()
        result = self.factory('execution', 'reconcile', self.record)
        self.assertEqual(result['action'], 'request_legacy', result)
        self.assertEqual(result['writers'][self.launch['dispatch']], 'legacy_unknown')

    def replacement(self):
        self.predecessor(prior_boot=True)
        self.successor()
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'))
        token = self.resolve('replace')['token']
        return ('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'], '--review-token', token)

    @process_policy.real_processes('concurrency')
    def test_vf097(self):
        args = self.replacement()
        cmd = [cli.FACTORY, '--root', self.root, *args]
        processes = [subprocess.Popen(cmd, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        results = [p.communicate(timeout=20) for p in processes]
        self.assertEqual(sorted(p.returncode for p in processes), [0, 1], results)
        winner, = (json.loads(out)['data'] for p, (out, _) in zip(processes, results) if p.returncode == 0)
        actual = self.factory('execution', 'inspect', self.current['dispatch'])
        self.assertEqual(actual['execution_id'], winner['execution_id'])
        self.assertEqual(actual['state'], 'reserved')

    @process_policy.real_processes('crash-injection')
    def test_vf098(self):
        args = self.replacement()
        claim = Path(self.current['dispatch'] + '.launch.json')
        execution.ExecutionFixture.interrupt_after_link(self, claim, *args)
        original = claim.read_bytes()
        self.factory(*args, status=1)
        self.assertEqual(claim.read_bytes(), original)
        self.assertEqual(self.factory('execution', 'inspect', self.current['dispatch'])['state'], 'reserved')
        self.assertFalse(Path(self.current['outcome']).exists())

    def test_vf099(self):
        args = self.replacement()
        self.factory(*args)
        previous = self.actor['SOFTWARE_FACTORY_EXECUTION_DISPATCH']
        original = Path(metadata(Path(previous))['outcome'])
        before = digest(original)
        with patch.dict(os.environ, self.actor):
            self.factory('artifact', 'verdict', previous, '--verdict', 'BLOCKED', '--body', self.body,
                         status=1, violation='execution_stale')
            self.factory('artifact', 'verdict', self.current['dispatch'], '--verdict', 'BLOCKED', '--body', self.body,
                         status=1, violation='execution_stale')
        self.assertEqual(digest(original), before)
        self.assertFalse(Path(self.current['outcome']).exists())

    def test_vf102(self):
        self.pending()
        def projection():
            row, = self.factory('objective', 'inspect', self.record)['reviewRecovery']
            return row['action'], row['canBlock']
        self.assertEqual(projection(), ('request_decision', True))
        block = ('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body)
        self.factory(*block, status=1, violation='decision_required')
        request = self.journal.cli(*self.request)
        self.answer(request)
        self.journal.cli(*self.apply, request['request'])
        self.assertEqual(projection(), ('replace', False))
        self.factory(*block, '--decision', 'Wait for the historical reviewer', status=1, violation='review_recovery')

    def test_blocked_ticket_invalidates_pending_reviewer_approval(self):
        self.pending()
        request = self.journal.cli(*self.request)
        self.answer(request)
        blocked = self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                               '--decision', 'Confirm historical reviewer inactivity')
        self.assertEqual(blocked['status'], 'BLOCKED')
        self.resolve('hold')
        self.journal.cli(*self.apply, request['request'], status=1, violation='review_held')
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())

    def test_unknown_effect_blocks_even_with_pending_review(self):
        self.pending()
        self.factory('hold', 'record', self.record, 'send', '--effect', 'ledger')
        self.resolve('hold')
        blocked = self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body)
        self.assertEqual(blocked['status'], 'BLOCKED')

    def test_active_ticket_with_only_b_requires_preparing_a_before_escalation(self):
        self._journal()
        review = self.review_round('architecture', 'full')
        verdict = self.publish(review, 'fresh-b', self.evidence, writer='independent-b')
        before = digest(verdict)
        view = self.factory('execution', 'reconcile', self.record)
        self.assertEqual(view['action'], 'active_delivery', view)
        projected = self.factory('objective', 'inspect', self.record)['reviewRecovery']
        self.assertEqual(view['reviewRecovery'], projected)
        step, = projected
        self.assertEqual((step['action'], step['round'], step['canBlock']), ('prepare', str(review), False))
        body = self.root / 'body.md'
        self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', body,
                     '--decision', 'Confirm historical reviewer inactivity', status=1, violation='review_recovery')
        self.current = self.factory('dispatch', 'prepare', review, 'contextual-a', '--assignment', 'review-current',
                                    '--writer', 'context', '--attempt', '1', '--body', body)
        self.resolve('start')
        self.factory('dispatch', 'settle', self.current['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Withdrawn before submission')
        next_step, = self.factory('execution', 'reconcile', self.record)['reviewRecovery']
        self.assertEqual((next_step['action'], next_step['attempt']), ('prepare', 2))
        self.assertEqual(digest(verdict), before)

    def test_vf103(self):
        args = self.replacement()
        verdict = self.publish(self.new_review, 'fresh-b', self.evidence, writer='independent-b')
        original = verdict.read_bytes()
        self.factory(*args)
        self.assertEqual(verdict.read_bytes(), original)
        item, = (a for a in metadata(self.new_review)['assignments'] if a['role'] == 'fresh-b')
        self.assertEqual(item['outcome_sha256'], digest(verdict))
        self.factory('gate', 'check', self.new_review, '--binding', metadata(self.new_review)['binding'], status=1)

    def test_vf104(self):
        args = self.replacement()
        verdict = self.publish(self.new_review, 'fresh-b', self.evidence, writer='independent-b')
        before = digest(verdict)
        manifest = json.loads(Path(metadata(self.new_review)['manifest']).read_bytes())
        artifact = self.delivery / manifest['artifact'][0]['path']
        artifact.write_text('Changed candidate after independent approval')
        self.factory(*args, status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())
        self.assertEqual(digest(verdict), before)
