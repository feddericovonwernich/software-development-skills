import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from support import journal as journal_fixture
from support.cli import FACTORY
from support.continuity import StructuredHerdr, agent, bind
from support.execution import authority
from support.handoff import HandoffFixture, digest, metadata
from support.retry import capability
from support.run_layout import RUN

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import continuity
from factorylib.cli.run import resume_check


class WorkerContinuityTest(StructuredHerdr, HandoffFixture):
    initial_gate = 'final'

    def test_vf028_retains_claim_until_explicit_settlement(self):
        self.install_snapshot()
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), HERDR_PANE_ID='w1:p1'))
        body = self.root / 'dispatch-body.md'
        body.write_text('Produce AC1.')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'ac1',
                                '--attempt', '1', '--body', body)
        dispatch, outcome = (prepared[key] for key in ('dispatch', 'outcome'))
        reserve = ('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        self.factory(*reserve)
        claim, host = bind(dispatch, 'w1:p2', 'worker-session')
        original_claim, original_host = claim.read_bytes(), host.read_bytes()
        own = agent('w1:p1', 'owner-session', 'orchestrator', 'idle', self.root)

        def inspect():
            data = self.factory('continuity', 'delivery', self.record)
            self.assertEqual(claim.read_bytes(), original_claim)
            self.assertEqual(host.read_bytes(), original_host)
            return data, data['workers'][0]

        for status, expected in [('working', 'waiting'), ('blocked', 'blocked'), ('done', 'attention')]:
            self.observe(own, agent('w1:p2', 'worker-session', 'author', status, self.root))
            delivery, worker = inspect()
            self.assertEqual(delivery['state'], expected)
            self.assertEqual(worker['state'], 'interrupted' if status == 'done' else status)
            self.assertEqual(worker['publication'], 'missing')
        self.assertEqual(worker['action'], 'reconcile_publication')
        self.assertEqual(delivery['next']['action'], worker['action'])
        self.assertEqual(delivery['recovery_command'], ['objective', 'inspect', str(self.record)])
        self.factory(*reserve, status=1)

        receipt = Path(outcome + '.receipt.json')
        receipt.write_text('Committed before interruption')
        self.assertEqual(inspect()[1]['publication'], 'partial')
        self.observe(own, agent('w1:p2', 'replacement-session', 'author', 'done', self.root))
        self.assertEqual(inspect()[1]['state'], 'unknown')
        self.observe(own, agent('w2:p2', 'worker-session', 'author', 'done', self.root))
        self.assertEqual(inspect()[1]['state'], 'interrupted')
        self.observe(own, extra_panes=[dict(pane_id='w1:p2', workspace_id='w1')])
        self.assertEqual(inspect()[1]['state'], 'unknown')
        self.observe(own)
        self.assertEqual(inspect()[1]['state'], 'missing')
        with patch.dict(os.environ, HERDR_ENV='0'):
            self.assertEqual(inspect()[1]['state'], 'unknown')
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive',
                     '--digest', digest(receipt), '--reason', 'Controlled lost pane; writer independently checked inactive')
        self.assertEqual(inspect()[1]['publication'], 'retired')
        self.factory(*reserve, status=1)

    def test_repeated_worker_exit_requires_retirement_and_stall(self):
        self.install_snapshot()
        body = self.delivery / 'assignment.md'
        body.write_text('Implement the zero count for an empty run list.')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'count',
                                '--attempt', '1', '--body', body)
        dispatch, outcome = prepared['dispatch'], prepared['outcome']
        self.factory('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        claim, host = bind(dispatch, 'w1:p2', 'worker-session')
        before = claim.read_bytes(), host.read_bytes()
        inspect = ('continuity', 'worker', dispatch)
        live = agent('w1:p2', 'worker-session', 'counter', 'idle', self.root)
        for invalid in [dict(live, agent_status='working'), dict(live, agent_status='blocked'),
                        dict(live, cwd='/different'), agent('w1:p2', 'replacement', 'counter', 'idle', self.root)]:
            self.observe(invalid)
            self.factory(*inspect, status=1, violation='continuity_held')
        self.observe(live, agent('w1:p3', 'worker-session', 'counter', 'working', self.root))
        self.factory(*inspect, status=1, violation='continuity_held')
        self.observe(live)
        receipt = Path(outcome + '.receipt.json')
        receipt.write_text('uncertain')
        self.factory(*inspect, status=1, violation='continuity_held')
        receipt.unlink()
        first = self.factory(*inspect)
        self.assertEqual(first['session'], {'id': 'worker-session'})
        self.assertEqual(first['continuation'], dict(dispatch=dispatch, outcome=outcome, dispatch_sha256=prepared['sha256'],
                                                    claim_sha256=digest(claim), host_sha256=digest(host)))
        marker = json.dumps(first['continuation'])
        continued = Path(dispatch + '.continuity.continue.json')
        for invalid in ('{', '{}'):
            continued.write_text(invalid)
            self.factory(*inspect, status=1, violation='continuity_held')
        continued.write_text(marker)
        delivery = ('continuity', 'delivery', self.record)
        self.assertEqual(self.factory(*delivery)['workers'][0]['action'], 'reconcile_continuation')
        self.assertEqual(self.factory(*inspect)['action'], 'reconcile_continuation')
        self.observe(dict(live, agent_status='done'))
        Path(dispatch + '.continuity.exit.json').write_text(marker)
        self.factory(*inspect, status=1, violation='continuity_held')
        self.assertEqual(self.factory(*delivery)['workers'][0]['action'], 'reconcile_retirement')
        self.assertFalse(Path(outcome).exists())
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive',
                     '--reason', 'Original session stopped twice; confirmed inactive and no effects')
        objective = ('objective', 'inspect', self.record, 'ac1')
        state, = self.factory(*objective)['objectives']
        self.assertEqual(state['actions'], ['settle'])
        self.assertEqual(state['attempts'][0]['disposition'], 'NO_PROGRESS')
        record = ('retry', 'record', self.record, 'ac1', '--assignment', 'count', '--attempt', '1', '--disposition')
        self.factory(*record, 'resolved', status=1, violation='recovery_required')
        self.factory(*record, 'stalled')
        self.assertEqual(self.factory(*objective)['objectives'][0]['retry']['roundStalls'], 1)
        self.assertEqual((claim.read_bytes(), host.read_bytes()), before)

    def test_only_receipted_unaccepted_original_is_ready(self):
        self.install_snapshot()
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), HERDR_PANE_ID='w1:p1'))
        evidence = self.capture_evidence(self.round)
        fields, body = self.root / 'fields.json', self.root / 'body.md'
        body.write_text('Implemented the zero count for an empty run list.')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'author-1',
                                '--attempt', '1', '--body', body)
        writer = prepared['writer']  # The factory names the session (ADR-044).
        fields.write_text(json.dumps(dict(writer=writer, status='COMPLETE', evidence=[evidence])))
        dispatch, outcome = prepared['dispatch'], Path(prepared['outcome'])
        self.factory('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        bind(dispatch, 'w1:p2', 'worker-session')
        (self.root / 'summary.py').write_text('def summary(runs):\n    return len(runs)\n')
        self.factory('artifact', 'publish', self.record, outcome.relative_to(self.delivery), '--fields', fields, '--body', body)
        own = agent('w1:p1', 'owner-session', 'orchestrator', 'idle', self.root)
        sender = agent('w1:p2', 'worker-session', writer, 'done', self.root)
        read = ('continuity', 'delivery', self.record)
        self.observe(own)
        observed = self.factory(*read)['workers'][0]
        self.assertEqual((observed['state'], observed.get('action')), ('settled', 'validate_handoff'), observed)
        self.assertNotIn('wake', observed)
        self.observe(own, sender)
        receipt = Path(str(outcome) + '.receipt.json')
        observed = self.factory(*read)['workers'][0]
        self.assertEqual(observed['wake']['outcome_sha256'], digest(outcome))
        self.assertEqual(observed['wake']['receipt_sha256'], digest(receipt))
        Path(dispatch + '.continuity.wake.json').write_text(json.dumps(observed['wake']))
        self.assertNotIn('wake', self.factory(*read)['workers'][0])
        original = receipt.read_bytes()
        receipt.unlink()
        self.assertEqual(self.factory(*read)['workers'][0]['publication'], 'invalid')
        receipt.write_bytes(original)
        self.factory('handoff', 'accept', self.round, 'author-1', '1', '--digest', digest(outcome), '--writer', writer)
        self.assertEqual(self.factory(*read)['workers'][0]['publication'], 'accepted')
        outcome.unlink()
        problems = resume_check(SimpleNamespace(record=self.record, root=self.root))['violations']
        missing, = [item for item in problems if item['code'] == 'accepted_outcome_missing']
        self.assertIn('author-1', missing['message'])


class ReviewerContinuityTest(TestCase):
    def reviewers(self, *, continued=False):
        from support.execution import authority
        from support.review import ReviewFixture

        for role in ('fresh-b', 'independent'):
            f = ReviewFixture()
            self.addCleanup(f.doCleanups)
            f.setUp()
            if role == 'fresh-b':
                f.predecessor(managed=True, live=True, finish=continued)
                if continued:
                    f.successor()
                    contextual = f.continue_active()
                    f.review = f.new_review
            else:
                f.initial_gate = 'final'
                HandoffFixture.setUp(f)
                f.review = f.review_round()
                f.body = f.root / 'body.md'
            prepared = f.factory('dispatch', 'prepare', f.review, role, '--assignment', 'review',
                                 '--attempt', '1', '--body', f.body)
            with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
                launch = f.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
            session = 'reviewer-session'
            bind(prepared['dispatch'], 'w1:p2', session)
            actor = dict(authority(launch), SOFTWARE_FACTORY_COMPONENT='worker')
            with patch.dict(os.environ, actor):
                f.factory('execution', 'activate', prepared['dispatch'])
            live = agent('w1:p2', session, 'reviewer', 'idle', f.root)
            if role == 'independent':
                f.observe(f.producer, live)
                yield f, launch, actor, session
            elif continued:
                working = dict(f.reviewer, agent_status='working')
                stop = ('continuity', 'worker', launch['dispatch'], '--stop', session, str(f.root / 'session.jsonl'))
                with patch.dict(os.environ, actor):
                    f.observe(dict(f.producer, agent_status='working'), working, live)
                    f.factory(*stop, status=1, violation='continuity_held')
                    f.observe(f.producer, working, live)
                    invalid = Path(str(f.start) + '.invalidated')
                    invalid.touch()
                    f.factory(*stop, status=1, violation='review_held')
                    invalid.unlink()
                self.assertFalse(Path(launch['dispatch'] + '.continuity.continue.json').exists())
                yield f, launch, actor, session
                f.observe(f.producer, f.reviewer, live)
                yield f, contextual, f.actor, f.session
            else:
                f.observe(f.producer, f.reviewer, dict(live, agent_status='working'))
                yield f, f.launch, f.actor, f.session
                f.observe(f.producer, f.reviewer, live)
                yield f, launch, actor, session

    def test_an_interrupted_continuation_resumes_without_a_retry_model(self):
        # ADR-035: the original ran Reviewer A's retained model; its continuation names none, and resuming it after
        # an interruption checks the same slot, under the same prerequisite.
        from support.review import ReviewFixture
        f = ReviewFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        opus = capability('architectureReviewerA')[1]
        f.predecessor(managed=True, live=True, retained=opus)
        retry = ('retry', 'record', f.record, 'review', '--attempt', '1')
        f.factory(*retry, '--assignment', 'review-first', '--disposition', 'resolved', '--actual-model', opus,
                  '--reason', 'Verdict accepted')
        f.factory(*retry, '--assignment', 'review-again', '--disposition', 'strategy', '--reason', 'Re-review',
                  '--expected', 'A verdict')
        f.successor('--prerequisite', 'review')
        contextual = f.continue_active()
        self.assertNotIn('model', contextual)
        f.observe(f.producer, f.reviewer)
        stop = ('continuity', 'worker', contextual['dispatch'], '--stop', f.session, str(f.root / 'session.jsonl'))
        with patch.dict(os.environ, f.actor):
            self.assertEqual(f.factory(*stop)['action'], 'continue_current_assignment')

    def test_reviewer_bs_stall_never_halts_a_resuming_continuation(self):
        # B's stall, under B's own budget, leaves A's continuation resuming under A's (ADR-035).
        from support.review import ReviewFixture
        f = ReviewFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.predecessor(managed=True, live=True, prerequisite='review', prior_stalls=1)
        f.successor('--prerequisite', 'review')
        contextual = f.continue_active()
        for n in (1, 2):
            b = f.factory('dispatch', 'prepare', f.new_review, 'fresh-b', '--assignment', f'b-{n}', '--attempt', str(n),
                          '--body', f.body, '--prerequisite', 'review-b')
            f.factory('dispatch', 'settle', b['dispatch'], '--authorized', '--never-launched', '--reason', 'Failed')
            f.factory('retry', 'record', f.record, 'review-b', '--assignment', f'b-{n}', '--attempt', str(n),
                      '--disposition', 'stalled')
        self.assertTrue(f.factory('retry', 'inspect', f.record, 'review-b')['haltEquivalent'])
        self.assertFalse(f.factory('retry', 'inspect', f.record, 'review')['haltEquivalent'])
        f.observe(f.producer, f.reviewer)
        stop = ('continuity', 'worker', contextual['dispatch'], '--stop', f.session, str(f.root / 'session.jsonl'))
        with patch.dict(os.environ, f.actor):
            self.assertEqual(f.factory(*stop)['action'], 'continue_current_assignment')

    def test_vf100(self):
        for f, launch, actor, session in self.reviewers(continued=True):
            with self.subTest(role=launch['review_mode']):
                dispatch = launch['dispatch']
                stop = ('continuity', 'worker', dispatch, '--stop', session, str(f.root / 'session.jsonl'))
                first = Path(dispatch + '.continuity.continue.json')
                receipt = Path(launch['outcome'] + '.receipt.json')
                with patch.dict(os.environ, actor):
                    f.factory(*stop[:-2], 'wrong-session', stop[-1], status=1, violation='continuity_held')
                    receipt.write_text('partial')
                    f.factory(*stop, status=1, violation='continuity_held')
                    self.assertEqual(receipt.read_text(), 'partial')
                    self.assertFalse(first.exists())
                    receipt.unlink()
                    claim = f.factory(*stop)
                    self.assertEqual(claim['action'], 'continue_current_assignment')
                    self.assertEqual(claim['stop_sha256'], digest(first))
                    self.assertEqual(json.loads(first.read_bytes()), claim['continuation'])
                    replay = f.factory(*stop)
                    self.assertEqual(replay['action'], 'reconcile_continuation')
                    self.assertNotIn('stop_sha256', replay)
                    verdict = f.factory('artifact', 'verdict', dispatch, '--verdict', 'BLOCKED', '--body', f.body)
                    f.factory(*stop, '--resumed', claim['stop_sha256'], status=1, violation='continuity_held')
                    self.assertEqual(digest(first), claim['stop_sha256'])
                    self.assertEqual(digest(Path(verdict['outcome'])), verdict['sha256'])
                    self.assertFalse(Path(dispatch + '.continuity.exit.json').exists())

    def test_vf101(self):
        for f, launch, actor, session in self.reviewers():
            with self.subTest(role=launch['review_mode']):
                dispatch = launch['dispatch']
                stop = ('continuity', 'worker', dispatch, '--stop', session, str(f.root / 'session.jsonl'))
                retained = [Path(dispatch + suffix) for suffix in ('', '.launch.json', '.launch.host.json')]
                originals = [path.read_bytes() for path in retained]
                last = Path(dispatch + '.continuity.exit.json')
                with patch.dict(os.environ, actor):
                    claim = f.factory(*stop)
                    f.factory(*stop, '--resumed', '0' * 64, status=1, violation='continuity_held')
                    self.assertFalse(last.exists())
                    resumed = (*stop, '--resumed', claim['stop_sha256'])
                    self.assertEqual(f.factory(*resumed)['action'], 'reconcile_retirement')
                    f.factory(*resumed, status=1, violation='continuity_held')
                delivery = f.factory('continuity', 'delivery', f.record)
                row, = (w for w in delivery['workers'] if w['dispatch'] == dispatch)
                self.assertEqual((row['publication'], row['action']), ('missing', 'reconcile_retirement'))
                self.assertEqual(digest(last), claim['stop_sha256'])
                self.assertEqual([path.read_bytes() for path in retained], originals)
                self.assertFalse(Path(launch['outcome']).exists())
                self.assertFalse(Path(dispatch + '.settled.md').exists())


class TicketContinuityTest(StructuredHerdr, HandoffFixture):
    # Reuse the real managed journal fixture without inheriting its unrelated tests.
    fixture = journal_fixture.JournalFixture
    git, cli, save = fixture.git, fixture.cli, fixture.save
    plan, first_dispatch, start = fixture.plan, fixture.first_dispatch, fixture.start
    ticket = fixture.ticket

    def setUp(self):
        self.fixture.setUp(self)
        self.install_snapshot()

    def test_managed_worker_respects_owner_and_question_before_continuing(self):
        prepared = self.start()
        pin = self.cli(*self.pin)
        self.cli('assignment', 'reserve-ticket', self.factory, RUN, self.ticket,
                 '--attempt', '1', '--digest', prepared['sha256'])
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'init', RUN, self.ticket, '--factory-run', self.factory, '--owner', self.orchestrator)
            self.cli('run', 'route', pin['record'], '--mode', 'light', '--predecessor', 'present',
                     '--reason', 'Count records using the original baseline')
        self.cli('ticket', 'transition', 'demo', self.ticket, '--to', 'In Progress', '--authorize',
                 '--preflight', '--reason', 'Original count assignment')
        with patch.object(self, 'root', self.worktree):
            ledger = self.cli('round', 'create', pin['record'], 'final', '1', '--mode', 'light',
                              '--binding', 'a' * 64, '--decision', 'Verify the count')['round']
            worker = self.cli('dispatch', 'prepare', ledger, 'author', '--assignment', 'count',
                              '--attempt', '1', '--body', self.body)
            dispatch = worker['dispatch']
            with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
                launch = self.cli('dispatch', 'reserve', dispatch, '--digest', worker['sha256'])
                with patch.dict(os.environ, authority(launch)):
                    self.cli('execution', 'activate', dispatch)
            bind(dispatch, 'w2:p2', 'worker-session')
            live = agent('w2:p2', 'worker-session', 'counter', 'idle', self.worktree)
            owner = agent('w2:p1', 'ticket-session', self.orchestrator, 'idle', self.worktree)
            with patch.dict(os.environ, authority(launch)):
                self.observe(live)
                self.cli('continuity', 'worker', dispatch, status=1, violation='continuity_held')
                self.observe(live, owner)
                with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_GENERATION=str(launch['generation'] + 1)):
                    # Fence a stale caller before even looking up its chosen dispatch.
                    self.cli('continuity', 'worker', dispatch + '.missing', status=1, violation='execution_stale')
                ready = self.cli('continuity', 'worker', dispatch)
            self.assertEqual(ready['action'], 'continue_current_assignment')
            self.observe(owner)
            absent, = self.cli('continuity', 'delivery', pin['record'])['workers']
            self.assertEqual(absent['wake'], dict(ready['continuation'], missing=True))
            self.observe(live, owner)
        identity = (self.factory, RUN, self.ticket)
        self.cli('question', 'create', *identity, '--assignment', pin['assignment'],
                 '--writer', self.orchestrator, '--body', self.body)
        with patch.object(self, 'root', self.worktree), patch.dict(os.environ, authority(launch)):
            self.cli('continuity', 'worker', dispatch, status=1, violation='continuity_held')
        self.cli('question', 'answer', *identity, '1', '--assignment', pin['assignment'],
                 '--writer', pin['writer'], '--body', self.body)
        with patch.object(self, 'root', self.worktree):
            for event in ('continue', 'exit'):
                Path(f'{dispatch}.continuity.{event}.json').write_text(json.dumps(ready['continuation']))
            observation, = self.cli('continuity', 'delivery', pin['record'])['workers']
            self.assertEqual(observation['wake'], ready['continuation'])
            self.observe(live, dict(owner, agent_status='working'))
            self.assertNotIn('wake', self.cli('continuity', 'delivery', pin['record'])['workers'][0])

    def test_vf029_same_pin_wait_interrupt_and_handoff(self):
        prepared = self.start()
        pin = self.cli(*self.pin)
        record = Path(pin['record'])
        own = agent('w1:p1', 'factory-session', 'factory', 'idle', self.root)
        reserve = ('assignment', 'reserve-ticket', self.factory, RUN, self.ticket,
                   '--attempt', '1', '--digest', prepared['sha256'])
        self.observe(own)
        command = ('continuity', 'factory', RUN)
        self.assertEqual(self.cli(*command)['tickets'][0]['state'], 'prepared')
        self.cli(*reserve)
        claim, host = bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        self.assertEqual(self.cli(*command)['tickets'][0]['state'], 'unknown')
        result = record.parent / 'outcome-01.md'
        result.touch()
        self.assertIn('without the pinned delivery', self.cli(*command)['tickets'][0]['reason'])
        result.unlink()
        uninitialized = dict(record=str(record), ticket_run=str(self.worktree / 'ticket-run.md'))
        for status, pending, expected in [('idle', [], 'uninitialized'), ('blocked', [], 'blocked'), ('idle', [1], 'blocked')]:
            self.assertEqual(continuity._delivery(uninitialized, None, status, pending)['state'], expected)
        with patch.object(self, 'root', self.worktree):
            opened = self.cli('run', 'init', RUN, self.ticket, '--factory-run', self.factory, '--owner', self.orchestrator)
        self.cli('ticket', 'transition', 'demo', self.ticket, '--to', 'In Progress', '--authorize',
                 '--preflight', '--reason', 'Approved summary design')
        delivery = Path(opened['delivery_root'])
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'route', record, '--mode', 'full', '--predecessor', 'absent',
                     '--reason', 'No existing summary executable')
            round_file = Path(self.cli('round', 'create', record, 'architecture', '1',
                                       '--binding', 'a' * 64, '--decision', 'Design summary counts')['round'])
            worker = self.cli('dispatch', 'prepare', round_file, 'author', '--assignment', 'design',
                              '--attempt', '1', '--body', self.body)
            launch = ('dispatch', 'reserve', worker['dispatch'], '--digest', worker['sha256'])
            self.cli(*launch)
            worker_claim, worker_host = bind(worker['dispatch'], 'w2:p2', 'design-session')
            design = self.root / 'design.md'
            design.write_text('Count entries with len(runs); an empty list returns zero.')
            destination = (round_file.parent / 'evidence/design.md').relative_to(delivery)
            evidence = self.cli('evidence', 'capture', record, design, destination)
            fields = self.root / 'fields.json'
            fields.write_text(json.dumps(dict(writer=worker['writer'], status='COMPLETE', evidence=[evidence])))
            outcome = Path(worker['outcome'])
            self.cli('artifact', 'publish', record, outcome.relative_to(delivery), '--fields', fields, '--body', design)
        sender = agent('w2:p2', 'design-session', worker['writer'], 'done', self.worktree)
        originals = {p: p.read_bytes() for p in (claim, host, record, self.factory, worker_claim, worker_host,
                                                Path(worker['dispatch']), outcome, Path(str(outcome) + '.receipt.json'),
                                                delivery / destination)}

        def observe(status):
            self.observe(own, sender, *([agent('w2:p1', 'ticket-session', self.orchestrator, status, self.worktree)]
                                        if status else []))
            data = self.cli(*command)
            self.assertEqual(data['coordinator'], 'idle')
            for path, before in originals.items():
                self.assertEqual(path.read_bytes(), before)
            return data['tickets'][0]

        self.assertEqual(observe('working')['state'], 'working')
        self.assertEqual(observe('blocked')['state'], 'blocked')
        self.assertEqual(observe('done')['action'], 'reconcile_same_pin')
        interrupted = observe(None)
        self.assertEqual((interrupted['state'], interrupted['record'], interrupted['attempt']), ('interrupted', str(record), 1))
        self.assertEqual(interrupted['action'], 'reconcile_same_pin')
        pending, = interrupted['delivery']['workers']
        self.assertEqual(pending['publication'], 'ready')
        self.assertNotIn('wake', pending)
        self.cli(*reserve, status=1)
        observe('idle')
        with patch.object(self, 'root', self.worktree):
            self.cli(*launch, status=1)
            resumed = self.cli('run', 'resume-check', record, status=1, violation='outcome_missing')
            self.assertEqual((resumed['record'], resumed['owner']), (str(record), self.orchestrator))
            inspection = self.cli('continuity', 'delivery', record)
            self.assertEqual((inspection['coordinator_pane'], inspection['coordinator_session']),
                             ('w2:p1', {'id': 'ticket-session'}))
            ready, = inspection['workers']
            self.assertEqual(ready['wake']['outcome_sha256'], digest(outcome))
            self.assertEqual(ready['action'], 'validate_handoff')
            identity = (round_file, ready['assignment'], str(ready['attempt']))
            validated = self.cli('handoff', 'validate', *identity)
            self.assertEqual(validated['outcome']['evidence'], [evidence])
            self.cli('handoff', 'accept', *identity, '--writer', ready['writer'], '--digest', validated['sha256'])
            accepted, = metadata(round_file)['assignments']
            self.assertEqual(accepted['outcome_sha256'], digest(outcome))
            checked = self.cli('run', 'resume-check', record)
            self.assertEqual(checked['ownership'], resumed['ownership'])
            self.assertEqual(checked['renewals'], [])
            self.assertEqual(checked['rounds'][0]['assignments'][0]['launchState'], 'accepted')
            self.assertEqual(list(delivery.rglob('*.launch.json')), [worker_claim])
            self.assertEqual(list(record.parent.glob('*.launch.json')), [claim])
        settled, = observe('idle')['delivery']['workers']
        self.assertEqual(settled['publication'], 'accepted')
        self.assertNotIn('wake', settled)
        self.assertIsNone(settled['action'])

        identity = (self.factory, RUN, self.ticket)
        self.cli('question', 'create', *identity, '--assignment', pin['assignment'],
                 '--writer', self.orchestrator, '--body', self.body)
        waiting = observe('idle')
        self.assertEqual((waiting['state'], waiting['delivery']['questions']), ('blocked', [1]))
        self.assertNotIn('action', waiting)
        self.cli('question', 'answer', *identity, '1', '--assignment', pin['assignment'],
                 '--writer', pin['writer'], '--body', self.body)
        self.assertEqual(observe('idle')['state'], 'idle')

        self.cli('ticket', 'transition', 'demo', self.ticket, '--to', 'Blocked', '--authorize',
                 '--reason', 'Missing baseline')
        with patch.object(self, 'root', self.worktree):
            self.cli('assignment', 'block-ticket', record, '--attempt', '1', '--body', self.body)
        handoff = observe('done')
        self.assertEqual((handoff['state'], handoff['action'], handoff['outcome_status']),
                         ('handoff_ready', 'inspect_ticket_handoff', 'BLOCKED'))
        self.assertNotIn('wake', handoff)
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)
        self.assertEqual(self.cli(*command)['tickets'][0]['state'], 'blocked')
        result.unlink()
        self.assertEqual(self.cli(*command)['tickets'][0]['state'], 'unknown')
        self.assertEqual(claim.read_bytes(), originals[claim])
        self.assertEqual(record.read_bytes(), originals[record])
