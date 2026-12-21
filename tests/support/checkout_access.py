"""Delivery checkouts and the access their dispatches grant."""
import unittest

from support import rounds
from support import run_layout as layout


class CheckoutAccessFixture(unittest.TestCase):
    git = layout.RunLayoutFixture.git

    paths = layout.RunLayoutFixture.layout

    cli = rounds.RoundFixture.factory

    def setUp(self):
        layout.RunLayoutFixture.setUp(self)
        self.root = self.worktree
        self.record = self.factory.parent / layout.TICKET / 'delivery.json'
        self.env = {'SOFTWARE_FACTORY_COMPONENT': 'ticket_orchestrator',
                    'SOFTWARE_FACTORY_DELIVERY_RECORD': str(self.record),
                    'SOFTWARE_FACTORY_RUN_ID': self.run_id, 'SOFTWARE_FACTORY_TICKET_ID': layout.TICKET,
                    'SOFTWARE_FACTORY_ASSIGNMENT_ID': 'ticket-1', 'SOFTWARE_FACTORY_WORKER_NAME': 'worker-1',
                    'SOFTWARE_FACTORY_ATTEMPT': '1'}
