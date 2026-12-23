"""What a withdrawal or a changed intake does to a launch and to a decision that are under way (ADR-045)."""
import fcntl
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.permissions import PermissionsFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import assignment, execution


class LaunchFenceTest(PermissionsFixture):
    def prepare(self):
        self.prepared_ticket = self.start()
        self.pinned = self.cli(*self.pin)
        self.reserve = ('assignment', 'reserve-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                        '--digest', self.prepared_ticket['sha256'])
        self.intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'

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
            assignment.reserve_ticket(SimpleNamespace(root=self.root, factory_run=str(self.factory), run=self.run_id, ticket=self.ticket,
                                                      attempt=1, digest=self.prepared_ticket['sha256'], worktree=None, launch=True))
        self.assertEqual(held, [True])

    def test_a_withdrawal_after_the_preparation_stops_the_launch_until_a_new_grant(self):
        self.withdraw('next-ticket', ticket=self.ticket)
        self.cli(*self.reserve, status=1, violation='permission_required')
        self.grant('next-ticket', tickets=[self.ticket])
        self.cli(*self.reserve)

    def test_the_launch_needs_the_intake_text_that_the_dispatch_names(self):
        original = self.intake.read_text()
        self.intake.write_text(original + '\nMore scope.\n')
        self.cli(*self.reserve, status=1, violation='intake_changed')
        self.intake.write_text(original)
        self.cli(*self.reserve)


if __name__ == '__main__':
    unittest.main()
