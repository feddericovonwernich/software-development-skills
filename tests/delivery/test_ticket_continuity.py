"""TicketDelivery's continuity rules (delivery/ticket/model/continuity.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import SETTLED

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class ContinuityTest(unittest.TestCase):
    def test_delivery_state(self):
        state = model.delivery_state
        self.assertEqual(state([1], set(), 'idle', [], SETTLED), 'blocked')
        self.assertEqual(state([], {'effect_unknown'}, 'idle', [], SETTLED), 'blocked')
        self.assertEqual(state([], set(), 'blocked', [dict(state='working')], SETTLED), 'blocked')
        self.assertEqual(state([], set(), 'idle', [dict(state='blocked')], SETTLED), 'blocked')
        self.assertEqual(state([], {'other'}, 'idle', [], SETTLED), 'unknown')
        self.assertEqual(state([], set(), 'idle', [dict(state='unknown', action='a')], SETTLED), 'unknown')
        self.assertEqual(state([], {'outcome_missing'}, 'idle', [dict(state='x', action='a')], SETTLED), 'attention')
        self.assertEqual(state([], set(), 'idle', [dict(state='working')], SETTLED), 'waiting')
        self.assertEqual(state([], set(), 'working', [], SETTLED), 'working')
        self.assertEqual(state([], set(), 'idle', [], SETTLED), 'idle')
        self.assertEqual(state([], set(), 'missing', [], SETTLED), 'missing')
        self.assertTrue(model.offers_wakes('attention', 'idle', [dict(state='settled')], SETTLED))
        self.assertFalse(model.offers_wakes('attention', 'idle', [dict(state='missing')], SETTLED))
        for shown, coordinator in (('attention', 'working'), ('idle', 'idle')):
            self.assertFalse(model.offers_wakes(shown, coordinator, [], SETTLED))

    def test_ticket_state(self):
        self.assertEqual(model.ticket_handoff_state(dict(outcome_sha256='o'), 'COMPLETE'), ('done', None))
        self.assertEqual(model.ticket_handoff_state(dict(outcome_sha256='o'), 'BLOCKED'), ('blocked', None))
        self.assertEqual(model.ticket_handoff_state(None, 'COMPLETE'), ('handoff_ready', 'inspect_ticket_handoff'))
        self.assertEqual(model.ticket_state('waiting', 'idle', SETTLED), ('waiting', None))
        self.assertEqual(model.ticket_state('idle', 'working', SETTLED), ('working', None))
        self.assertEqual(model.ticket_state('idle', 'missing', SETTLED), ('interrupted', 'reconcile_same_pin'))
        self.assertEqual(model.ticket_state('idle', 'idle', SETTLED), ('idle', 'reconcile_same_pin'))
        self.assertEqual(model.ticket_state('attention', 'other', SETTLED), ('unknown', None))


if __name__ == '__main__':
    unittest.main()
