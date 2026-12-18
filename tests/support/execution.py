"""Execution claims and their writer authority."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from support import cli
from support.handoff import HandoffFixture


def authority(launch):
    return dict(SOFTWARE_FACTORY_EXECUTION_DISPATCH=launch['dispatch'],
                SOFTWARE_FACTORY_EXECUTION_ID=launch['execution_id'],
                SOFTWARE_FACTORY_EXECUTION_GENERATION=str(launch['generation']))


class ExecutionFixture(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1',
                                     SOFTWARE_FACTORY_COMPONENT='factory_orchestrator'))

    def worker(self, *, activate=True):
        f = HandoffFixture()
        self.addCleanup(f.doCleanups)
        f.initial_gate = 'final'
        f.setUp()
        self.cli, self.root, self.round, self.record = f.factory, f.root, f.round, f.record
        self.body = f.delivery / 'instructions.md'
        self.body.write_text('Report the missing implementation input.\n')
        prepared = self.cli('dispatch', 'prepare', self.round, 'author', '--assignment', 'counts',
                            '--writer', 'counter', '--attempt', '1', '--body', self.body)
        self.dispatch = prepared['dispatch']
        self.outcome = Path(prepared['outcome'])
        self.reserve = ('dispatch', 'reserve', self.dispatch, '--digest', prepared['sha256'])
        self.submit = ('assignment', 'block', self.dispatch, '--body', self.body)
        if activate:
            self.launch = self.cli(*self.reserve)
            self.actor = dict(authority(self.launch), SOFTWARE_FACTORY_COMPONENT='worker',
                              SOFTWARE_FACTORY_ASSIGNMENT_ID='counts', SOFTWARE_FACTORY_WORKER_NAME='counter')
            with patch.dict(os.environ, self.actor):
                self.cli('execution', 'activate', self.dispatch)

    def interrupt_after_link(self, destination, *args):
        # Terminate the real CLI after the atomic publication but before it can
        # report success, leaving its actual originals for the next process.
        script = '''
import os, runpy, sys
_, destination, *sys.argv = sys.argv
sys.path.insert(0, os.path.dirname(sys.argv[0]))
link = os.link
def interrupt(src, dst, **kwargs):
    link(src, dst, **kwargs)
    if str(dst) == destination:
        os._exit(77)
os.link = interrupt
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        proc = subprocess.run([sys.executable, '-c', script, destination, cli.FACTORY,
                               '--root', self.root, *args], cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 77, proc.stdout + proc.stderr)
