"""Finishing a BLOCKED handoff an interruption left linked asks nothing that has changed since (ADR-036).

Admission asks whether the ticket may block only before the handoff is linked. Once its owner linked it, the
owner may not resume, publish another report or register a round, so a replay must finish the immutable report
as it was admitted: an effect hold resolved since then must not make it unfinishable (review of #179).
"""
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from guards.rules.tests import process_policy
from support.cli import FACTORY
from support.handoff import digest
from support.reset import ResetFixture

UNLINKED = '''
from pathlib import Path
import runpy, sys
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def interrupt(event, args):
    if event in ('os.rename', 'os.replace') and 'ticket-run' in str(args[1]):
        raise OSError('report link interrupted')
sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''
INTERRUPT = '''
from pathlib import Path
import runpy, sys
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def interrupt(event, args):
    if event == 'os.link' and Path(args[1]).name.startswith('outcome-'):
        raise OSError('outcome publication interrupted')
sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''


class BlockedReplayTest(ResetFixture):
    handoff = False

    @process_policy.real_processes('crash-injection')
    def test_a_resolved_hold_does_not_reopen_admission_of_a_linked_handoff(self):
        self.interrupted(INTERRUPT, 'outcome publication interrupted')

    @process_policy.real_processes('crash-injection')
    def test_a_resolved_hold_does_not_reopen_admission_of_an_unlinked_handoff(self):
        brief = self.directory / 'ticket-run.md'
        before = brief.read_bytes()
        self.interrupted(UNLINKED, 'report link interrupted', lambda: self.assertEqual(brief.read_bytes(), before))

    def interrupted(self, script, message, check=lambda: None):
        # The exhausted objective blocks without a named decision only while an effect is unknown (ADR-005).
        self.delivery('hold', 'record', self.record, 'unknown-submit', '--effect', 'demo')
        self.transition('Blocked')
        block = ('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body)
        result = subprocess.run([sys.executable, '-c', script, FACTORY, '--root', self.worktree, *block],
                                text=True, capture_output=True, timeout=30, cwd=self.worktree, env=dict(os.environ))
        self.assertIn(message, result.stdout, result.stderr)
        check()
        report = self.directory / 'final-verification-report.md'
        linked = report.read_bytes()
        evidence = self.objective()['attempts'][0]['evidence'][0]
        self.delivery('hold', 'resolve', self.record, 'unknown-submit', '--authorized',
                      '--evidence', evidence['path'], '--sha256', evidence['sha256'])
        # A new handoff would now need its decision; the linked one finishes as it was admitted.
        handoff = self.delivery(*block)
        self.assertEqual((Path(handoff['report']), handoff['report_sha256']), (report, digest(report)))
        self.assertEqual(report.read_bytes(), linked)
        self.assertTrue(Path(handoff['outcome']).is_file())
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)
