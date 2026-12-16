"""Real dispatches and verdicts with isolated native review and runtime observations."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import test_factory_journal
import test_factory_legacy
from test_factory_continuity import StructuredHerdr, agent, bind
from test_factory_execution import authority
from test_factory_handoff import HandoffFixture, digest, metadata
from test_factory_run_layout import RUN


def _native(data):
    return json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode()


def _fingerprint(*fields):
    return hashlib.sha256(_native(fields)).hexdigest()


class ReviewFixture(StructuredHerdr, HandoffFixture):
    initial_gate = 'architecture'
    pane = 'w2:p7'
    session = 'context-session'

    def setUp(self):
        self.install_snapshot()
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                                     SOFTWARE_FACTORY_EXECUTION_PROTOCOL='0'))
        self.coordinators = []
        self.observe()

    def _journal(self):
        f = self.journal = test_factory_journal.CoordinatorJournalTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        prepared = f.start()
        pin = f.cli(*f.pin)
        self.root, self.record = f.worktree, Path(pin['record'])
        f.cli('assignment', 'reserve-ticket', f.factory, RUN, f.ticket, '--attempt', '1', '--digest', prepared['sha256'])
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        f.session = f.base / 'owner.jsonl'
        f.session.write_bytes(_native(dict(type='session', cwd=str(f.root), id='owner')) + b'\n')
        owner = agent('w1:p1', 'owner', 'factory', 'working', f.root)
        owner['agent_session'].update(kind='path', value=str(f.session))
        self.coordinators = [owner, agent('w2:p1', 'ticket-session', 'original', 'done', self.root)]
        self.observe(*self.coordinators)
        opened = self.factory('run', 'init', RUN, f.ticket, '--factory-run', f.factory, '--owner', 'original')
        self.delivery = Path(opened['delivery_root'])
        self.factory('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--reason', 'Review design')
        self._transition('In Progress', '--preflight')

    def _transition(self, target, *flags):
        f = self.journal
        f.cli('ticket', 'transition', 'demo', f.ticket, '--authorize', '--to', target, '--reason', 'Missing baseline', *flags)

    def publish(self, round_file, role, evidence, **options):
        if role == 'author':
            options['reserve'] = True
        original = super().publish(round_file, role, evidence, **options)
        if role == 'author':
            bind(original.with_name('dispatch.md'), 'w2:p3', 'author-session')
            self.producer = agent('w2:p3', 'author-session', 'worker-author', 'done', self.root)
        return original

    def predecessor(self, *, managed=True, live=False, finish=True, prior_boot=False, journal=False,
                    other_namespace=False, reused=False, attest_producer=False, offline=False, unstarted=False):
        if journal:
            self._journal()
        else:
            super().setUp()
        self.review = self.review_round('architecture', 'full')
        self.body = self.root / 'body.md'
        self.body.write_text('Specify behavior on an empty run.\n')
        if attest_producer:
            self.observe(*self.coordinators)
            self._blocked()
            self.inventory = self._approve_history()
            self._handover()
        if offline:
            self.publish(self.review, 'contextual-a', self.evidence, writer='offline', reserve=True, verdict='REQUEST_CHANGES')
        prior = self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', 'review-first',
                             '--writer', 'context', '--attempt', '2' if offline else '1', '--body', self.body)
        dispatch = prior['dispatch']
        first = self.factory('review', 'resolve', dispatch)
        self.assertEqual(first['action'], 'start', first)
        if managed:
            with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
                launch = self.factory('dispatch', 'reserve', dispatch, '--digest', prior['sha256'],
                                      '--review-token', first['token'])
        else:
            # Pre-protocol native claim: no execution reservation, generation or review token.
            launch = self.factory('dispatch', 'inspect', dispatch)
            Path(dispatch + '.launch.json').write_bytes(_native(dict(dispatch=dispatch, outcome=launch['outcome'],
                                                                     name=launch['name'], assignment=launch['assignment_id'])))
        self.launch = launch
        self.actor = dict(SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_WORKER_NAME=launch['name'],
                          SOFTWARE_FACTORY_ASSIGNMENT_ID=launch['assignment_id'], SOFTWARE_FACTORY_DISPATCH=dispatch,
                          SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), SOFTWARE_FACTORY_TICKET_ID=launch['ticket'],
                          SOFTWARE_FACTORY_RUN_ID=launch['run'], SOFTWARE_FACTORY_ATTEMPT=launch['attempt'],
                          HERDR_PANE_ID=self.pane, HERDR_WORKSPACE_ID='w2', **(authority(launch) if managed else {}))
        self.reviewer = agent(self.pane, self.session, launch['name'], 'idle', self.root)
        self.observe(*self.coordinators, self.producer, *([self.reviewer] if live else []))
        series = _fingerprint(launch['run'], launch['ticket'], launch['gate'], launch['review_scope'])
        pair = _fingerprint(launch['run'], launch['ticket'], launch['gate'], launch['round'], launch['review_binding_id'])
        directory = self.delivery / 'review-control' / series
        directory.mkdir(parents=True, mode=0o700)
        self.start = directory / 'start.json'
        self.host = directory / 'start.json.host.json'
        self.settled = directory / f"review-first.{launch['attempt']}.settled.json"
        assignment = {key: launch[key] for key in ('name', 'assignment_id', 'attempt', 'gate', 'round', 'review_scope',
                                                   'review_binding_id', 'run', 'ticket', 'dispatch', 'verdict', 'audit_manifest')}
        assignment.update(review_pair_id=pair, series=series, host_start=str(self.start), dispatch_digest=launch['sha256'],
                          audit_digest=launch['audit_sha256'])
        if managed:
            assignment['review_token'] = first['token']
        self.start.write_bytes(_native(assignment))
        if unstarted:
            return
        self.claim, self.launch_host = bind(dispatch, self.pane, self.session)
        boot = '00000000-0000-4000-8000-000000000001' if prior_boot else Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        namespace = 'pid:[1]' if other_namespace else os.readlink('/proc/self/ns/pid')
        pid = os.getpid()
        if live:
            self.process = self.enterContext(subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()',
                                                               '--session-id=' + self.session], cwd=self.root,
                                                              stdin=subprocess.PIPE))
            pid = self.process.pid
        ticks = int(Path(f'/proc/{pid}/stat').read_text().rsplit(') ', 1)[1].split()[19])
        instance = dict(pid=pid if live or reused else 2**31 - 1, start=str(ticks + int(reused)), scope=f'{boot}/{namespace}')
        host = dict(pane=self.pane, workspace='w2', session=self.session, name=launch['name'],
                    reservationDigest=digest(self.start), instance=instance)
        self.host.write_bytes(_native(host))
        with patch.dict(os.environ, self.actor):
            if managed:
                self.factory('execution', 'activate', dispatch)
            if not finish:
                return
            verdict = self.factory('artifact', 'verdict', dispatch, '--verdict', 'REQUEST_CHANGES', '--body', self.body,
                                   '--evidence-ref', self.evidence['path'])
            self.settled.write_bytes(_native(dict(host, assignment=assignment, turn='review-turn',
                                                 hostDigest=digest(self.host), verdictDigest=verdict['sha256'])))
            if managed:
                self.factory('execution', 'release', dispatch)
        self.factory('handoff', 'accept', self.review, launch['assignment_id'], launch['attempt'],
                     '--writer', launch['name'], '--digest', verdict['sha256'])

    def successor(self, writer='successor'):
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        source = self.root / 'corrected.md'
        source.write_text('AC1: return a zero count when the input has no records.\n')
        dest = (self.review.parent / 'evidence/corrected.md').relative_to(self.delivery)
        captured = self.factory('evidence', 'capture', self.record, source, dest)
        inputs.update(technical_artifact=captured['path'], artifact=[{k: captured[k] for k in ('path', 'sha256')}])
        self.new_review = self.bound_review('architecture', 'ticket', 4, 'full', inputs, originals)
        self.current = self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', 'review-again',
                                    '--writer', writer, '--attempt', '1', '--body', self.body)
        return self.current

    def resolve(self, action):
        decision = self.factory('review', 'resolve', self.current['dispatch'])
        self.assertEqual(decision['action'], action, decision)
        return decision

    def reserve(self, decision, **kwargs):
        return self.factory('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'],
                            '--review-token', decision['token'], **kwargs)

    def continue_active(self):
        decision = self.resolve('continue')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        bind(launch['dispatch'], decision['pane'], self.session)
        assignment = json.loads(self.start.read_bytes())
        path = self.start.parent / f"review-first.{assignment['attempt']}.next.json"
        assignment.update(assignment_id=launch['assignment_id'], round=launch['round'], dispatch=launch['dispatch'],
                          dispatch_digest=launch['sha256'], verdict=launch['verdict'], review_binding_id=launch['binding'],
                          audit_manifest=launch['audit_manifest'], audit_digest=launch['audit_sha256'],
                          review_pair_id=_fingerprint(launch['run'], launch['ticket'], launch['gate'], launch['round'], launch['binding']),
                          preceding_assignment_id='review-first', preceding_attempt=assignment['attempt'], attempt=launch['attempt'],
                          review_token=decision['token'], preceding_host_digest=digest(self.host),
                          preceding_settlement_digest=digest(self.settled), preceding_reservation_digest=digest(self.start),
                          preceding_verdict_digest=digest(Path(self.launch['verdict'])))
        path.write_bytes(_native(assignment))
        self.actor.update(authority(launch), SOFTWARE_FACTORY_ASSIGNMENT_ID=launch['assignment_id'],
                          SOFTWARE_FACTORY_DISPATCH=launch['dispatch'], SOFTWARE_FACTORY_ATTEMPT=launch['attempt'])
        with patch.dict(os.environ, self.actor):
            self.factory('execution', 'activate', launch['dispatch'])
        return launch

    def _blocked(self):
        f = self.journal
        self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                     '--decision', 'Clarify the required empty-run behavior')
        self._transition('Blocked')
        f.save(f.inspection, *f.inspect)
        f.cli(*f.accept)

    def _approve_history(self):
        f = self.journal
        request = f.cli('execution', 'legacy-request', self.record)
        legacy = test_factory_legacy.LegacyTest()
        legacy.f, legacy.form = f, request['form']
        legacy.answer()
        f.cli('execution', 'legacy-apply', self.record, '--request', request['request'])
        return json.loads(Path(request['inventory']).read_bytes())['inventory']

    def _handover(self):
        f = self.journal
        saved = f.base / 'reconciliation.json'
        f.save(saved, *f.reconcile)
        item = dict(f.item, status='Blocked', queue=None, confirmed=True, planning_verified=True)
        f.manifest.write_bytes(_native(dict(limit=1, tickets=[item], holds=[])))
        prepared = f.save(f.prepared, 'assignment', 'prepare-replacement', f.ticket, '--reconciliation', saved,
                          '--manifest', f.manifest, '--orchestrator', 'second', '--body', f.body)
        f.cli(*f.pin)
        self.factory('run', 'handover', self.record, '--attempt', '2', '--owner', 'second',
                     '--dispatch-sha256', prepared['sha256'], '--reserve')
        self._transition('In Progress', '--preflight')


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
        self.current = self.factory('dispatch', 'prepare', review, 'contextual-a', '--assignment', 'retry',
                                    '--writer', 'other', '--attempt', '2', '--body', self.root / 'body.md')
        self.resolve('hold')
        self.factory('execution', 'retire', dispatch, '--execution-id', launch['execution_id'], '--generation', '1',
                     '--authorized', '--writer-inactive', '--reason', 'Stopped before startup')
        self.resolve('hold')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive', '--reason', 'Never activated')
        self.resolve('start')
        self.assertFalse((self.delivery / 'review-control').exists())

    def _retire_without_host(self, launch, attempt):
        dispatch = launch['dispatch']
        self.factory('execution', 'retire', dispatch, '--execution-id', launch['execution_id'],
                     '--generation', str(launch['generation']), '--authorized', '--writer-inactive', '--reason', 'Stopped')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive', '--reason', 'No publication')
        self.current = self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', f'retry-{attempt}',
                                    '--writer', f'other-{attempt}', '--attempt', str(attempt), '--body', self.body)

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

    def test_retirement_after_activation_cannot_explain_a_missing_host(self):
        self.predecessor(unstarted=True)
        with patch.dict(os.environ, self.actor):
            self.factory('execution', 'activate', self.launch['dispatch'])
        self._retire_without_host(self.launch, 2)
        self.resolve('hold')
        self.factory('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'], status=1)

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
