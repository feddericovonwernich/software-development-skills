"""An installed factory driven through a verification exercise."""
import argparse
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from support import worktree
from verification import exercise as ex


class ExerciseFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(ex, 'RUNS', self.root / 'runs'))
        self.enterContext(patch.object(tempfile, 'tempdir', tmp.name))
        self.enterContext(patch.dict(os.environ, {f'GIT_{role}_{key}': value for role in ('AUTHOR', 'COMMITTER')
                                                  for key, value in [('NAME', 'Test'), ('EMAIL', 'test@example.invalid')]}))
        self.cli = runpy.run_path(str(ex.ROOT / 'src/bin/factory-verify'))['main']
        self.m = self.command('create', candidate=worktree.revision(), mode='qualification', scenario='wordcount',
                              regression=None, limit_seconds=3600)
        self.run = ex.RUNS / self.m['id']
        self.project = Path(self.m['project'])

    def command(self, action, **kwargs):
        args = argparse.Namespace(action=action, **kwargs)
        if action != 'create':
            args.run = self.m['id']
        return self.cli(args)
