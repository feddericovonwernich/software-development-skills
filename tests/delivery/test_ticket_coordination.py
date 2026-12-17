"""TicketDelivery's coordination history rules (delivery/ticket/model/coordination.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class CoordinationTest(unittest.TestCase):
    def test_history_events(self):
        name = f'00000001-{DIGEST}.json'
        self.assertEqual(model.check_coordination_names([name]), [name])
        refuses(self, 'invalid_archive', model.check_coordination_names, [f'00000002-{DIGEST}.json'])
        event = dict(schema=model.COORDINATION_SCHEMA, run='r', action='journal pin', planning_root='/p',
                     files=[dict(path='/f', sha256=DIGEST)])
        self.assertIs(model.check_coordination_event(event, 'r'), event)
        refuses(self, 'invalid_archive', model.check_coordination_event, dict(event, planning_root='p'), 'r')
        refuses(self, 'invalid_archive', model.check_coordination_event, event, 'other')

    def test_history_readers(self):
        model.require_coordinator({})
        model.require_coordinator(dict(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator'))
        refuses(self, 'dispatch_identity', model.require_coordinator, dict(SOFTWARE_FACTORY_WORKER_NAME='w'))


if __name__ == '__main__':
    unittest.main()
