"""Exercise the installed CLI against structured runtime observations, not a terminal."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support.continuity import StructuredHerdr, agent, bind
from support.handoff import HandoffFixture, digest


class RuntimeTest(StructuredHerdr, HandoffFixture):
    initial_gate = 'final'

    def setUp(self):
        super().setUp()
        self.install_snapshot()
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), HERDR_PANE_ID='w1:p1'))
        body = self.root / 'work.md'
        body.write_text('Count records')
        work = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'count', '--attempt', '1',
                            '--body', body)
        self.dispatch = work['dispatch']
        self.reserve = ('dispatch', 'reserve', self.dispatch, '--digest', work['sha256'])
        self.factory(*self.reserve)
        self.claim, self.host = bind(self.dispatch, 'w1:p2', 'worker-session')
        self.original = (digest(self.claim), digest(self.host))
        self.coordinator = agent('w1:p1', 'owner-session', 'owner', 'idle', self.root)
        self.worker = agent('w1:p2', 'worker-session', 'counter', 'done', self.root)
        self.moved = dict(self.worker, pane_id='w2:p3', workspace_id='w2', name=None)

    def inspect(self, *workers):
        self.observe(self.coordinator, *workers)
        data = self.factory('continuity', 'delivery', self.record)
        self.assertEqual(self.original, (digest(self.claim), digest(self.host)))
        row, = data['workers']
        return row

    def test_vf061(self):
        moved = self.inspect(self.moved)
        self.assertEqual((moved['state'], moved['pane']), ('interrupted', 'w2:p3'))
        self.assertEqual(moved['session'], {'id': 'worker-session'})
        self.factory(*self.reserve, status=1)

    def test_pending_transcript_needs_matching_foreground_launch(self):
        path = self.root / 'pending_worker-session.jsonl'
        worker = dict(self.moved, agent_session=dict(self.moved['agent_session'], kind='path', value=str(path)))
        self.assertEqual(self.inspect(worker)['state'], 'unknown')
        proc = dict(name='omp', cwd=str(self.root), argv=['omp', '--session-id=other'])
        worker['process_info'] = dict(pane_id=worker['pane_id'], foreground_processes=[proc])
        self.assertEqual(self.inspect(worker)['state'], 'unknown')
        proc['argv'][1] = '--session-id=worker-session'
        self.assertEqual(self.inspect(worker)['pane'], worker['pane_id'])
        self.assertEqual(self.inspect(worker, self.worker)['state'], 'unknown')
        path.write_text('{"type":"session","id":"other"}\n')
        self.assertEqual(self.inspect(worker)['state'], 'unknown')

    def test_dual_reference_rejects_conflicting_header_and_duplicate_session(self):
        path = self.root / 'session.jsonl'
        other = self.root / 'other.jsonl'
        args = ('runtime', 'locate', 'w1:p2', '--id', 'worker-session', '--path', path)
        def at(row, file):
            return dict(row, agent_session=dict(row['agent_session'], kind='path', value=str(file)))
        self.observe(at(self.worker, path))
        path.write_text('{"type":"session","id":"different"}\n')
        self.factory(*args[:-1], path.name, status=1, violation='runtime_identity')
        binding = json.loads(self.host.read_bytes())
        for change in (dict(path=str(path)), dict(workspace='w2'), dict(dispatch_sha256='0' * 64),
                       dict(claim_sha256='0' * 64), dict(path='relative'), dict(id=''), dict(harness='unknown')):
            with self.subTest(change=change):
                self.host.write_text(json.dumps({**binding, **change}))
                row, = self.factory('continuity', 'delivery', self.record)['workers']
                self.assertEqual((row['state'], row['publication']), ('unknown', 'invalid'))
                self.assertNotIn('wake', row)
        self.host.write_text(json.dumps(binding))
        os.link(self.host, self.root / 'second-host')
        row, = self.factory('continuity', 'delivery', self.record)['workers']
        self.assertEqual(row['publication'], 'invalid')
        self.assertEqual(self.factory(*args)['status'], 'unknown')
        path.write_text('{"type":"session","id":"worker-session"}\n')
        self.assertEqual(self.factory(*args)['status'], 'done')
        other.write_bytes(path.read_bytes())
        self.observe(at(self.moved, other))
        self.assertEqual(self.factory(*args)['status'], 'unknown')
        self.observe(at(self.worker, path), at(self.moved, other))
        self.assertEqual(self.factory(*args)['status'], 'unknown')

    def test_vf062(self):
        other = agent('w1:p2', 'other-session', 'counter', 'done', self.root)
        self.assertEqual(self.inspect(other)['state'], 'unknown')
        self.assertEqual(self.inspect(other, self.moved)['pane'], 'w2:p3')
        self.assertEqual(self.inspect(dict(self.moved, cwd=str(self.root.parent)))['state'], 'unknown')

    def test_vf063(self):
        row = self.inspect(self.worker, self.moved)
        self.assertEqual(row['state'], 'unknown')
        self.assertNotIn('wake', row)
        self.factory(*self.reserve, status=1)

    def test_vf064(self):
        row = self.inspect()
        self.assertEqual((row['state'], row['publication']), ('missing', 'missing'))
        info = dict(pane_id='w1:p2', shell_pid=1, foreground_process_group_id=1, foreground_processes=[dict(pid=1)])
        pane = dict(pane_id='w1:p2', workspace_id='w1', process_info=info)
        self.observe(self.coordinator, extra_panes=[pane])
        self.assertEqual(self.factory('runtime', 'locate', 'w1:p2', '--id', 'worker-session')['status'], 'missing')
        for extra in (dict(agent='omp'), dict(agent_session=self.worker['agent_session'])):
            self.observe(self.coordinator, extra_panes=[dict(pane, **extra)])
            self.assertEqual(self.factory('runtime', 'locate', 'w1:p2', '--id', 'worker-session')['status'], 'unknown')
        info['foreground_processes'].append(dict(pid=23))
        self.observe(self.coordinator, extra_panes=[pane])
        self.assertEqual(self.factory('runtime', 'locate', 'w1:p2', '--id', 'worker-session')['status'], 'unknown')
        self.assertNotIn('wake', row)
        self.factory(*self.reserve, status=1)

    def test_vf065(self):
        with patch.dict(os.environ, HERDR_ENV='0'):
            self.assertEqual(self.inspect(self.worker)['state'], 'unknown')
        self.assertEqual(self.inspect(dict(self.worker, agent_status='indeterminate'))['state'], 'unknown')
        for panes in ({}, [self.worker, self.worker], [dict(self.worker, workspace_id='w2')]):
            self.snapshot.write_text(json.dumps(dict(panes=panes, agents=[self.worker])))
            data = self.factory('runtime', 'locate', 'w1:p2', '--id', 'worker-session')
            self.assertEqual(data['status'], 'unknown')
            self.assertIsNone(data['agent'])

    def test_vf066(self):
        active = self.inspect(dict(self.moved, agent_status='working'))
        self.assertEqual(active['state'], 'working')
        self.assertNotIn('wake', active)
        self.factory('continuity', 'worker', self.dispatch, status=1)
        self.factory(*self.reserve, status=1)

    def test_vf069(self):
        self.inspect(self.worker)
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                        SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_RUN_ID='runtime-owner',
                        SOFTWARE_FACTORY_OWNER_SESSION_ID='owner-session', HERDR_WORKSPACE_ID='w1'):
            original = self.factory('schedule', 'acquire')
            shifted = dict(self.coordinator, workspace_id='w3', pane_id='w3:p4', name=None)
            with patch.dict(os.environ, HERDR_PANE_ID='w3:p4', HERDR_WORKSPACE_ID='w3'):
                self.observe(shifted, self.coordinator)
                self.factory('schedule', 'release', status=1, violation='schedule_owner')
                self.observe(shifted)
                self.assertEqual(self.factory('schedule', 'release'), dict(original, pane='w3:p4'))
        self.coordinator = agent('w1:p1', 'fresh-session', 'owner', 'idle', self.root)
        self.assertEqual(self.inspect(self.moved)['session'], {'id': 'worker-session'})
        self.factory(*self.reserve, status=1)
        self.assertFalse(Path(self.dispatch + '.settled.md').exists())

    def test_vf080(self):
        for command in ('seat', 'lane'):
            self.factory('runtime', command, 'not-a-component', status=1, violation='runtime_identity')
        seat = self.factory('runtime', 'seat', 'worker', '--gate', 'architecture', '--review-mode', 'fresh')
        self.assertEqual(seat['seat'], 'architectureReviewerB')
        lane = self.factory('runtime', 'lane', 'worker', '--gate', 'architecture', '--review-mode', 'fresh')
        self.assertIn(lane['model'], self.factory('runtime', 'models')[lane['harness']])
        row = self.inspect(self.worker)
        moved = self.inspect(self.moved)
        native = self.factory('runtime', 'locate', 'w1:p2', '--id', 'worker-session')
        self.assertEqual((native['status'], native['pane'], native['agent']), (moved['runtime'], moved['pane'], self.moved))
        for key in ('state', 'runtime', 'publication', 'execution_state', 'action', 'dispatch', 'session'):
            self.assertEqual(row[key], moved[key])
