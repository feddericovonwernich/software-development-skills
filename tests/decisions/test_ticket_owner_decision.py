"""Is this process the ticket's owner? (ADR-014)

TicketDelivery's `require_owner_process` answers it for the brief and for submission: the
ticket orchestrator launched under the owner's name for the ticket's assignment, the owner's
attempt and the ticket's dispatch. `run brief` once ignored SOFTWARE_FACTORY_DISPATCH, so a
process launched for another dispatch could write the brief it could not submit.
"""
import os
from unittest import TestCase
from unittest.mock import patch

from support import closure


class TicketOwnerDecisionTest(TestCase):
    def setUp(self):
        f = self.fixture = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        _, _, self.dispatch, _, self.outcome, _, _ = f.blocked_factory()
        self.body = f.root / 'judgments.md'
        self.body.write_text('The empty summary shows zero.\n')
        self.actor = dict(COMPONENT='ticket_orchestrator', RUN_ID='run-2', TICKET_ID='DEM-T-001',
                          DELIVERY_RECORD=str(f.record), WORKER_NAME='original', ASSIGNMENT_ID='ticket-1', ATTEMPT='1')

    def run_as(self, dispatch, *args, **expected):
        env = {'SOFTWARE_FACTORY_' + key: value for key, value in {**self.actor, 'DISPATCH': str(dispatch)}.items()}
        with patch.dict(os.environ, env):
            return self.fixture.factory(*args, **expected)

    def test_a_process_for_another_dispatch_owns_neither_brief_nor_submission(self):
        f = self.fixture
        other = self.dispatch.with_name('ticket-dispatch-09.md')
        refused = dict(status=1, violation='dispatch_identity')
        brief = ('run', 'brief', f.record, '--body', self.body)
        self.run_as(other, *brief, **refused)
        self.run_as(other, 'assignment', 'submit-ticket', f.record, '--body', self.body, **refused)
        self.assertFalse(self.outcome.exists())
        self.run_as(self.dispatch, *brief)
