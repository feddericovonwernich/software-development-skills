"""Controlled execution faults through the selected factory installation."""

import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import cli
from support import journal
from support import rounds
from support.continuity import bind
from support.execution import ExecutionFixture, authority
from support.handoff import digest
from support.run_layout import RUN


class ExecutionTest(ExecutionFixture):
    def test_vf060(self):
        self.worker()
        claim, host = bind(self.dispatch, 'w1:p1', 'count-session')
        original = claim.read_bytes()
        first = self.cli('execution', 'inspect', self.dispatch)
        self.assertEqual((first['state'], first['execution_id'], first['generation']),
                         ('active', self.launch['execution_id'], 1))
        self.assertEqual((first['dispatch_sha256'], first['claim_sha256'], first['worktree']),
                         (digest(Path(self.dispatch)), digest(claim), str(self.root)))
        self.assertEqual((first['run'], first['ticket'], first['assignment'], first['role'], first['scope']),
                         ('run-1', 'DEM-T-001', 'counts', 'author', 'ticket'))
        host.write_text(json.dumps(dict(json.loads(host.read_bytes()), pane='w2:p3', workspace='w2')))
        self.assertEqual(self.cli('execution', 'inspect', self.dispatch), first)
        for phase, malformed in (('reserved', None), ('active', b'[]')):
            path = Path(f'{self.dispatch}.execution.{phase}.json')
            raw = path.read_bytes()
            path.write_bytes(malformed or raw + b' ')
            self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'uncertain')
            path.write_bytes(raw)
        with patch.dict(os.environ, self.actor):
            self.cli('execution', 'guard', self.dispatch)
            with patch.object(self, 'root', Path(self.dispatch).parent):
                rounds.RoundFixture.factory(self, 'execution', 'guard', self.dispatch, status=1, violation='execution_stale')
        self.assertEqual(claim.read_bytes(), original)
        Path(self.dispatch).write_text('Changed dispatch')
        self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'uncertain')

    def test_vf067(self):
        self.worker()
        _, host = bind(self.dispatch, 'w1:p1', 'count-session')
        with patch.dict(os.environ, self.actor):
            result = self.cli(*self.submit)
            self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'active')
            released = self.cli('execution', 'release', self.dispatch)
        host.unlink()
        with patch.dict(os.environ, HERDR_ENV='0'):
            accepted = self.cli('handoff', 'accept', self.round, 'counts', '1', '--writer', self.launch['name'],
                                '--digest', result['sha256'])
            self.assertEqual(accepted['outcome_sha256'], released['outcome_sha256'])
            self.assertEqual(self.cli('execution', 'inspect', self.dispatch), released)
            row, = self.cli('assignment', 'reconcile', self.round)['assignments']
            self.assertTrue(row['accepted'])
            Path(self.dispatch + '.execution.closed.json').unlink()
            self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'uncertain')

    def test_vf068(self):
        self.worker()
        self.cli(*self.submit, status=1, violation='execution_stale')
        for key, value in [('GENERATION', '2'), ('GENERATION', ''), ('ID', 'other'), ('DISPATCH', '')]:
            actor = {**self.actor, 'SOFTWARE_FACTORY_EXECUTION_' + key: value}
            with self.subTest(key=key, value=value), patch.dict(os.environ, actor):
                self.cli(*self.submit, status=1, violation='execution_stale')
        self.assertFalse(self.outcome.exists())
        self.assertFalse(Path(str(self.outcome) + '.receipt.json').exists())
        with patch.dict(os.environ, self.actor):
            self.assertEqual(self.cli(*self.submit)['sha256'], digest(self.outcome))

    @process_policy.real_processes('crash-injection')
    def test_vf070(self):
        self.worker(activate=False)
        claim = Path(self.dispatch + '.launch.json')
        self.interrupt_after_link(claim, *self.reserve)
        launch = self.cli('execution', 'inspect', self.dispatch)
        self.assertEqual(launch['state'], 'reserved')
        original = claim.read_bytes()
        self.cli(*self.reserve, status=1)
        self.assertEqual(claim.read_bytes(), original)
        with patch.dict(os.environ, authority(launch)):
            self.cli(*self.submit, status=1, violation='execution_stale')
        claim.unlink()
        self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'uncertain')
        self.cli(*self.reserve, status=1)
        self.cli(*self.submit, status=1, violation='execution_stale')
        self.assertFalse(claim.exists())
        self.assertFalse(self.outcome.exists())

    @process_policy.real_processes('crash-injection')
    def test_vf071(self):
        self.worker()
        release = ('execution', 'release', self.dispatch)
        marker = Path(self.dispatch + '.execution.released.json')
        with patch.dict(os.environ, self.actor):
            self.cli(*release, status=1, violation='execution_held')
            self.cli(*self.submit)
            self.interrupt_after_link(self.dispatch + '.execution.closed.json', *release)
            self.assertFalse(marker.exists())
            self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'uncertain')
            self.cli(*self.submit, status=1, violation='execution_stale')
            self.assertEqual(self.cli(*release)['state'], 'released')
            retained = marker.stat().st_ino, marker.read_bytes()
            self.assertEqual(self.cli(*release)['state'], 'released')
            self.assertEqual((marker.stat().st_ino, marker.read_bytes()), retained)
            self.cli('execution', 'activate', self.dispatch, status=1, violation='execution_stale')
            self.cli(*self.submit, status=1, violation='execution_stale')
            marker.unlink()
            self.cli('execution', 'guard', self.dispatch, status=1, violation='execution_stale')
            self.cli(*release)
            self.assertEqual(marker.read_bytes(), retained[1])

    @process_policy.real_processes('concurrency')
    def test_vf072(self):
        f = journal.JournalFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        from support.continuity import StructuredHerdr
        StructuredHerdr.install_snapshot(f)
        StructuredHerdr.observe(f)
        session = f.base / 'owner.jsonl'
        session.write_text(json.dumps(dict(type='session', id='owner', cwd=str(f.root))) + '\n')
        f.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_OWNER_SESSION=str(session)))
        first = f.start()
        pin = f.cli(*f.pin)
        launch = f.cli('assignment', 'reserve-ticket', f.factory, RUN, f.ticket,
                       '--attempt', '1', '--digest', first['sha256'])
        subprocess.run([cli.FACTORY.with_name('factory-run-layout'), 'pin', RUN, f.ticket,
                        f.worktree, '--factory-run', f.factory], capture_output=True, check=True, timeout=10)
        record = pin['record']
        actor = dict(authority(launch), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                     SOFTWARE_FACTORY_TICKET_ID=f.ticket, SOFTWARE_FACTORY_DELIVERY_RECORD=record,
                     SOFTWARE_FACTORY_ASSIGNMENT_ID=pin['assignment'], SOFTWARE_FACTORY_WORKER_NAME=f.orchestrator)
        with patch.object(f, 'root', f.worktree):
            with patch.dict(os.environ, authority(launch)):
                active = f.cli('execution', 'activate', launch['dispatch'])
                self.assertEqual(active['worktree'], str(f.worktree))
            block = ('assignment', 'block-ticket', record, '--attempt', '1', '--body', f.body)
            with patch.dict(os.environ, actor):
                f.cli('run', 'init', RUN, f.ticket, '--record', record, '--owner', f.orchestrator)
                f.cli('run', 'route', record, '--mode', 'light', '--predecessor', 'present',
                      '--replay-required', '--reason', 'Replay owner')
            f.cli(*block, status=1, violation='execution_stale')
            with patch.dict(os.environ, actor):
                f.cli(*block)
                f.cli('execution', 'release', launch['dispatch'])
            f.cli('run', 'route', record, '--mode', 'full', '--predecessor', 'present',
                  '--reason', 'Obsolete coordinator', status=1, violation='execution_stale')
        f.save(f.inspection, *f.inspect)
        f.cli(*f.accept)
        saved = f.root / 'reconciled.json'
        f.save(saved, *f.reconcile)
        item = dict(f.item, status='Ready', queue=None, confirmed=True, planning_verified=True)
        f.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        prepared = f.save(f.prepared, 'assignment', 'prepare-replacement', f.ticket, '--reconciliation', saved,
                          '--manifest', f.manifest, '--body', f.body)
        f.cli(*f.pin)
        transfer = ('run', 'handover', record, '--attempt', '2', '--owner', prepared['orchestrator'],
                    '--dispatch-sha256', prepared['sha256'], '--reserve')
        procs = [subprocess.Popen([cli.FACTORY, '--root', f.worktree, *transfer],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        reports = [json.loads(p.communicate(timeout=10)[0]) for p in procs]
        self.assertCountEqual([p.returncode for p in procs], [0, 1], reports)
        winner, = [r['data'] for r in reports if r['ok']]
        self.assertEqual(winner['generation'], 2)
        self.assertNotEqual(winner['execution_id'], launch['execution_id'])
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, authority(winner)):
            second = f.cli('execution', 'activate', winner['dispatch'])
            self.assertEqual(second['execution_id'], winner['execution_id'])
            f.cli('execution', 'guard', launch['dispatch'], status=1, violation='execution_stale')
        # Losing both terminal files still cannot restore superseded ownership.
        for event in ('closed', 'released'):
            Path(f"{launch['dispatch']}.execution.{event}.json").unlink()
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, actor):
            f.cli('execution', 'guard', launch['dispatch'], status=1, violation='execution_stale')

    def test_vf073(self):
        self.worker()
        retire = ('execution', 'retire', self.dispatch, '--execution-id', self.launch['execution_id'],
                  '--generation', '1', '--authorized', '--writer-inactive', '--reason', 'Verified stopped writer')
        from support.continuity import StructuredHerdr, agent
        StructuredHerdr.install_snapshot(self)
        bind(self.dispatch, 'w1:p2', 'count-session')
        StructuredHerdr.observe(self, agent('w2:p1', 'count-session', 'counter', 'working', self.root))
        self.cli(*retire, status=1, violation='execution_held')
        StructuredHerdr.observe(self)
        retired = self.cli(*retire)
        self.assertEqual(self.cli(*retire), retired)
        Path(self.dispatch + '.execution.retired.json').unlink()
        with patch.dict(os.environ, self.actor):
            self.cli('execution', 'guard', self.dispatch, status=1, violation='execution_stale')
        self.cli(*retire[:-1], 'Different decision', status=1, violation='execution_conflict')
        self.assertEqual(self.cli(*retire), retired)
        with patch.dict(os.environ, self.actor):
            self.cli(*self.submit, status=1, violation='execution_stale')
            self.cli('execution', 'release', self.dispatch, status=1, violation='execution_stale')
        self.assertFalse(self.outcome.exists())
        self.assertFalse(Path(str(self.outcome) + '.receipt.json').exists())
        self.assertEqual(self.cli('execution', 'inspect', self.dispatch), retired)
        # An unmanaged filesystem write cannot be prevented, adopted or erased.
        late = b'Late external publication after retirement\n'
        self.outcome.write_bytes(late)
        self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'uncertain')
        self.cli('dispatch', 'settle', self.dispatch, '--authorized', '--writer-inactive',
                 '--reason', 'Do not adopt late bytes', '--digest', digest(self.outcome), status=1)
        self.assertEqual(self.outcome.read_bytes(), late)

    def test_an_outcome_published_before_release_is_accepted_after_retiring_its_vanished_writer(self):
        # Recovery guide, retirement authority: `await_release` on an active execution waits for a live
        # writer; once the writer is gone only its execution is retired and the unchanged original accepted.
        from support.continuity import StructuredHerdr, agent
        self.worker()
        StructuredHerdr.install_snapshot(self)
        bind(self.dispatch, 'w1:p2', 'count-session')
        writer = agent('w1:p2', 'count-session', 'counter', 'idle', self.root)
        StructuredHerdr.observe(self, writer)
        with patch.dict(os.environ, self.actor):
            published = self.cli(*self.submit)
        original = self.outcome.read_bytes()
        worker, = self.cli('continuity', 'delivery', self.record)['workers']
        self.assertEqual((worker['action'], worker['execution_state']), ('await_release', 'active'))
        accept = ('handoff', 'accept', self.round, 'counts', '1', '--writer', self.launch['name'],
                  '--digest', published['sha256'])
        self.cli(*accept, status=1, violation='execution_held')
        retire = ('execution', 'retire', self.dispatch, '--execution-id', self.launch['execution_id'],
                  '--generation', '1', '--authorized', '--writer-inactive', '--reason', 'Writer gone after publication')
        StructuredHerdr.observe(self, dict(writer, agent_status='working'))
        self.cli(*retire, status=1, violation='execution_held')
        StructuredHerdr.observe(self)
        self.assertEqual(self.cli(*retire)['state'], 'retired')
        worker, = self.cli('continuity', 'delivery', self.record)['workers']
        self.assertEqual(worker['action'], 'validate_handoff')
        self.assertEqual(self.cli(*accept)['outcome_sha256'], published['sha256'])
        row, = self.cli('assignment', 'reconcile', self.round)['assignments']
        self.assertTrue(row['accepted'])
        self.assertIn(f"outcome_sha256: {published['sha256']}", Path(self.round).read_text())
        self.assertEqual(self.outcome.read_bytes(), original)
        self.cli('dispatch', 'settle', self.dispatch, '--authorized', '--writer-inactive', '--digest',
                 published['sha256'], '--reason', 'Valid original', status=1)

    def test_a_receipt_without_its_outcome_is_settled_by_digest_after_retiring_its_vanished_writer(self):
        # Recovery guide, retirement authority: `reconcile_publication` with publication `partial`.
        from support.continuity import StructuredHerdr, agent
        self.worker()
        StructuredHerdr.install_snapshot(self)
        bind(self.dispatch, 'w1:p2', 'count-session')
        writer = agent('w1:p2', 'count-session', 'counter', 'idle', self.root)
        StructuredHerdr.observe(self, writer)
        with patch.dict(os.environ, self.actor):
            self.cli(*self.submit)
        receipt = Path(str(self.outcome) + '.receipt.json')
        self.outcome.unlink()  # The writer died between its receipt and its outcome.
        worker, = self.cli('continuity', 'delivery', self.record)['workers']
        self.assertEqual((worker['action'], worker['publication']), ('reconcile_publication', 'partial'))
        settle = ('dispatch', 'settle', self.dispatch, '--authorized', '--writer-inactive', '--reason', 'Writer gone')
        self.cli(*settle, '--digest', digest(receipt), status=1, violation='execution_held')
        retire = ('execution', 'retire', self.dispatch, '--execution-id', self.launch['execution_id'],
                  '--generation', '1', '--authorized', '--writer-inactive', '--reason', 'Writer gone before its outcome')
        StructuredHerdr.observe(self, dict(writer, agent_status='working'))
        self.cli(*retire, status=1, violation='execution_held')
        StructuredHerdr.observe(self)
        self.cli(*retire)
        # A coordinator that stops here and starts again finds the retired, unsettled claim.
        worker, = self.cli('continuity', 'delivery', self.record)['workers']
        self.assertEqual((worker['action'], worker['publication'], worker['execution_state']),
                         ('reconcile_publication', 'partial', 'retired'))
        self.cli(*settle, '--digest', '0' * 64, status=1)
        settled = self.cli(*settle, '--digest', digest(receipt))
        self.assertTrue(Path(settled['settlement']).exists())
        self.assertTrue(receipt.exists())

    def test_a_reservation_that_never_activated_is_retired_before_its_claim_is_settled(self):
        # Recovery guide, retirement authority: a `reserved` execution without a launch host.
        from support.continuity import StructuredHerdr
        self.worker(activate=False)
        launch = self.cli(*self.reserve)
        StructuredHerdr.install_snapshot(self)
        StructuredHerdr.observe(self)
        self.assertEqual(self.cli('execution', 'inspect', self.dispatch)['state'], 'reserved')
        settle = ('dispatch', 'settle', self.dispatch, '--authorized', '--writer-inactive', '--reason', 'Never activated')
        self.cli(*settle, status=1, violation='execution_held')
        self.cli('execution', 'retire', self.dispatch, '--execution-id', launch['execution_id'], '--generation', '1',
                 '--authorized', '--writer-inactive', '--reason', 'Stopped before startup')
        # A coordinator that stops here and starts again finds the retired, unsettled claim with no host.
        worker, = self.cli('continuity', 'delivery', self.record)['workers']
        self.assertEqual((worker['action'], worker['publication'], worker['execution_state']), (None, 'missing', 'retired'))
        self.cli('dispatch', 'settle', self.dispatch, '--authorized', '--never-launched', '--reason', 'Claimed', status=1)
        self.assertTrue(Path(self.cli(*settle)['settlement']).exists())
