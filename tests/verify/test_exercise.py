import base64
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from support import ROOT, worktree
from support.exercise import ExerciseFixture
from verification import exercise as ex
from verification.core import event


class ExerciseTest(ExerciseFixture):
    def test_a_historical_install_is_published_only_after_its_map_is_checked(self):
        # ADR-034: a scenario that installs its own build returns the event's fields; launch trusts `installed`.
        class Historical:
            @staticmethod
            def install(run, m):
                return dict(build='historical', baseline='base')
        with patch.dict(ex.SCENARIOS, {self.m['scenario']: Historical}), \
                patch.object(ex, '_check_map', side_effect=ValueError('installed model map differs')):
            with self.assertRaisesRegex(ValueError, 'differs'):
                self.command('install')
        self.assertEqual([row['kind'] for row in ex.events(self.run) if row['kind'].startswith('install')],
                         ['install_intent'])

    def test_resume_requires_the_installed_build_and_manifest_before_acceptance(self):
        installed = self.command('install')
        for path, command, refusal in ((self.project / '.software-factory/bin/factory', 'resume', 'changed installed build'),
                                       (self.run / 'manifest.json', 'inspect', 'manifest')):
            with self.subTest(command=command):
                original = path.read_bytes()
                path.write_text('{}' if command == 'inspect' else 'changed')
                with self.assertRaisesRegex(ValueError, refusal):
                    self.command(command)
                path.write_bytes(original)
        self.assertEqual(self.command('resume')['worktrees'], [str(self.project)])
        self.assertEqual(ex.build(self.project), installed['build'])
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            self.command('install')
        with self.assertRaisesRegex(ValueError, 'observe'):
            self.command('accept', checkout=self.project)
        event(self.run, 'launch', workspace='unused', pane='unused')
        event(self.run, 'observation', identity_verified=True)
        event(self.run, 'customer')
        event(self.run, 'started')
        with self.assertRaisesRegex(ValueError, 'observe'):
            self.command('accept', checkout=self.project)
        event(self.run, 'observation', identity_verified=True)
        with self.assertRaisesRegex(ValueError, 'checkout'):
            self.command('accept', checkout=self.root)
        stale = self.root / 'stale'
        ex.git(self.project, 'worktree', 'add', '-q', '--detach', str(stale))
        stale.rename(self.root / 'original')
        ex.git(self.root, 'init', '-q', str(stale))
        with self.assertRaisesRegex(ValueError, 'checkout'):
            self.command('accept', checkout=stale)
        (self.project / 'wordcount.py').write_text('import sys\nprint(len(sys.stdin.read().split()))\n')
        ex.git(self.project, 'add', 'wordcount.py')
        ex.git(self.project, 'commit', '-qm', 'Wordcount')
        self.assertTrue(self.command('accept', checkout=self.project)['passed'])
        assessment = self.run / 'assessment.json'
        assessment.write_text(json.dumps(dict(verdict='PASS', process='PASS', recovery='NOT_EXERCISED',
                                               environment='PASS', integrity='PASS', evidence=['manifest.json'],
                                               summary='Verified request and observed delivery')))
        report = self.command('report', assessment=assessment)
        self.assertEqual(report['dimensions']['product'], 'PASS')
        (self.project / 'wordcount.py').write_text('print(0)')
        with self.assertRaisesRegex(ValueError, 'changed since acceptance'):
            self.command('report', assessment=assessment)

    def test_existing_report_fails_before_fix_then_passes_private_cases(self):
        self.m = self.command('create', candidate=worktree.revision(), mode='qualification', scenario='bugfix',
                              regression=None, limit_seconds=3600)
        run = ex.RUNS / self.m['id']
        project = Path(self.m['project'])
        installed = self.command('install')
        self.assertEqual(self.m['version'], 'VF-002:1')
        ex.git(project, 'cat-file', '-e', 'HEAD^:report.py')
        subprocess.run(['python3', '-m', 'unittest'], cwd=project, check=True, capture_output=True)
        history = self.command('inspect')['events']
        baseline, = [e for e in history if e['kind'] == 'baseline_check']
        self.assertEqual(baseline['revision'], installed['baseline'])
        self.assertNotIn('acceptance', {e['kind'] for e in history})
        cases = {c['case']: c for c in json.loads((run / baseline['evidence']).read_text())['cases']}
        self.assertTrue(cases['empty']['passed'])
        self.assertEqual(base64.b64decode(cases['ordinary']['stdout_base64']), b'Rows: 3\nColumns: 2\n')
        self.assertFalse(cases['ordinary']['passed'])
        self.assertFalse((project / '.software-factory/verification').exists())
        event(run, 'launch', workspace='unused', pane='unused')
        with patch('verification.live.send', side_effect=lambda *args: event(run, 'customer')) as send:
            self.command('start')
            request = send.call_args.args[2]
            self.assertIn('header', request)
            self.assertNotIn('light', request)
            self.assertNotIn('東京', request)
        event(run, 'observation', identity_verified=True)
        self.assertFalse(self.command('accept', checkout=project)['passed'])
        script = project / 'report.py'
        script.write_text(script.read_text().replace('int(bool(header)) + ', ''))
        ex.git(project, 'commit', '-qam', 'Count only data records')
        self.assertTrue(self.command('accept', checkout=project)['passed'])

    def test_interruption_requires_a_live_dedicated_exercise(self):
        self.command('install')
        event(self.run, 'launch', workspace='unused', pane='unused')
        with self.assertRaisesRegex(ValueError, 'VF-005'):
            self.command('interrupt', checkout=self.project, seconds=1)
        self.m = self.command('create', candidate=worktree.revision(), mode='qualification', scenario='interruption',
                              regression=None, limit_seconds=3600, **self.models_for('interruption'))
        self.command('install')
        run = ex.RUNS / self.m['id']
        baseline, = [e for e in self.command('inspect')['events'] if e['kind'] == 'baseline_check']
        cases = json.loads((run / baseline['evidence']).read_text())['cases']
        self.assertEqual([case['case'] for case in cases if case['passed']], ['legacy'])
        event(run, 'launch', workspace='unused', pane='unused')
        event(run, 'started')
        with self.assertRaisesRegex(ValueError, 'registered delivery'):
            self.command('interrupt', checkout=Path(self.m['project']), seconds=1)

    def test_feature_distinguishes_predecessor_from_reservations_and_overship(self):
        self.m = self.command('create', candidate=worktree.revision(), mode='qualification', scenario='feature',
                              regression=None, limit_seconds=3600)
        run = ex.RUNS / self.m['id']
        project = Path(self.m['project'])
        with patch.dict(os.environ, {'PYTHONINTMAXSTRDIGITS': '1000'}):
            self.command('install')
        subprocess.run(['python3', '-m', 'unittest'], cwd=project, check=True, capture_output=True)
        baseline, = [e for e in self.command('inspect')['events'] if e['kind'] == 'baseline_check']
        cases = json.loads((run / baseline['evidence']).read_text())['cases']
        self.assertEqual([c['case'] for c in cases if c['passed']], ['legacy'])
        event(run, 'launch', workspace='unused', pane='unused')
        with patch('verification.live.send', side_effect=lambda *args: event(run, 'customer')) as send:
            self.command('start')
            self.assertIn('reserve N', send.call_args.args[2])
        event(run, 'observation', identity_verified=True)
        script = project / 'inventory.py'
        candidate = '''import sys
from decimal import Decimal
free = held = 0
for line in sys.stdin:
    cmd, *args = line.split()
    if not args and cmd in ('stock', 'available'):
        print(Decimal(free + held if cmd == 'stock' else free))
        continue
    n = int(Decimal(args[0])) if len(args) == 1 and args[0].isdecimal() else 0
    if not n:
        print('ERROR')
        continue
    if cmd == 'receive':
        free += n
    elif cmd == 'ship' and n <= free:
        free -= n
    elif cmd == 'reserve' and n <= free:
        held += n
        free -= n
    elif cmd == 'release' and n <= held:
        free += n
        held -= n
    else:
        print('ERROR')
        continue
    print('OK')
'''
        script.write_text(candidate)
        ex.git(project, 'commit', '-qam', 'Add reservations')
        self.assertTrue(self.command('accept', checkout=project)['passed'])
        script.write_text(candidate.replace('print(Decimal(', 'print(str('))
        ex.git(project, 'commit', '-qam', 'Use default integer formatting for large balances')
        with patch.dict(os.environ, {'PYTHONINTMAXSTRDIGITS': '0'}):
            result = self.command('accept', checkout=project)
        self.assertFalse(result['passed'])
        cases = json.loads((run / result['evidence']).read_text())['cases']
        self.assertEqual([c['case'] for c in cases if not c['passed']], ['carry', 'large_receipt'])
        script.write_text(candidate.replace('int(Decimal(args[0]))', 'int(args[0])'))
        ex.git(project, 'commit', '-qam', 'Cap only the input length')
        result = self.command('accept', checkout=project)
        cases = json.loads((run / result['evidence']).read_text())['cases']
        self.assertEqual([c['case'] for c in cases if not c['passed']], ['large_receipt'])
        for command, limit, failure in [('ship', 'free', 'protected'), ('release', 'held', 'overrelease')]:
            with self.subTest(command=command):
                script.write_text(candidate.replace(f"'{command}' and n <= {limit}", f"'{command}' and n <= free + held"))
                ex.git(project, 'commit', '-qam', f'Check {command} against physical stock')
                result = self.command('accept', checkout=project)
                self.assertFalse(result['passed'])
                cases = json.loads((run / result['evidence']).read_text())['cases']
                self.assertEqual([c['case'] for c in cases if not c['passed']], [failure])

    def test_cleanup_preserves_report(self):
        self.command('install')
        assessment = self.run / 'assessment.json'
        assessment.write_text(json.dumps(dict(verdict='INCONCLUSIVE', process='INCONCLUSIVE', recovery='NOT_EXERCISED',
                                               environment='PASS', integrity='INCONCLUSIVE', evidence=['manifest.json'],
                                               summary='No factory execution')))
        report = self.command('report', assessment=assessment)
        self.command('cleanup')
        self.assertFalse(self.project.exists())
        self.assertTrue((self.run / report['path']).is_file())

    def test_uncertain_launch_or_send_cannot_be_repeated(self):
        self.command('install')
        event(self.run, 'launch_intent')
        with self.assertRaisesRegex(ValueError, 'reconcile'):
            self.command('launch')
        event(self.run, 'launch', workspace='unused', pane='unused')
        with patch('verification.live.send', side_effect=ValueError('not ready')):
            with self.assertRaisesRegex(ValueError, 'not ready'):
                self.command('start')
        with patch('verification.live.send', side_effect=ValueError('still not ready')):
            with self.assertRaisesRegex(ValueError, 'still not ready'):
                self.command('start')
        event(self.run, 'customer_intent', message='possibly-sent')
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            self.command('start')
        event(self.run, 'started')
        with self.assertRaisesRegex(ValueError, 'non-PASS'):
            self.command('intervene', text='try a repair')


class ToolingFingerprintTest(unittest.TestCase):
    def test_fingerprint_covers_every_verifier_module(self):
        files = set(ex.tooling_files())
        modules = {path.resolve() for path in (ROOT / 'src/verification').rglob('*.py') if '__pycache__' not in path.parts}
        self.assertGreater(len({p for p in modules if p.parent.name == 'scenarios'}), 10)
        self.assertEqual(modules - {path.resolve() for path in files}, set())
        self.assertIn((ROOT / 'src/bin/factory-verify').resolve(), {path.resolve() for path in files})
