"""VF-105: exercise the selected installation on an unfinished managed delivery."""

import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

from guards.rules.tests import process_policy
from support import cli
from support import journal
from support.continuity import StructuredHerdr, agent, bind
from support.execution import authority
from support.handoff import digest
from support.run_layout import RUN
from support.ticket import refuses

from factorylib.cli import _runtime


class UnfinishedTest(StructuredHerdr, unittest.TestCase):
    def setUp(self):
        f = self.f = journal.JournalFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.install_snapshot()
        self.owner = agent('w1:p1', 'owner', 'factory', 'working', f.root)
        self.observe(self.owner)
        owner = f.base / 'owner.jsonl'
        owner.write_text(json.dumps(dict(type='session', id='owner', cwd=str(f.root))) + '\n')
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1',
                                     SOFTWARE_FACTORY_OWNER_SESSION_ID='owner', SOFTWARE_FACTORY_OWNER_SESSION=str(owner),
                                     SOFTWARE_FACTORY_BUILD='sha256:' + 'a' * 64))
        prepared = f.start()
        self.unpinned = f.factory.read_bytes()
        pin = f.cli(*f.pin)
        self.record = pin['record']
        self.reserve = ('assignment', 'reserve-ticket', f.factory, RUN, f.ticket,
                        '--attempt', '1', '--digest', prepared['sha256'])
        self.launch = f.cli(*self.reserve)
        self.dispatch = self.launch['dispatch']
        subprocess.run([cli.FACTORY.with_name('factory-run-layout'), 'pin', RUN, f.ticket,
                        f.worktree, '--factory-run', f.factory], check=True, capture_output=True, timeout=10)
        self.actor = dict(authority(self.launch), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                          SOFTWARE_FACTORY_TICKET_ID=f.ticket, SOFTWARE_FACTORY_DELIVERY_RECORD=self.record,
                          SOFTWARE_FACTORY_ASSIGNMENT_ID=pin['assignment'], SOFTWARE_FACTORY_WORKER_NAME=f.orchestrator,
                          HERDR_PANE_ID='w2:p1', HERDR_WORKSPACE_ID='w2')
        self.session = str(uuid4())
        self.transcript = f.base / f'{self.session}.jsonl'
        self.transcript.write_text(json.dumps(dict(type='session', id=self.session, cwd=str(f.worktree))) + '\n')
        claim, host = bind(self.dispatch, 'w2:p1', self.session)
        host.write_text(json.dumps(dict(json.loads(host.read_bytes()), path=str(self.transcript))))
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, self.actor):
            f.cli('execution', 'activate', self.dispatch)
            f.cli('run', 'init', RUN, f.ticket, '--record', self.record, '--owner', f.orchestrator)
            self.before = f.cli('run', 'resume-check', self.record)
        originals = [Path(self.record), Path(self.dispatch), claim, host, f.factory,
                     *Path(self.dispatch).parent.glob('*.execution.*.json')]
        self.originals = {p: (p.stat().st_ino, digest(p)) for p in originals}
        os.environ['SOFTWARE_FACTORY_BUILD'] = 'sha256:' + 'b' * 64
        self.inspect = ('upgrade', 'inspect', self.dispatch)
        self.resume = ('upgrade', 'resume', self.dispatch, '--pane', 'w3:p1')
        self.prompt = ('upgrade', 'prompt', self.dispatch)
        self.guard = ('execution', 'guard', self.dispatch)
        self.shell = dict(pane_id='w3:p1', workspace_id='w3', process_info=dict(
            pane_id='w3:p1', shell_pid=44, foreground_process_group_id=44, foreground_processes=[dict(pid=44)]))

    @process_policy.real_processes('concurrency')
    def test_vf105(self):
        f = self.f
        original = agent('w2:p1', self.session, f.orchestrator, 'idle', f.worktree)
        moved = agent('w2:p5', self.session, f.orchestrator, 'idle', f.worktree)
        for hosts, action in [([original], 'stop_required'), ([moved], 'stop_required'),
                              ([dict(original, agent_status='working')], 'wait'), ([original, moved], 'hold'),
                              ([agent('w2:p1', 'different', 'unrelated', 'idle', f.worktree)], 'hold')]:
            self.observe(self.owner, *hosts, extra_panes=[self.shell])
            self.assertEqual(f.cli(*self.inspect)['action'], action)
            f.cli(*self.resume, status=1)
        self.observe(self.owner, extra_panes=[self.shell])
        original_header = self.transcript.read_bytes()
        self.transcript.write_text(json.dumps(dict(type='session', id=self.session, cwd=str(f.root))) + '\n')
        f.cli(*self.resume, status=1)
        self.transcript.write_bytes(original_header)
        self.assertEqual(f.cli(*self.inspect)['action'], 'resume')
        with patch.dict(os.environ, SOFTWARE_FACTORY_OWNER_SESSION_ID='different'):
            f.cli(*self.resume, status=1)
        procs = [subprocess.Popen([cli.FACTORY, '--root', f.root, *self.resume],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        reports = [json.loads(proc.communicate(timeout=10)[0]) for proc in procs]
        self.assertCountEqual([p.returncode for p in procs], [0, 1], reports)
        launch, = [r['data'] for r in reports if r['ok']]
        self.assertEqual((launch['dispatch'], launch['attempt'], launch['worktree']), (self.dispatch, 1, str(f.worktree)))
        self.assertEqual(launch['session'], dict(id=self.session, path=str(self.transcript)))
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, self.actor):
            f.cli(*self.guard, status=1, violation='execution_stale')
        resumed = dict(self.actor, HERDR_PANE_ID=launch['pane'], HERDR_WORKSPACE_ID='w3',
                       SOFTWARE_FACTORY_UPGRADE=launch['upgrade_sha256'], SOFTWARE_FACTORY_UPGRADE_INSTANCE=str(uuid4()))
        host = agent(launch['pane'], self.session, f.orchestrator, 'idle', f.worktree)
        self.observe(self.owner, host)
        f.cli(*self.prompt, status=1)
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, resumed):
            attach = ('upgrade', 'attach', self.dispatch, '--path', self.transcript, '--id')
            f.cli(*attach, 'wrong', status=1)
            f.cli(*attach, self.session, '--harness', 'claude', status=1, violation='upgrade_held')
            f.cli(*attach, self.session)
            f.cli(*attach, self.session, status=1)
            f.cli(*self.guard, status=1, violation='execution_stale')
        self.assertEqual(f.cli(*self.inspect)['action'], 'prompt')
        self.assertEqual(f.cli(*self.prompt)['session'], launch['session'])
        self.assertEqual(f.cli(*self.inspect)['action'], 'reconcile_prompt')
        f.cli(*self.prompt, status=1)
        f.cli(*self.resume, status=1)
        f.cli(*self.reserve, status=1)
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, resumed):
            self.observe(self.owner, host, moved)
            f.cli(*self.guard, status=1, violation='execution_stale')
            self.observe(self.owner, dict(host, agent_status='working'))
            with patch.dict(os.environ, SOFTWARE_FACTORY_UPGRADE_INSTANCE='duplicate'):
                f.cli(*self.guard, status=1, violation='execution_stale')
            with patch.dict(os.environ, SOFTWARE_FACTORY_BUILD='sha256:' + 'c' * 64):
                f.cli(*self.guard, status=1, violation='upgrade_held')
            self.assertEqual(f.cli(*self.guard)['execution_id'], self.launch['execution_id'])
            self.assertEqual(f.cli('run', 'resume-check', self.record), self.before)
            self.assertEqual({p: (p.stat().st_ino, digest(p)) for p in self.originals}, self.originals)
            f.cli('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present',
                  '--replay-required', '--reason', 'Resume the original delivery')
            f.cli('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', f.body)
            f.cli('execution', 'release', self.dispatch)
        self.assertEqual(f.cli(*self.inspect)['action'], 'hold')
        f.save(f.inspection, *f.inspect)
        f.cli(*f.accept)

    def upgraded(self, build, pane, prompt=True):
        """The ticket session restarted on this build in this pane and prompted: (its launch, its environment)."""
        f, workspace = self.f, pane.split(':')[0]
        os.environ['SOFTWARE_FACTORY_BUILD'] = build
        shell = dict(self.shell, pane_id=pane, workspace_id=workspace, process_info=dict(self.shell['process_info'], pane_id=pane))
        self.observe(self.owner, extra_panes=[shell])
        launch = f.cli(*self.resume[:-1], pane)
        actor = dict(self.actor, HERDR_PANE_ID=pane, HERDR_WORKSPACE_ID=workspace,
                     SOFTWARE_FACTORY_UPGRADE=launch['upgrade_sha256'], SOFTWARE_FACTORY_UPGRADE_INSTANCE=str(uuid4()),
                     SOFTWARE_FACTORY_BUILD=build)  # A host keeps the build it started with.
        self.observe(self.owner, agent(pane, self.session, f.orchestrator, 'idle', f.worktree))
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, actor):
            f.cli('upgrade', 'attach', self.dispatch, '--id', self.session, '--path', self.transcript)
        if prompt:
            f.cli(*self.prompt)
        return launch, actor

    def test_a_session_an_earlier_upgrade_restarted_is_restarted_by_the_next(self):
        """Its prompt counted as uncertain for good, so no command could restart it: the ticket was stranded."""
        f, builds = self.f, ['sha256:' + letter * 64 for letter in 'bcd']
        first, before = self.upgraded(builds[0], 'w3:p1')
        host = agent('w3:p1', self.session, f.orchestrator, 'idle', f.worktree)
        self.observe(self.owner, host)
        self.assertEqual(f.cli(*self.inspect)['action'], 'reconcile_prompt')
        os.environ['SOFTWARE_FACTORY_BUILD'] = builds[1]
        for status, action in (('working', 'wait'), ('idle', 'stop_required')):
            self.observe(self.owner, dict(host, agent_status=status), extra_panes=[dict(self.shell, pane_id='w3:p2')])
            self.assertEqual(f.cli(*self.inspect)['action'], action)
            f.cli(*self.resume[:-1], 'w3:p2', status=1, violation='upgrade_held')
            f.cli(*self.prompt, status=1, violation='upgrade_held')
        # Until its session is stopped it is the only host, as the original was. Its pane must be gone before the next one.
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, before):
            f.cli(*self.guard)
        self.observe(self.owner, extra_panes=[self.shell, dict(self.shell, pane_id='w3:p2')])
        f.cli(*self.resume[:-1], 'w3:p2', status=1, violation='upgrade_held')
        second, after = self.upgraded(builds[1], 'w3:p2')
        self.assertNotEqual(first['upgrade_sha256'], second['upgrade_sha256'])
        self.assertEqual((second['session'], second['attempt']), (first['session'], 1))
        self.assertEqual(f.cli(*self.inspect)['action'], 'reconcile_prompt')
        f.cli(*self.prompt, status=1, violation='upgrade_held')
        self.observe(self.owner, agent('w3:p2', self.session, f.orchestrator, 'working', f.worktree))
        with patch.object(f, 'root', f.worktree):
            with patch.dict(os.environ, before):
                f.cli(*self.guard, status=1, violation='execution_stale')
                f.cli('execution', 'release', self.dispatch, status=1, violation='execution_stale')
            with patch.dict(os.environ, after):
                self.assertEqual(f.cli(*self.guard)['execution_id'], self.launch['execution_id'])
                self.assertEqual(f.cli('run', 'resume-check', self.record), self.before)
        # An update that comes before the prompt stops the acknowledged session too, and every earlier original stays as it was.
        self.assertEqual(self.upgraded(builds[2], 'w3:p3', prompt=False)[0]['session'], first['session'])
        self.assertEqual(f.cli(*self.inspect)['action'], 'prompt')
        os.environ['SOFTWARE_FACTORY_BUILD'] = builds[0]
        self.assertEqual(f.cli(*self.inspect)['action'], 'stop_required')
        f.cli(*self.prompt, status=1, violation='upgrade_held')
        self.assertEqual(self.upgraded(builds[0], 'w3:p4')[0]['session'], first['session'])
        self.assertEqual(digest(Path(self.dispatch + '.upgrade.json')), first['upgrade_sha256'])
        self.assertEqual(digest(Path(self.dispatch + '.upgrade.2.json')), second['upgrade_sha256'])
        self.assertEqual({p: (p.stat().st_ino, digest(p)) for p in self.originals}, self.originals)

    def test_missing_brief_never_recommends_stopping_the_only_host(self):
        f = self.f
        self.observe(self.owner, extra_panes=[self.shell])
        active = Path(self.dispatch + '.execution.active.json')
        saved = active.rename(f.base / 'saved-active.json')
        f.cli(*self.resume, status=1, violation='upgrade_held')
        saved.rename(active)
        pinned = f.factory.read_bytes()
        f.factory.write_bytes(self.unpinned)
        f.cli(*self.resume, status=1, violation='upgrade_held')
        f.factory.write_bytes(pinned)
        brief = Path(json.loads(Path(self.record).read_bytes())['delivery_root']) / 'ticket-run.md'
        brief.rename(f.base / 'saved-brief.md')
        idle = agent('w2:p1', self.session, f.orchestrator, 'idle', f.worktree)
        for hosts in ([idle], []):
            self.observe(self.owner, *hosts, extra_panes=[self.shell])
            self.assertEqual(f.cli(*self.inspect)['action'], 'hold')
            f.cli(*self.resume, status=1, violation='upgrade_held')
        self.assertFalse(Path(self.dispatch + '.upgrade.json').exists())

    def test_lost_startup_requires_missing_pane_and_keeps_reservation(self):
        f = self.f
        # Only the active controller's own workspace writer is exempt from the inactivity fence.
        controller = agent('w2:p1', self.session, f.orchestrator, 'working', f.worktree)
        agents = {'w2:p1': controller}
        _runtime.require_inactive((agents, agents), f.worktree, controller=self.dispatch)
        agents['w2:p2'] = agent('w2:p2', 'other', 'worker', 'working', f.worktree)
        refuses(self, 'execution_held', _runtime.require_inactive, (agents, agents), f.worktree, controller=self.dispatch)
        self.observe(self.owner, extra_panes=[self.shell])
        first = f.cli(*self.resume)
        host = agent(first['pane'], self.session, f.orchestrator, 'idle', f.worktree)
        self.observe(self.owner, host)
        actor = dict(self.actor, HERDR_PANE_ID=first['pane'], HERDR_WORKSPACE_ID='w3',
                     SOFTWARE_FACTORY_UPGRADE=first['upgrade_sha256'], SOFTWARE_FACTORY_UPGRADE_INSTANCE=str(uuid4()))
        attach = ('upgrade', 'attach', self.dispatch, '--id', self.session, '--path', self.transcript)
        updated = 'sha256:' + 'c' * 64
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, actor):
            with patch.dict(os.environ, SOFTWARE_FACTORY_BUILD=updated):
                f.cli(*attach, status=1, violation='upgrade_held')
            f.cli(*attach)
        os.environ['SOFTWARE_FACTORY_BUILD'] = updated
        f.cli(*self.prompt, status=1, violation='upgrade_held')
        self.observe(self.owner, extra_panes=[self.shell])
        f.cli(*self.resume, status=1)
        shell = dict(self.shell, pane_id='w3:p2', process_info=dict(self.shell['process_info'], pane_id='w3:p2'))
        self.observe(self.owner, extra_panes=[shell])
        second = f.cli(*self.resume[:-1], 'w3:p2')
        self.assertNotEqual(first['upgrade_sha256'], second['upgrade_sha256'])
        self.assertEqual(digest(Path(self.dispatch + '.upgrade.json')), first['upgrade_sha256'])
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, actor):
            f.cli(*attach, status=1)
            with patch.dict(os.environ, HERDR_PANE_ID=second['pane'], SOFTWARE_FACTORY_UPGRADE=second['upgrade_sha256'],
                            SOFTWARE_FACTORY_UPGRADE_INSTANCE=str(uuid4())):
                self.assertEqual(f.cli(*attach)['build'], updated)
        self.observe(self.owner, agent(second['pane'], self.session, f.orchestrator, 'idle', f.worktree))
        self.assertEqual(f.cli(*self.prompt)['pane'], second['pane'])
