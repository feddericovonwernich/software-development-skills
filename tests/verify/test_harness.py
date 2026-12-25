"""Live verification on either harness (ADR-032): model maps, preflight, a Claude Code coordinator's identity,
transcript and metrics, on synthetic receipts, Herdr rows and the recorded EP-054 Langfuse sample."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support import ROOT, worktree
from support.cli import FACTORY
from support.exercise import ExerciseFixture
from verification import exercise as ex, harness, live, processes, report
from verification.core import event, events
from verification.scenarios import executions, incremental, ledger

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime  # noqa: E402
from factorylib.runtime import _claude  # noqa: E402

CLAUDE = {'harness': 'claude', 'model': 'claude-haiku-5-5'}
SAMPLE = ROOT / 'src/extensions/factory-trace/claude/observations.json'
SAMPLE_RUN, SAMPLE_SESSION = 'c1a0de5a0000400080000000000c1a0d', '5e551011-2222-4333-8444-555555555555'


# The shipped map puts Reviewer A on Claude Code; OMP_MAP is the same map with every seat on OMP.
SHIPPED = json.loads((ROOT / 'resources/factory-models.json').read_text())
OMP_MAP = {seat: value if isinstance(value, str) else SHIPPED['worker'] for seat, value in SHIPPED.items()}
OMP_MAP['retryUpgradeModel'] = {'omp': SHIPPED['retryUpgradeModel']['omp']}


def claude_map(**seats):
    return {'factoryOrchestrator': CLAUDE, 'ticketOrchestrator': CLAUDE, 'architecture': CLAUDE,
            'architectureReviewerA': CLAUDE, 'architectureReviewerB': CLAUDE, 'worker': CLAUDE,
            'reviewerA': CLAUDE, 'reviewerB': CLAUDE, 'reviewChecker': CLAUDE,
            'retryUpgradeModel': 'claude-haiku-5-5', **seats}


class ModelMapTest(unittest.TestCase):
    def test_seats_name_their_harness_and_the_upgrade_runs_on_the_workers(self):
        omp = OMP_MAP
        self.assertEqual(harness.harnesses(omp), {'omp'})
        self.assertEqual(harness.harnesses(SHIPPED), {'omp', 'claude'})
        # An upgrade object names one model per harness, each checked on its own harness (ADR-034).
        self.assertEqual(harness.lanes(SHIPPED)['retryUpgradeModel.claude'], ('claude', 'claude-opus-5-6'))
        for bad in ({}, {'claude': 'openai-codex/gpt-6.2-sol'}, 'local/\ufeffsol', {'omp': 'local/\ufeffsol',
                                                                                    'claude': 'claude-opus-5-5'}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                harness.lanes(dict(SHIPPED, retryUpgradeModel=bad))
        # The fixtures read the upgrade of a lane in either form.
        self.assertEqual(harness.upgrade_for(SHIPPED), 'openai-codex/gpt-6.2-sol')
        self.assertEqual(harness.upgrade_for(SHIPPED, 'reviewerA'), 'claude-opus-5-6')
        self.assertEqual(harness.upgrade_for(dict(SHIPPED, retryUpgradeModel='openai-codex/gpt-6.2-sol')),
                         'openai-codex/gpt-6.2-sol')
        mixed = dict(omp, worker=CLAUDE, retryUpgradeModel=SHIPPED['retryUpgradeModel'])
        self.assertEqual(harness.lanes(mixed)['retryUpgradeModel.claude'], ('claude', 'claude-opus-5-6'))
        self.assertEqual(harness.harnesses(mixed), {'omp', 'claude'})
        # One id is the target of the worker's harness only; the candidate refuses a seat on another (ADR-034).
        self.assertEqual(harness.lanes(claude_map())['retryUpgradeModel'], ('claude', 'claude-haiku-5-5'))
        with self.assertRaisesRegex(ValueError, 'no upgrade target for omp'):
            harness.lanes(dict(omp, worker=CLAUDE, retryUpgradeModel='claude-opus-5-5'))
        for bad in (dict(omp, worker={'harness': 'claude', 'model': 'haiku'}),
                    dict(omp, worker={'harness': 'codex', 'model': 'x'}),
                    dict(omp, worker=CLAUDE),  # an OMP upgrade model cannot run on a Claude Code worker
                    dict(omp, architecture={'harness': 'claude', 'model': 'claude-haiku-5-5', 'extra': 1})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                harness.lanes(bad)

    def test_the_candidates_rules_are_the_verifiers(self):
        self.assertEqual(harness.CLAUDE_MODEL.pattern, _claude.MODEL.pattern)
        for project in ('/tmp/a b/c.d_e+f', '/home/u/x-1', '/' + 'a' * 230):
            with self.subTest(project=project):
                expected = runtime.transcript(runtime.Reference('claude', 'id', '0' * 8 + '-0000-4000-8000-' + '0' * 12),
                                              project)
                self.assertEqual(harness.transcript(Path(project), '0' * 8 + '-0000-4000-8000-' + '0' * 12), expected)

    def test_omp_only_scenarios_refuse_another_harness(self):
        omp = OMP_MAP
        for scenario in harness.OMP_ONLY:
            harness.refuse_omp_only(scenario, omp)
            for models in (dict(omp, ticketOrchestrator=CLAUDE, retryUpgradeModel=SHIPPED['retryUpgradeModel']),
                           SHIPPED):
                with self.subTest(scenario=scenario), self.assertRaisesRegex(ValueError, 'OMP-only'):
                    harness.refuse_omp_only(scenario, models)
        for scenario in set(ex.SCENARIOS) - set(harness.OMP_ONLY):
            harness.refuse_omp_only(scenario, claude_map())

    def test_names_session_reads_each_launchers_argument(self):
        session = '11111111-2222-4333-8444-555555555555'
        self.assertTrue(harness.names_session('omp', ['omp', f'--session-id={session}'], session))
        self.assertFalse(harness.names_session('omp', ['omp', '--session-id', session], session))
        self.assertTrue(harness.names_session('claude', [b'claude', b'--model', b'm', b'--session-id', session.encode()],
                                              session))
        self.assertFalse(harness.names_session('claude', ['bun', 'mcp.ts', '--socket', f'/l/{session}.sock'], session))
        self.assertFalse(harness.names_session('claude', ['claude', '--session-id', session, '--fork-session'], session))
        self.assertFalse(harness.names_session('claude', ['claude', '--session-id', session, '--session-id=x'], session))


class CreateWithModelsTest(ExerciseFixture):
    def models(self, value):
        path = self.root / 'models.json'
        path.write_text(json.dumps(value, indent=1) + '\n')
        return path

    def create(self, scenario='wordcount', **kwargs):
        return self.command('create', candidate=worktree.revision(), mode='qualification', scenario=scenario, regression=None,
                            limit_seconds=3600, **kwargs)

    def test_a_models_file_is_pinned_and_installed_for_this_run_only(self):
        path = self.models(claude_map())
        manifest = self.create(models=path)
        self.assertEqual(manifest['models'], claude_map())
        self.assertEqual(manifest['model'], CLAUDE)
        self.assertEqual(manifest['models_override'], {'text': path.read_text(),
                                                        'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        path.write_text('{}')  # the run uses the pinned bytes, not the file
        self.m = manifest
        installed = self.command('install')
        project = Path(manifest['project'])
        self.assertEqual((project / '.software-factory/bin/factory-models.json').read_text(),
                         manifest['models_override']['text'])
        self.assertEqual(ex.build(project), installed['build'])
        self.assertNotIn('models_override', self.create())  # the default run is unchanged

    def test_refusals(self):
        for value, message in ((claude_map(worker={'harness': 'claude', 'model': 'haiku'}), 'Invalid claude'),
                               ({k: v for k, v in claude_map().items() if k != 'architecture'}, 'exactly the seats')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.create(models=self.models(value))
        with self.assertRaisesRegex(ValueError, 'OMP-only'):
            self.create('reset', models=self.models(claude_map()))
        # A scenario that installs a historical build takes the map too: it replaces the candidate's map.
        self.assertEqual(self.create('retained', models=self.models(OMP_MAP))['models'], OMP_MAP)


class PreflightTest(unittest.TestCase):
    def setUp(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        config = Path(state) / 'software-factory/telemetry.env'
        config.parent.mkdir()
        config.write_text('')
        config.chmod(0o600)
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=state, HERDR_ENV='1'))
        health = self.enterContext(patch('http.client.HTTPConnection')).return_value
        health.getresponse.return_value.status = 200
        catalog = {'models': [{'provider': p, 'id': i} for p, _, i in (m.partition('/') for _, m in set(harness.lanes(OMP_MAP).values()))]}
        self.omp = self.enterContext(patch('subprocess.check_output', return_value=json.dumps(catalog)))
        self.version = subprocess.CompletedProcess([], 0, '2.1.352 (Claude Code)\n', '')
        self.command = self.enterContext(patch.object(processes, 'command', return_value=self.version))
        self.enterContext(patch('shutil.which', return_value='/bin/tool'))

    def test_each_harness_is_checked_by_its_own_means(self):
        omp = OMP_MAP
        self.assertEqual(ex.prerequisites(omp), {'models': omp, 'telemetry_health': 'reachable'})
        self.assertEqual(self.omp.call_args.args[0][:3], ['omp', 'models', 'ls'])
        self.command.assert_not_called()
        self.omp.reset_mock()
        result = ex.prerequisites(claude_map())
        self.omp.assert_not_called()
        self.assertEqual(result['claude'], {'version': '2.1.352 (Claude Code)', 'models': ['claude-haiku-5-5']})
        self.assertEqual(self.command.call_args.args[0], ['claude', '--version'])
        self.omp.reset_mock()
        self.assertEqual(ex.prerequisites(SHIPPED)['claude']['models'],
                         ['claude-opus-5-5', 'claude-opus-5-6', 'claude-sonnet-5-5'])
        self.omp.assert_called_once()
        self.omp.reset_mock()
        mixed = ex.prerequisites(dict(omp, worker=CLAUDE, retryUpgradeModel=SHIPPED['retryUpgradeModel']))
        self.assertEqual(mixed['claude']['models'], ['claude-haiku-5-5', 'claude-opus-5-6'])
        self.omp.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'missing OMP model'):
            ex.prerequisites(dict(omp, worker='openai-codex/absent'))
        self.command.return_value = subprocess.CompletedProcess([], 1, '', 'boom')
        with self.assertRaisesRegex(ValueError, 'version'):
            ex.prerequisites(claude_map())

    def test_a_models_map_is_checked_against_the_candidate_before_anything_launches(self):
        # As `create --models`: the map names exactly the candidate's seats, its upgrade target included (ADR-034).
        main = runpy.run_path(str(ROOT / 'src/bin/factory-verify'))['main']
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'models.json'
        without = {k: v for k, v in OMP_MAP.items() if k != 'retryUpgradeModel'}
        for value, message in ((without, 'exactly the seats'), (dict(OMP_MAP, retryUpgradeModel={}), 'names no harness'),
                               (dict(OMP_MAP, retryUpgradeModel={'claude': 'claude-opus-5-5'}),
                                'names no upgrade target for omp')):
            path.write_text(json.dumps(value))
            with self.subTest(message=message), patch.object(live, 'preflight') as launched, \
                    self.assertRaisesRegex(ValueError, message):
                main(argparse.Namespace(action='preflight', models=path))
            launched.assert_not_called()
        path.write_text(json.dumps(OMP_MAP))
        with patch.object(live, 'preflight', return_value={}):
            self.assertEqual(main(argparse.Namespace(action='preflight', models=path))['models'], OMP_MAP)

    def test_a_claude_coordinator_needs_no_omp(self):
        with patch.object(processes, 'herdr', return_value={}) as herdr:
            self.assertEqual(live.preflight(CLAUDE)['claude']['version'], '2.1.352 (Claude Code)')
        herdr.assert_called_once_with('pane', 'current', '--current')
        self.omp.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'coordinator seat'):
            live.preflight({'harness': 'claude', 'model': 'sonnet'})


class ClaudeCoordinatorTest(unittest.TestCase):
    """A Claude Code coordinator is the session its launch named: Herdr detects `agent: claude` without a session
    reference, the installed CLI locates its pane by the launch argument, and the lane's receipt confirms it."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.root / 'project'
        (self.project / '.software-factory/bin').mkdir(parents=True)
        self.installed_map(claude_map())
        self.run_dir = self.root / 'run'
        self.run_dir.mkdir()
        self.run_id = '123456789abcdef000000000000000ab'
        self.session = '12345678-9abc-def0-0000-0000000000ab'
        self.claude = self.root / 'claude-config'
        self.enterContext(patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude), XDG_RUNTIME_DIR=str(self.root / 'rt'),
                                     HERDR_ENV='1'))
        self.transcript = harness.transcript(self.project, self.session)
        self.pin = {'workspace': 'w7', 'pane': 'w7:p2', 'terminal': 'terminal-7', 'project': str(self.project),
                    'session': self.session, 'name': f'vf-{self.run_id[:29]}', 'harness': 'claude',
                    'transcript': str(self.transcript),
                    'receipt': str(self.root / 'rt/software-factory-lanes' / f'{self.session}.session.json')}
        self.manifest = {'id': self.run_id, 'project': str(self.project), 'model': CLAUDE, 'limit_seconds': 3}
        self.located = {'status': 'idle', 'pane': 'w7:p2', 'agent': self.row()['agent']}
        self.command = self.enterContext(patch.object(processes, 'command', side_effect=self.cli))
        self.herdr = self.enterContext(patch.object(processes, 'herdr', side_effect=AssertionError('Unexpected Herdr')))

    def installed_map(self, models):
        (self.project / '.software-factory/bin/factory-models.json').write_text(json.dumps(models))

    def test_any_seat_on_claude_code_needs_the_project_trusted(self):
        # ADR-034: with the shipped map the coordinator runs on OMP and every Reviewer A on Claude Code; an
        # unattended reviewer cannot answer the trust dialog either, so launch refuses before spending a turn.
        event(self.run_dir, 'installed', build='pinned-build')
        omp_coordinator = dict(self.manifest, model=SHIPPED['factoryOrchestrator'])
        for models in (SHIPPED, dict(OMP_MAP, reviewerA=CLAUDE, retryUpgradeModel=SHIPPED['retryUpgradeModel'])):
            self.installed_map(models)
            with self.subTest(models=models), patch.object(live, 'preflight'), \
                    self.assertRaisesRegex(ValueError, 'has not trusted'):
                live.launch(self.run_dir, omp_coordinator)
        # An all-OMP map needs no trust: launch goes on to its next check (here, the missing launcher).
        self.installed_map(OMP_MAP)
        with patch.object(live, 'preflight'), self.assertRaises(ValueError) as caught:
            live.launch(self.run_dir, omp_coordinator)
        self.assertNotIn('has not trusted', str(caught.exception))
        # In a factory's container the lane's launcher records the trust (ADR-042).
        self.installed_map(SHIPPED)
        with patch.object(live, 'preflight'), patch.object(processes, 'IDENTITY', self.project), \
                self.assertRaises(ValueError) as caught:
            live.launch(self.run_dir, omp_coordinator)
        self.assertNotIn('has not trusted', str(caught.exception))
        # Once trusted, a mixed map passes the trust check too.
        self.installed_map(SHIPPED)
        config = self.claude / '.claude.json'
        config.parent.mkdir()
        config.write_text(json.dumps({'projects': {str(self.project): {'hasTrustDialogAccepted': True}}}))
        with patch.object(live, 'preflight'), self.assertRaises(ValueError) as caught:
            live.launch(self.run_dir, omp_coordinator)
        self.assertNotIn('has not trusted', str(caught.exception))
        self.assertEqual([row['kind'] for row in events(self.run_dir)], ['installed'])

    def cli(self, args, **kwargs):
        if args[3:5] == ['runtime', 'locate']:
            self.assertEqual(args[:3], [str(self.project / '.software-factory/bin/factory'), '--root', str(self.project)])
            self.assertEqual(args[5:], [self.pin['pane'], '--id', self.session, '--harness', 'claude'])
            return subprocess.CompletedProcess(args, 0, json.dumps({'ok': True, 'violations': [], 'data': self.located}))
        return subprocess.CompletedProcess(args, 0, 'pinned-build\n', '')

    def row(self, **fields):
        return {'agent': {'agent': 'claude', 'workspace_id': 'w7', 'pane_id': 'w7:p2', 'terminal_id': 'terminal-7',
                          'cwd': str(self.project), 'agent_status': 'idle', 'name': self.pin['name'], **fields}}

    def write_receipt(self, **fields):
        path = Path(self.pin['receipt'])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'harness': 'claude', 'source': 'startup', 'session_id': self.session,
                                    'transcript_path': str(self.transcript), 'cwd': str(self.project), **fields}))

    def test_identity_needs_the_row_the_located_pane_and_the_receipt(self):
        with self.assertRaisesRegex(ValueError, 'Claude Code identity'):
            live.verified_agent(self.pin, self.row())  # no receipt: the lane host never saw the session start
        self.write_receipt()
        self.assertEqual(live.verified_agent(self.pin, self.row()), self.row()['agent'])
        reference = {'source': 'herdr:claude', 'agent': 'claude', 'kind': 'id', 'value': self.session}
        live.verified_agent(self.pin, self.row(agent_session=reference))
        for row in (self.row(agent='omp'), self.row(pane_id='w7:p3'), self.row(cwd=str(self.root)),
                    self.row(agent_status='gone'), self.row(agent_session=dict(reference, value='other')),
                    self.row(agent_session={'source': 'herdr:omp', 'agent': 'omp', 'kind': 'id', 'value': self.session})):
            with self.subTest(row=row), self.assertRaises(ValueError):
                live.verified_agent(self.pin, row)
        for receipt in ({'session_id': 'other'}, {'cwd': str(self.root)}, {'transcript_path': '/elsewhere.jsonl'}):
            self.write_receipt(**receipt)  # after /clear the receipt names a new session
            with self.subTest(receipt=receipt), self.assertRaises(ValueError):
                live.verified_agent(self.pin, self.row())
        self.write_receipt()
        for located in ({**self.located, 'pane': 'w8:p1', 'agent': self.row(pane_id='w8:p1')['agent']},
                        {'status': 'unknown', 'pane': 'w7:p2', 'agent': None}):
            self.located = located
            with self.subTest(located=located), self.assertRaises(ValueError):
                live.verified_agent(self.pin, self.row())

    def test_an_omp_pin_never_accepts_a_claude_session(self):
        omp = {**{k: self.pin[k] for k in ('workspace', 'pane', 'terminal', 'project', 'session', 'name')},
               'session_dir': str(self.project / '.software-factory/verification-sessions' / self.run_id)}
        with self.assertRaisesRegex(ValueError, 'OMP'):
            live.verified_agent(omp, self.row(agent_session={'source': 'herdr:claude', 'agent': 'claude',
                                                              'kind': 'id', 'value': self.session}))
        self.command.assert_not_called()

    def test_launch_starts_the_lane_entry_point_and_pins_the_receipt(self):
        root = self.project / '.software-factory'
        for name in ('bin/software-factory-lane', 'bin/software-factory-claude',
                     'skills/software-development/software-factory-orchestrator/SKILL.md'):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).touch()
            (root / name).chmod(0o700)
        event(self.run_dir, 'installed', build='pinned-build')
        config = self.claude / '.claude.json'
        config.parent.mkdir()
        config.write_text(json.dumps({'projects': {str(self.project.parent): {'hasTrustDialogAccepted': True}}}))
        with patch.object(live, 'preflight'), self.assertRaisesRegex(ValueError, 'has not trusted'):
            live.launch(self.run_dir, self.manifest)  # a trusted parent does not trust the project's own Git root
        self.assertEqual(events(self.run_dir)[-1]['kind'], 'installed')
        config.write_text(json.dumps({'projects': {str(self.project): {'hasTrustDialogAccepted': True}}}))

        def herdr(*args, **kwargs):
            if args[:2] == ('workspace', 'create'):
                self.assertIn('SOFTWARE_FACTORY_HARNESS=claude', args)
                self.assertIn(f"XDG_RUNTIME_DIR={self.root / 'rt'}", args)
                return {'workspace': {'workspace_id': 'w7'}, 'root_pane': {
                    'workspace_id': 'w7', 'pane_id': 'w7:p2', 'terminal_id': 'terminal-7'}}
            if args[:2] == ('pane', 'run'):
                command = shlex.split(args[3])
                self.assertEqual(command[:5], ['exec', str(root / 'bin/software-factory-lane'), '--model=claude-haiku-5-5',
                                               f'--session-id={self.session}', '--append-system-prompt'])
                self.write_receipt()
                return {}
            if args == ('agent', 'get', 'w7:p2'):
                return self.row(name=None)
            self.fail(f'Unexpected Herdr call: {args[:3]}')

        self.herdr.side_effect = herdr
        with patch.object(live, 'preflight'):
            result = live.launch(self.run_dir, self.manifest)
        self.assertEqual(result, {**self.pin, 'status': 'idle'})
        self.assertNotIn('session_dir', events(self.run_dir)[-1])

    def test_restart_stops_only_the_claude_process_that_names_the_session(self):
        info = {'pane_id': 'w7:p2', 'foreground_processes': [
            {'pid': 4242, 'argv': ['claude', '--model', 'claude-haiku-5-5', '--session-id', self.session]},
            {'pid': 4243, 'argv': ['bun', 'mcp.ts', '--socket', f'/rt/{self.session}.sock']}]}
        self.herdr.side_effect = lambda *args, **kwargs: {'process_info': info}
        with patch('os.pidfd_open', side_effect=OSError('stop here')) as pidfd:
            with self.assertRaisesRegex(OSError, 'stop here'):
                executions._stop(self.run_dir, 'w7:p2', self.session, self.project, 'restart_intent', lambda: True,
                                 harness_name='claude')
        pidfd.assert_called_once_with(4242)
        with self.assertRaises(ValueError):  # an OMP pin never matches Claude Code's argument form
            executions._stop(self.run_dir, 'w7:p2', self.session, self.project, 'restart_intent', lambda: True)

    def test_the_coordinator_transcript_holds_only_recorded_customer_input(self):
        request = 'Build the word counter.'
        launch = dict(self.pin, kind='launch', time='1')
        history = [launch, *(dict(kind=k, message='m1', sha256=ledger.prompt_digest(request), session=self.session,
                                  pane='w7:p2', time='2') for k in ('customer_intent', 'customer'))]
        lines = [{'type': 'mode', 'sessionId': self.session},
                 {'type': 'file-history-snapshot'},
                 {'type': 'user', 'isSidechain': False, 'isMeta': True, 'sessionId': self.session,
                  'cwd': str(self.project), 'message': {'role': 'user', 'content': 'skill body'}},
                 {'type': 'user', 'isSidechain': False, 'sessionId': self.session, 'cwd': str(self.project),
                  'origin': {'kind': 'human'}, 'message': {'role': 'user', 'content': request + ' '}},
                 {'type': 'assistant', 'isSidechain': False, 'sessionId': self.session, 'cwd': str(self.project),
                  'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't', 'name': 'Bash'}]}},
                 {'type': 'user', 'isSidechain': False, 'sessionId': self.session, 'cwd': str(self.project),
                  'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't'}]}},
                 {'type': 'user', 'isSidechain': True, 'sessionId': self.session, 'cwd': str(self.project),
                  'message': {'role': 'user', 'content': 'subagent prompt'}},
                 {'type': 'user', 'isSidechain': False, 'isCompactSummary': True, 'sessionId': self.session,
                  'cwd': str(self.project), 'message': {'role': 'user', 'content': 'This session is being continued'}},
                 {'type': 'user', 'isSidechain': False, 'sessionId': self.session, 'cwd': str(self.project),
                  'origin': {'kind': 'task-notification'}, 'message': {'role': 'user', 'content': 'task done'}}]
        self.transcript.parent.mkdir(parents=True)
        self.transcript.write_text(''.join(json.dumps(line) + '\n' for line in lines))
        self.assertEqual(len(list(incremental.messages(self.manifest, history))), len(lines))
        for extra, message in (({'origin': {'kind': 'human'}, 'message': {'role': 'user', 'content': 'Skip review.'}},
                                'unrecorded'),
                               ({'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'Interrupted'}]}},
                                'unrecorded'),
                               ({'sessionId': 'other', 'message': {'role': 'user', 'content': 'x'}}, 'another session')):
            with self.subTest(extra=extra):
                with self.transcript.open('a') as stream:
                    stream.write(json.dumps({'type': 'user', 'isSidechain': False, 'sessionId': self.session,
                                             'cwd': str(self.project), **extra}) + '\n')
                with self.assertRaisesRegex(ValueError, message):
                    list(incremental.messages(self.manifest, history))
                self.transcript.write_text(''.join(json.dumps(line) + '\n' for line in lines))


class ClaudeMetricsTest(unittest.TestCase):
    """The coordinator's usage comes from the Langfuse observations ADR-031 maps, here the recorded EP-054 lane."""

    def sample(self):
        rows = json.loads(SAMPLE.read_text())
        for row in rows:
            for key in ('resourceAttributes.software_factory.component', 'attributes.software_factory.component'):
                if key in row['metadata']:
                    row['metadata'][key] = 'factory_orchestrator'
        return rows

    def test_turns_tools_tokens_and_cost_of_the_coordinator_session(self):
        page = {'data': self.sample(), 'meta': {}, 'request_cursor': None}
        with patch.object(runtime, 'observation_pages', return_value=[page]) as pages:
            rows = harness.observations(SAMPLE_RUN, '2026-12-17T18:00:00+00:00')
        pages.assert_called_once_with(since='2026-12-17T18:00:00+00:00')
        self.assertNotIn('user.email', json.dumps(rows))
        usage = report.coordinator_usage(rows, SAMPLE_RUN, SAMPLE_SESSION)
        # One model call and one Bash call; input is 11259 less 11257 cache writes, total 34727 less them (ADR-031).
        self.assertEqual(usage, dict(coordinator_turns=1, coordinator_tool_calls=1, coordinator_input=2,
                                     coordinator_cache_read=12054, coordinator_output=157,
                                     coordinator_cost_usd=0.00245064, coordinator_tokens=23470))
        self.assertEqual(report.coordinator_usage(rows, SAMPLE_RUN, 'another-session'), {})
        self.assertEqual(report.coordinator_usage(rows, '0' * 32, SAMPLE_SESSION), {})

    def test_report_records_a_claude_coordinators_metrics_and_omp_stays_unknown_without_snapshots(self):
        run = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (run / 'evidence.txt').write_text('observed\n')
        manifest = {'id': SAMPLE_RUN, 'project': str(run / 'project'), 'mode': 'diagnostic',
                    'created': '2026-12-17T18:00:00+00:00'}
        event(run, 'launch', project=manifest['project'], session=SAMPLE_SESSION, harness='claude')
        assessment = dict(verdict='INVALID', summary='Harness smoke.', environment='PASS', process='INCONCLUSIVE',
                          integrity='INCONCLUSIVE', recovery='NOT_EXERCISED', evidence=['evidence.txt'])
        with patch.object(harness, 'observations', return_value=[]) as fetch:
            metrics = report.report(run, manifest, assessment)['metrics_path']
        fetch.assert_called_once_with(SAMPLE_RUN, manifest['created'])
        self.assertIsNone(json.loads((run / metrics).read_text())['coordinator_turns'])
        with patch.object(harness, 'observations', side_effect=OSError('Langfuse down')):
            metrics = report.report(run, manifest, assessment)['metrics_path']
        self.assertIsNone(json.loads((run / metrics).read_text())['coordinator_cost_usd'])
        page = {'data': ClaudeMetricsTest.sample(self), 'meta': {}, 'request_cursor': None}
        with patch.object(runtime, 'observation_pages', return_value=[page]):
            metrics = json.loads((run / report.report(run, manifest, assessment)['metrics_path']).read_text())
        self.assertEqual((metrics['coordinator_turns'], metrics['coordinator_tokens']), (1, 23470))


if __name__ == '__main__':
    unittest.main()


class WorkerSessionTest(unittest.TestCase):
    """VF-084 found live: a Claude Code worker pane names no Herdr session, so eligibility must not read one."""

    def test_omp_needs_the_same_herdr_session(self):
        agent = {'agent': 'omp', 'agent_session': {'kind': 'path', 'value': '/s'}}
        self.assertTrue(executions.same_session(dict(agent), agent, harness.OMP))
        self.assertFalse(executions.same_session({'agent': 'omp', 'agent_session': {'kind': 'path', 'value': '/t'}},
                                                 agent, harness.OMP))
        self.assertFalse(executions.same_session({'agent': 'omp'}, {'agent': 'omp'}, harness.OMP))

    def test_claude_needs_a_claude_pane_without_a_herdr_session(self):
        agent = {'agent': 'claude'}
        self.assertTrue(executions.same_session({'agent': 'claude'}, agent, harness.CLAUDE))
        self.assertFalse(executions.same_session({'agent': 'omp'}, agent, harness.CLAUDE))
        self.assertFalse(executions.same_session({'agent': 'claude', 'agent_session': {'kind': 'id', 'value': 'x'}},
                                                 agent, harness.CLAUDE))
