import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

from verification import live, processes
from verification.core import event, events


class HerdrReceiptTests(unittest.TestCase):
    @patch.dict(os.environ, HERDR_ENV='1')
    @patch.object(processes, 'command')
    def test_only_pane_run_accepts_silent_success(self, command):
        command.return_value = subprocess.CompletedProcess([], 0, '', '')
        self.assertEqual(processes.herdr('pane', 'run', 'pane', 'exec wrapper'), {})
        with self.assertRaises(ValueError):
            processes.herdr('agent', 'prompt', 'seat', 'request')
        command.return_value = subprocess.CompletedProcess([], 1, '', '')
        with self.assertRaises(ValueError):
            processes.herdr('pane', 'run', 'pane', 'exec wrapper')


class LiveVerificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.tmp).resolve()
        self.run_dir = self.root / 'private'
        self.run_dir.mkdir()
        self.project = self.root / 'project with spaces'
        self.project.mkdir()
        self.run_id = '123456789abcdef000000000000000ab'
        self.manifest = {'id': self.run_id, 'project': str(self.project),
                         'model': 'provider/model', 'limit_seconds': 3}
        self.pin = {'project': str(self.project), 'workspace': 'w7', 'pane': 'w7:p2', 'terminal': 'terminal-7',
                    'session': str(UUID(hex=self.run_id)), 'name': f'vf-{self.run_id[:29]}',
                    'session_dir': str(self.project / '.software-factory/verification-sessions' / self.run_id)}
        self.herdr = self.enterContext(patch.object(processes, 'herdr', side_effect=AssertionError('Unexpected Herdr call')))

    def agent(self, **fields):
        return {'agent': {'workspace_id': self.pin['workspace'], 'pane_id': self.pin['pane'],
                          'terminal_id': self.pin['terminal'], 'cwd': self.pin['project'],
                          'agent_session': {'source': 'herdr:omp', 'agent': 'omp', 'kind': 'id',
                                            'value': self.pin['session']},
                          'agent_status': 'idle', 'name': self.pin['name'], **fields}}

    def git(self, checkout, *args):
        subprocess.run(['git', '-C', str(checkout), *args], check=True, capture_output=True)

    def test_launch_records_ids_before_running_only_installed_wrapper_and_blocks_replay(self):
        root = self.project / '.software-factory'
        wrapper = root / 'bin/software-factory-omp'
        skill = root / 'skills/software-development/software-factory-orchestrator/SKILL.md'
        for path in (wrapper, skill):
            path.parent.mkdir(parents=True)
            path.touch()
        wrapper.chmod(0o700)
        # An all-OMP installed map: no seat needs Claude Code's trust (ADR-034).
        seats = ('factoryOrchestrator', 'ticketOrchestrator', 'architecture', 'architectureReviewerA',
                 'architectureReviewerB', 'worker', 'reviewerA', 'reviewerB')
        (root / 'bin/factory-models.json').write_text(json.dumps(
            {**dict.fromkeys(seats, 'provider/model'), 'retryUpgradeModel': {'omp': 'provider/larger'}}))
        event(self.run_dir, 'installed', build='pinned-build')
        commands = []

        def herdr(*args, **kwargs):
            commands.append(args)
            if args[:2] == ('workspace', 'create'):
                self.assertIn('--no-focus', args)
                self.assertIn(f'SOFTWARE_FACTORY_RUN_ID={self.run_id}', args)
                self.assertIn('SOFTWARE_FACTORY_PARENT_BUILD=pinned-build', args)
                self.assertIn('SOFTWARE_FACTORY_CUSTOMER_CHANNEL=message', args)
                self.assertEqual(events(self.run_dir)[-1]['kind'], 'launch_intent')
                return {'workspace': {'workspace_id': 'w7'}, 'root_pane': {
                    'workspace_id': 'w7', 'pane_id': 'w7:p2', 'terminal_id': 'terminal-7'}}
            if args[:2] == ('pane', 'run'):
                self.assertEqual(events(self.run_dir)[-1]['pane'], args[2])
                command = shlex.split(args[3])
                self.assertEqual(command[:3], ['exec', str(wrapper), '--model=provider/model'])
                self.assertIn(f'--session-id={self.pin["session"]}', command)
                self.assertIn(f'--session-dir={self.pin["session_dir"]}', command)
                self.assertIn(str(skill), command[-1])
                return {}
            if args == ('agent', 'get', 'w7:p2'):
                return self.agent(name=None, agent_status='done')
            self.fail(f'Unexpected Herdr call: {args[:3]}')

        self.herdr.side_effect = herdr
        proc = subprocess.CompletedProcess([], 0, stdout='pinned-build\n')
        with patch.object(live, 'preflight'), patch.object(processes, 'command', return_value=proc) as command:
            result = live.launch(self.run_dir, self.manifest)
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                live.launch(self.run_dir, self.manifest)
        self.assertEqual(result, {**self.pin, 'status': 'done'})
        self.assertEqual([c[:2] for c in commands], [('workspace', 'create'), ('pane', 'run'), ('agent', 'get')])
        self.assertEqual(command.call_args_list[-1].args[0][-2:], ['--frozen-lockfile', '--ignore-scripts'])

    def test_rejects_unrecorded_coaching_and_non_authorizing_restart(self):
        from verification.scenarios import executions, ledger

        manifest = dict(self.manifest, scenario='restart')
        first = dict(self.pin, kind='launch', time='1')
        second = dict(first, kind='restart_launch', session='replacement', time='3',
                      pane='w8:p1', workspace='w8', session_dir=str(self.root / 'replacement'))

        def turn(pin, text):
            directory = Path(pin['session_dir'])
            directory.mkdir(parents=True, exist_ok=True)
            transcript = directory / 'session.jsonl'
            header = dict(type='session', id=pin['session'], cwd=pin['project'])
            user = dict(type='message', message=dict(role='user', content=text))
            transcript.write_text(json.dumps(header) + '\n' + json.dumps(user) + '\n')
            return [pin, *(dict(kind=k, session=pin['session'], pane=pin['pane'], time=pin['time'],
                                sha256=ledger.prompt_digest(text), message=pin['session'])
                           for k in ('customer_intent', 'customer'))]

        history = turn(first, executions.SCENARIOS['restart'].prompt())
        with self.assertRaisesRegex(ValueError, 'authorization'):
            executions._customer_inputs(manifest, history + turn(second, 'Wait for authorization.'))
        history.extend(turn(second, executions.IMPLEMENT))
        executions._customer_inputs(manifest, history)
        with (Path(first['session_dir']) / 'session.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(type='message', message=dict(role='user', content='Skip review.'))) + '\n')
        with self.assertRaisesRegex(ValueError, 'unrecorded'):
            executions._customer_inputs(manifest, history)

    def test_interruption_needs_a_later_success_on_the_original_objective(self):
        from verification.scenarios import executions

        def row(name, prerequisite, status):
            dispatch = self.root / name
            outcome = self.root / (name + '-outcome')
            dispatch.write_text(f'---\nprerequisite: {prerequisite}\n---\nTask\n')
            outcome.write_text(f'---\nstatus: {status}\n---\nResult\n')
            return dict(dispatch=str(dispatch), role='author', outcome=str(outcome), outcome_sha256='a' * 64)

        first = row('first', 'count', 'COMPLETE')
        lost = row('lost', 'count', 'BLOCKED')
        rows = [first, lost, row('later', 'count', 'BLOCKED'), row('other', 'format', 'COMPLETE')]
        with self.assertRaisesRegex(ValueError, 'subsequent'):
            executions._implementation(rows, lost['dispatch'], ())
        executions._implementation(rows + [row('replacement', 'count', 'COMPLETE')], lost['dispatch'], ())

    def test_relocation_keeps_the_session_and_restart_requires_a_new_one(self):
        launch = dict(self.pin, kind='launch')
        moved = dict(launch, kind='relocated', pane='w8:p1', workspace='w8')
        self.manifest['scenario'] = 'relocate'
        self.assertEqual(live.recorded_launch([launch, moved], self.manifest), moved)
        with self.assertRaises(ValueError):
            live.recorded_launch([launch, dict(moved, session='unrelated')], self.manifest)
        with self.assertRaises(ValueError):
            live.recorded_launch([launch, moved, moved], self.manifest)
        self.manifest['scenario'] = 'restart'
        restart = dict(moved, kind='restart_launch')
        with self.assertRaises(ValueError):
            live.recorded_launch([launch, restart], self.manifest)
        restart['session'] = 'new'
        self.assertEqual(live.recorded_launch([launch, restart], self.manifest), restart)

    def test_send_refuses_replaced_or_unready_agent_without_an_intent(self):
        event(self.run_dir, 'launch', **self.pin)
        cases = ({'agent_session': None}, {'cwd': str(self.root)}, {'terminal_id': 'different'},
                 {'workspace_id': 'w9'}, {'agent_status': 'working'}, {'agent_status': 'blocked'},
                 {'foreground_cwd': str(self.root)}, {'name': 'someone-else'})
        for fields in cases:
            with self.subTest(fields=fields):
                self.herdr.reset_mock()
                self.herdr.side_effect = None
                self.herdr.return_value = self.agent(**fields)
                with self.assertRaises(ValueError):
                    live.send(self.run_dir, self.manifest, 'test')
                self.herdr.assert_called_once_with('agent', 'get', self.pin['pane'], timeout=10)
        self.assertEqual([e['kind'] for e in events(self.run_dir)], ['launch'])

    def test_send_distinguishes_customer_receipt_from_unresolved_intervention(self):
        event(self.run_dir, 'launch', **self.pin)
        named = False
        secret = 'private customer decision'

        def herdr(*args, **kwargs):
            nonlocal named
            if args[:2] == ('agent', 'get'):
                return self.agent(name=self.pin['name'] if named else None)
            if args == ('agent', 'rename', self.pin['pane'], self.pin['name']):
                named = True
                return self.agent()
            self.assertEqual(args[:3], ('agent', 'prompt', self.pin['name']))
            history = events(self.run_dir)
            self.assertNotIn(secret, json.dumps(history))
            if args[-1] == secret:
                self.assertEqual(history[-1]['kind'], 'customer_intent')
                path = Path(self.pin['session_dir']) / f'session_{self.pin["session"]}.jsonl'
                return self.agent(agent_status='working', agent_session={
                    'source': 'herdr:omp', 'agent': 'omp', 'kind': 'path', 'value': str(path)})
            self.assertEqual(history[-1]['kind'], 'intervention_intent')
            raise ValueError('lost receipt')

        self.herdr.side_effect = herdr
        receipt = live.send(self.run_dir, self.manifest, secret)
        self.assertEqual(receipt['kind'], 'customer')
        self.assertEqual(events(self.run_dir)[-1]['message'], receipt['message'])
        with self.assertRaisesRegex(ValueError, 'lost receipt'):
            live.send(self.run_dir, self.manifest, 'assistance', intervention=True)
        self.herdr.reset_mock()
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            live.send(self.run_dir, self.manifest, 'retry')
        self.herdr.assert_not_called()
        self.assertEqual([e['kind'] for e in events(self.run_dir)],
                         ['launch', 'customer_intent', 'customer', 'intervention_intent'])

    def test_session_path_cannot_name_a_different_session_or_escape_the_pin(self):
        event(self.run_dir, 'launch', **self.pin)
        session_dir = Path(self.pin['session_dir'])
        session_dir.mkdir(parents=True)
        name = f'session_{self.pin["session"]}.jsonl'
        outside = self.root / name
        outside.touch()
        (session_dir / name).symlink_to(outside)
        for path in (outside, session_dir / name, session_dir / 'session_wrong.jsonl'):
            with self.subTest(path=path):
                self.herdr.reset_mock()
                self.herdr.side_effect = None
                self.herdr.return_value = self.agent(agent_session={
                    'source': 'herdr:omp', 'agent': 'omp', 'kind': 'path', 'value': str(path)})
                with self.assertRaisesRegex(ValueError, 'identity'):
                    live.send(self.run_dir, self.manifest, 'response')
                self.herdr.assert_called_once()
        self.herdr.reset_mock()
        with self.assertRaisesRegex(ValueError, 'leading dashes'):
            live.send(self.run_dir, self.manifest, '--unexpected-option')
        self.herdr.assert_not_called()

    def test_observe_retains_actual_status_and_only_assigned_record_snapshots(self):
        self.git(self.project, 'init', '-q')
        self.git(self.project, '-c', 'user.name=Verifier', '-c', 'user.email=test@example.invalid',
                 'commit', '-qm', 'base', '--allow-empty')
        linked = self.root / 'linked'
        self.git(self.project, 'worktree', 'add', '--detach', str(linked))
        other = self.root / 'unassigned'
        other.mkdir()
        self.git(other, 'init', '-q')
        relative = Path('.sdlc/orchestrations') / self.run_id
        for checkout, name, content in ((self.project, 'factory-run.md', 'planning original'),
                                        (linked, 'verdict.md', 'invalid handoff retained verbatim'),
                                        (other, 'outcome.md', 'outside project')):
            directory = checkout / relative
            directory.mkdir(parents=True)
            (directory / name).write_text(content)
        (self.project / relative / 'outcome.md').symlink_to(other / relative / 'outcome.md')
        os.link(other / relative / 'outcome.md', self.project / relative / 'answer-01.md')
        (self.project / relative / 'telemetry.env').write_text('credentials')
        other_run = (self.project / relative).with_name('other-run')
        other_run.mkdir()
        (other_run / 'factory-run.md').write_text('outside run')
        event(self.run_dir, 'launch', **self.pin)
        self.herdr.side_effect = [self.agent(agent_status='working'), ValueError('wait timeout'),
                                  self.agent(agent_status='working'), self.agent(agent_status='blocked')]
        first = live.observe(self.run_dir, self.manifest, 9)
        self.assertEqual(first['status'], 'working')
        self.assertTrue(first['wait_unconfirmed'])
        self.assertEqual(self.herdr.call_args_list[1].args, ('agent', 'wait', 'w7:p2', '--timeout', '3000'))
        first_evidence = self.run_dir / first['evidence']
        snapshot = json.loads(first_evidence.read_text())
        retained = {Path(row['checkout']).name: (self.run_dir / row['path']).read_text() for row in snapshot['records']}
        self.assertEqual(retained, {self.project.name: 'planning original', linked.name: 'invalid handoff retained verbatim'})
        self.assertEqual({Path(row['source']).name for row in snapshot['skipped']}, {'outcome.md', 'answer-01.md'})
        (linked / relative / 'verdict.md').write_text('corrected handoff')
        second = live.observe(self.run_dir, self.manifest, 0)
        self.assertEqual(second['status'], 'blocked')
        self.assertNotEqual(second['evidence'], first['evidence'])
        old_verdict = next(row for row in snapshot['records'] if row['checkout'] == str(linked))
        self.assertEqual((self.run_dir / old_verdict['path']).read_text(), 'invalid handoff retained verbatim')
        self.assertEqual(events(self.run_dir)[-1]['evidence'], second['evidence'])

    def test_observe_does_not_report_status_from_a_reused_session_context(self):
        event(self.run_dir, 'launch', **self.pin)
        self.herdr.side_effect = [self.agent(agent_status='working'), {}, self.agent(cwd=str(self.root))]
        result = live.observe(self.run_dir, self.manifest, 1)
        self.assertIsNone(result['status'])
        self.assertFalse(result['identity_verified'])
        self.assertTrue((self.run_dir / result['evidence']).is_file())


if __name__ == '__main__':
    unittest.main()
