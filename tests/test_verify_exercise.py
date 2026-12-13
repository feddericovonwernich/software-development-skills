import argparse
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from verification import exercise as ex
from verification.core import event


class ExerciseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(ex, 'RUNS', self.root / 'runs'))
        self.enterContext(patch.object(tempfile, 'tempdir', tmp.name))
        self.enterContext(patch.dict(os.environ, {f'GIT_{role}_{key}': value for role in ('AUTHOR', 'COMMITTER')
                                                  for key, value in [('NAME', 'Test'), ('EMAIL', 'test@example.invalid')]}))
        self.cli = runpy.run_path(str(ex.ROOT / 'bin/factory-verify'))['main']
        self.m = self.command('create', candidate='HEAD', mode='qualification', scenario='wordcount',
                              regression=None, limit_seconds=3600)
        self.run = ex.RUNS / self.m['id']
        self.project = Path(self.m['project'])

    def command(self, action, **kwargs):
        args = argparse.Namespace(action=action, **kwargs)
        if action != 'create':
            args.run = self.m['id']
        return self.cli(args)

    def test_install_resume_accept_and_cleanup(self):
        installed = self.command('install')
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

    def test_reject_changed_build_and_manifest(self):
        self.command('install')
        (self.project / '.software-factory/bin/factory').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'changed installed build'):
            self.command('resume')
        (self.run / 'manifest.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'manifest'):
            self.command('inspect')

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
