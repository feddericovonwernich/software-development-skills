"""Reviewer dispatches with Herdr launches and their recovery."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from support import journal as journal_support
from support import legacy as legacy_support
from support.continuity import StructuredHerdr, agent, bind
from support.execution import authority
from support.handoff import HandoffFixture, digest, metadata
from support.retry import capability, seat_model
from verification import processes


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
        f = self.journal = journal_support.JournalFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        prepared = f.start()
        pin = f.cli(*f.pin)
        self.root, self.record = f.worktree, Path(pin['record'])
        f.cli('assignment', 'reserve-ticket', f.factory, f.run_id, f.ticket, '--attempt', '1', '--digest', prepared['sha256'])
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        f.session = f.base / 'owner.jsonl'
        f.session.write_bytes(_native(dict(type='session', cwd=str(f.root), id='owner')) + b'\n')
        owner = agent('w1:p1', 'owner', 'factory', 'working', f.root)
        owner['agent_session'].update(kind='path', value=str(f.session))
        self.coordinators = [owner, agent('w2:p1', 'ticket-session', 'original', 'done', self.root)]
        self.observe(*self.coordinators)
        opened = self.factory('run', 'init', f.run_id, f.ticket, '--factory-run', f.factory, '--owner', f.orchestrator)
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
                    other_namespace=False, reused=False, attest_producer=False, offline=False, unstarted=False,
                    retained=None, prerequisite=None, prior_stalls=0, strategy=False, verdict='REQUEST_CHANGES'):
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
            self.publish(self.review, 'contextual-a', self.evidence, reserve=True, verdict='REQUEST_CHANGES')
        options = ('--prerequisite', prerequisite) if prerequisite else ()
        for n in range(1, prior_stalls + 1):
            # Stalls recorded before any dispatch under the prerequisite, as an unstructured ledger has them.
            self.factory('retry', 'record', self.record, prerequisite, '--assignment', f'earlier-{n}', '--attempt',
                         str(n), '--disposition', 'stalled')
        if strategy:
            # After the stalls, the original is dispatched on the prerequisite's strategy reservation.
            self.factory('retry', 'record', self.record, prerequisite, '--assignment', 'review-first', '--attempt', '1',
                         '--disposition', 'strategy', '--reason', 'Re-review in a new turn', '--expected', 'A verdict')
        if retained:
            # Launch the original on a retry model: two stalls, then Reviewer A's seat reserves `retained` (ADR-034).
            # The stalls are unregistered, as on a ledger without structured stalls, so any seat may be reserved
            # (ADR-035).
            for n in (1, 2):
                self.factory('retry', 'record', self.record, 'review', '--assignment', f'prior-{n}', '--attempt', str(n),
                             '--disposition', 'stalled')
            self.factory('retry', 'record', self.record, 'review', '--assignment', 'review-first', '--attempt', '1',
                         '--disposition', capability('architectureReviewerA')[0], '--model', retained,
                         '--prior-model', seat_model('architectureReviewerA'),
                         '--seat', 'architectureReviewerA', '--authorizer', 'owner', '--policy', 'approved',
                         '--reason', 'Two stalls', '--expected', 'A verdict')
            options = ('--prerequisite', 'review')
        prior = self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', 'review-first',
                             '--attempt', '2' if offline else '1', '--body', self.body, *options)
        dispatch = prior['dispatch']
        first = self.factory('review', 'resolve', dispatch)
        self.assertEqual(first['action'], 'start', first)
        if not offline:
            # The first route has one shape, for a registered dispatch as for the next one (ADR-012).
            self.assertEqual((first['writer'], first['used_writers']), ('fresh', []), first)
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
        boot, namespace, *container = processes.scope().split('/')
        boot = '00000000-0000-4000-8000-000000000001' if prior_boot else boot
        namespace = 'pid:[1]' if other_namespace else namespace
        pid = os.getpid()
        if live:
            self.process = self.enterContext(subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()',
                                                               '--session-id=' + self.session], cwd=self.root,
                                                              stdin=subprocess.PIPE))
            pid = self.process.pid
        ticks = int(Path(f'/proc/{pid}/stat').read_text().rsplit(') ', 1)[1].split()[19])
        instance = dict(pid=pid if live or reused else 2**31 - 1, start=str(ticks + int(reused)), scope='/'.join((boot, namespace, *container)))
        host = dict(pane=self.pane, workspace='w2', session=self.session, name=launch['name'],
                    reservationDigest=digest(self.start), instance=instance)
        self.host.write_bytes(_native(host))
        with patch.dict(os.environ, self.actor):
            if managed:
                self.factory('execution', 'activate', dispatch)
            if not finish:
                return
            verdict = self.factory('artifact', 'verdict', dispatch, '--verdict', verdict, '--body', self.body,
                                   '--evidence-ref', self.evidence['path'])
            self.settled.write_bytes(_native(dict(host, assignment=assignment, turn='review-turn',
                                                 hostDigest=digest(self.host), verdictDigest=verdict['sha256'])))
            if managed:
                self.factory('execution', 'release', dispatch)
        self.factory('handoff', 'accept', self.review, launch['assignment_id'], launch['attempt'],
                     '--writer', launch['name'], '--digest', verdict['sha256'])

    def successor(self, *options, attempt='1', **expected):
        if not hasattr(self, 'new_review'):
            self._successor_round()
        prepared = self.factory('dispatch', 'prepare', self.new_review, 'contextual-a', '--assignment', 'review-again',
                                '--attempt', attempt, '--body', self.body, *options, **expected)
        if not expected:
            self.current = prepared
        return prepared

    def _successor_round(self):
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        source = self.root / 'corrected.md'
        source.write_text('AC1: return a zero count when the input has no records.\n')
        dest = (self.review.parent / 'evidence/corrected.md').relative_to(self.delivery)
        captured = self.factory('evidence', 'capture', self.record, source, dest)
        inputs.update(technical_artifact=captured['path'], artifact=[{k: captured[k] for k in ('path', 'sha256')}])
        self.new_review = self.bound_review('architecture', 'ticket', 4, 'full', inputs, originals)

    def _retry(self, assignment, n, disposition, *fields, **expected):
        return self.factory('retry', 'record', self.record, 'review', '--assignment', assignment, '--attempt', str(n),
                            '--disposition', disposition, *fields, **expected)

    def _reserve_a(self, n, runs=seat_model('architectureReviewerA'), **expected):
        """Reserve the retry model for Reviewer A's seat, whose lane runs `runs` under this budget."""
        model = capability('architectureReviewerA')[1]
        return self._retry(f'retry-{n}', n, 'retained' if runs == model else 'upgraded', '--model', model, '--prior-model', runs,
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
                            '--attempt', str(attempt), '--body', self.body,
                            '--prerequisite', prerequisite, **expected)

    def _stalls(self, *names, prerequisite='review'):
        # Continuations of the live original that are never launched and stall: Reviewer A's own stalls.
        for n, name in enumerate(names, 1):
            dispatch = self._continuation(name, n, prerequisite)['dispatch']
            self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Host failed')
            self.factory('retry', 'record', self.record, prerequisite, '--assignment', name, '--attempt', str(n),
                         '--disposition', 'stalled')

    def resolve(self, action):
        decision = self.factory('review', 'resolve', self.current['dispatch'])
        self.assertEqual(decision['action'], action, decision)
        return decision

    def reserve(self, decision, **kwargs):
        return self.factory('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'],
                            '--review-token', decision['token'], **kwargs)

    def continue_active(self, reserved=None):
        """Continue the live original on self.current; reserved(decision), if given, runs once it is reserved."""
        decision = self.resolve('continue')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.reserve(decision)
        if reserved:
            reserved(decision)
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

    def approve_continuation(self, launch, attempt=1):
        """Reviewer A's continuation approves the review round it continues on (new_review)."""
        path = self.start.parent / 'review-first.1.next.json'
        assignment = json.loads(path.read_bytes())
        with patch.dict(os.environ, self.actor):
            verdict = self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'APPROVED',
                                   '--body', self.body, '--evidence-ref', self.evidence['path'])
            self.factory('execution', 'release', launch['dispatch'])
        receipt = dict(json.loads(self.host.read_bytes()), assignment=assignment, turn='another-turn',
                       hostDigest=digest(self.host), reservationDigest=digest(path), verdictDigest=verdict['sha256'])
        (path.parent / f'review-again.{attempt}.settled.json').write_bytes(_native(receipt))
        self.factory('handoff', 'accept', self.new_review, 'review-again', str(attempt), '--writer', launch['name'],
                     '--digest', verdict['sha256'])

    def _blocked(self):
        f = self.journal
        # ADR-017: an untriaged rejection is not a blocker; the owner question it waits on is.
        for status in self.factory('objective', 'inspect', self.record)['reviews']:
            for role in status.get('rejected', []) if status.get('disposition') is None else ():
                seat = status['seats'][role]
                self.factory('review', 'dispose', status['round'], '--assignment', seat['assignment'],
                             '--attempt', str(seat['attempt']), '--disposition', 'external_hold',
                             '--reason', 'Clarify the required empty-run behavior')
        self._transition('Blocked')
        self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                     '--decision', 'Clarify the required empty-run behavior')
        f.save(f.inspection, *f.inspect)
        f.cli(*f.accept)

    def _approve_history(self):
        f = self.journal
        request = f.cli('execution', 'legacy-request', self.record)
        legacy = legacy_support.LegacyFixture()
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
                          '--manifest', f.manifest, '--body', f.body)
        f.cli(*f.pin)
        self.factory('run', 'handover', self.record, '--attempt', '2', '--owner', prepared['orchestrator'],
                     '--dispatch-sha256', prepared['sha256'], '--reserve')
        self._transition('In Progress', '--preflight')
