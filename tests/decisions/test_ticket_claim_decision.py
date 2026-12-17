"""Which launch claim does a ticket owner hold? (ADR-013)

One claim, built by TicketDelivery's `ticket_claim`: its dispatch identity, attempt and
feedback, its owner and the dispatch digest. Submission, blocking, continuity and
reconciliation all expect exactly it. `block-ticket` once left feedback out, so it accepted
a claim that named another feedback ledger while submission refused it.
"""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from support import closure
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.ticket import launch_claim, ticket_claim


class TicketClaimDecisionTest(unittest.TestCase):
    def setUp(self):
        f = self.fixture = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        _, _, self.dispatch, _, self.outcome, _, _ = f.blocked_factory()
        self.body = f.root / 'handoff.md'
        self.body.write_text('Verified summary counts, including zero. No publication requested.\n')
        self.actor = dict(COMPONENT='ticket_orchestrator', RUN_ID='run-2', TICKET_ID='DEM-T-001',
                          DELIVERY_RECORD=str(f.record), WORKER_NAME='original', ASSIGNMENT_ID='ticket-1', ATTEMPT='1')

    def test_submission_and_blocking_refuse_a_claim_for_other_feedback(self):
        f = self.fixture
        claim = Path(str(self.dispatch) + '.launch.json')
        claim.write_text(json.dumps({**json.loads(claim.read_bytes()), 'feedback': str(f.root / 'other-feedback.md')}))
        env = {'SOFTWARE_FACTORY_' + key: value for key, value in self.actor.items()}
        with patch.dict(os.environ, env):
            f.factory('assignment', 'submit-ticket', f.record, '--body', self.body, status=1,
                      violation='launch_claim_invalid')
        f.factory(*f.block, status=1, violation='launch_claim_invalid')
        self.assertFalse(self.outcome.exists())


class TicketClaimRuleTest(unittest.TestCase):
    def test_the_claim_carries_feedback(self):
        ticket = dict(dispatch='/d.md', record='/r.json', outcome='/o.md', assignment='ticket-1', attempt=1,
                      feedback='/f.md', orchestrator='o')
        expected = ticket_claim(ticket, 'o', 'a' * 64)
        self.assertEqual(expected['feedback'], '/f.md')
        legacy = {k: expected[k] for k in ('dispatch', 'record', 'outcome', 'name')}
        self.assertFalse(launch_claim(legacy, expected))
        self.assertTrue(launch_claim({**legacy, 'feedback': '/other.md'}, expected))
