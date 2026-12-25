"""What a withdrawal or a changed intake does to a launch and to a decision that are under way (ADR-045)."""
from contextlib import contextmanager
import fcntl
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.execution import authority
from support.run_layout import RunLayoutFixture
from support.permissions import PermissionsFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _ledger, _permissions, assignment, dispatch, execution
from factorylib.core import Failure


class LaunchFenceTest(PermissionsFixture):
    def prepare(self):
        self.prepared_ticket = self.start()
        self.pinned = self.cli(*self.pin)
        self.reserve = ('assignment', 'reserve-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                        '--digest', self.prepared_ticket['sha256'])
        self.intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'

    def launch_here(self):
        """Reserve the launch in this process."""
        return assignment.reserve_ticket(SimpleNamespace(root=self.root, factory_run=str(self.factory), run=self.run_id,
                                                         ticket=self.ticket, attempt=1, digest=self.prepared_ticket['sha256'],
                                                         worktree=None, launch=True))

    def test_no_withdrawal_can_enter_between_the_answer_and_the_launch(self):
        ledger = self.root / '.git/software-factory/v1/permissions/demo'
        held, reserve = [], execution.reserve

        def reserving(*args):
            fd = os.open(ledger, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held.append(True)
            finally:
                os.close(fd)
            return reserve(*args)
        with patch.object(execution, 'reserve', reserving):
            self.launch_here()
        self.assertEqual(held, [True])

    def test_an_intake_withdrawn_or_changed_since_the_preparation_stops_the_launch_until_it_is_confirmed(self):
        original = self.intake.read_text()
        for take_back in (self.withdraw_intake, lambda: self.intake.write_text(original + '\nMore scope.\n')):
            take_back()
            with self.assertRaises(Failure) as caught:
                self.launch_here()
            self.assertEqual(caught.exception.code, 'permission_required')
            self.assertIn('intake confirm-request demo DEM-R-001', str(caught.exception))
            self.assertFalse(os.path.lexists(self.pinned['dispatch'] + '.launch.json'))
            self.confirm()
        self.launch_here()  # The same dispatch goes on, from the corrected text.

    def test_a_confirmation_taken_back_while_the_launch_is_prepared_stops_it(self):
        held = _ledger.held

        @contextmanager
        def meanwhile(*args, **kwargs):
            with patch.object(_ledger, 'held', held):
                self.withdraw_intake()
            with held(*args, **kwargs) as folder:
                yield folder
        with patch.object(_ledger, 'held', meanwhile), self.assertRaises(Failure) as caught:
            self.launch_here()
        self.assertEqual(caught.exception.code, 'permission_required')
        self.assertFalse(os.path.lexists(self.pinned['dispatch'] + '.launch.json'))

    def test_a_launch_waits_only_so_long_for_another_command(self):
        fd = os.open(self.root / '.git/software-factory/v1/permissions/demo', os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with patch.object(_ledger, 'WAIT', 0), self.assertRaises(Failure) as caught:
            self.launch_here()
        self.assertEqual(caught.exception.code, 'busy')
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.launch_here()

    def test_a_withdrawal_after_the_preparation_stops_the_launch_until_a_new_grant(self):
        self.withdraw('next-ticket', ticket=self.ticket)
        self.cli(*self.reserve, status=1, violation='permission_required')
        self.grant('next-ticket', tickets=[self.ticket])
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            launch = self.cli(*self.reserve)
        RunLayoutFixture.layout(self, 'pin', self.run_id, self.ticket, self.worktree, '--factory-run', self.factory)
        record, owner = launch['record'], launch['dispatch']
        retire = ('execution', 'retire', owner, '--execution-id', launch['execution_id'], '--generation', '1',
                  '--authorized', '--writer-inactive', '--reason', 'The owner exited before the worker started')
        with patch.object(self, 'root', self.worktree):
            with patch.dict(os.environ, authority(launch)):
                self.cli('execution', 'activate', owner)
                self.cli('run', 'init', self.run_id, self.ticket, '--record', record, '--owner', self.orchestrator)
                self.cli('run', 'route', record, '--mode', 'light', '--predecessor', 'present',
                         '--replay-required', '--reason', 'Replay owner')
                ledger = self.cli('round', 'create', record, 'final', '1', '--mode', 'light',
                                  '--binding', 'a' * 64, '--decision', 'Count the runs')
                prepared = self.cli('dispatch', 'prepare', ledger['round'], 'author', '--assignment', 'counts',
                                    '--attempt', '1', '--body', self.body)
                self.cli(*retire, status=1, violation='execution_stale')
            self.cli(*retire)
            worker = prepared['dispatch']
            with patch.dict(os.environ, authority(launch)):
                self.cli('continuity', 'worker', worker, status=1, violation='execution_stale')
            self.cli('assignment', 'submit-ticket', record, '--body', self.body, status=1, violation='execution_stale')
            with self.assertRaises(Failure) as refused:
                dispatch.inspect(SimpleNamespace(root=self.worktree, dispatch=worker, reserve=True,
                                                 digest=prepared['sha256'], review_token=None))
            self.assertEqual(refused.exception.code, 'execution_stale')
            self.assertFalse(os.path.lexists(worker + '.launch.json'))
            # The current scheduler may still settle an unlaunched assignment of the retired owner.
            self.cli('dispatch', 'settle', worker, '--authorized', '--never-launched', '--reason', 'Owner retired')
        self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--reason', 'Start',
                 '--to', 'In Progress', '--preflight', status=1, violation='execution_stale')

    def test_the_launch_needs_the_intake_that_the_dispatch_names(self):
        note = self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
        original = note.read_bytes()
        self.intake.with_name('DEM-R-002-other.md').write_text(self.intake.read_text().replace('DEM-R-001', 'DEM-R-002'))
        self.confirm('DEM-R-002')
        note.write_bytes(original.replace(b'DEM-R-001-run-summary', b'DEM-R-002-other'))
        self.git('add', 'obsidian-vault')
        self.git('commit', '-qm', 'Another intake')
        self.cli(*self.reserve, status=1, violation='intake_changed')
        note.write_bytes(original)
        self.git('commit', '-qam', 'The link again')
        self.grant('next-ticket')  # For any confirmed intake, so that only the dispatch tells the two apart.
        pinned = _permissions.pinned

        def meanwhile(*args):
            """The link changes just before the permission reads it, and nobody sees the other intake but the answer itself."""
            note.write_bytes(original.replace(b'DEM-R-001-run-summary', b'DEM-R-002-other'))
            try:
                return pinned(*args)
            finally:
                note.write_bytes(original)
        with patch.object(_permissions, 'pinned', meanwhile), self.assertRaises(Failure) as caught:
            self.launch_here()
        self.assertEqual(caught.exception.code, 'intake_changed')
        self.assertFalse(os.path.lexists(self.pinned['dispatch'] + '.launch.json'))
        self.cli(*self.reserve)


if __name__ == '__main__':
    unittest.main()
