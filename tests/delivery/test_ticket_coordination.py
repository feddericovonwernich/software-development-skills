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
        for wrong in (f'00000002-{DIGEST}.json', '00000001-draft.json'):
            refuses(self, 'invalid_archive', model.check_coordination_names, [wrong])
        event = dict(schema=model.COORDINATION_SCHEMA, run='r', action='journal pin', planning_root='/p',
                     files=[dict(path='/f', sha256=DIGEST)])
        self.assertIs(model.check_coordination_event(event, 'r'), event)
        file, = event['files']
        for wrong in (None, dict(event, schema='other'), dict(event, run='other'), dict(event, action=None), dict(event, planning_root=None),
                      dict(event, planning_root='p'), dict(event, files=None), dict(event, files=[file, None]),
                      *(dict(event, files=[file, dict(file, **change)])
                        for change in (dict(path=None), dict(path='f'), dict(sha256=None), dict(sha256='a')))):
            with self.subTest(event=wrong):
                refuses(self, 'invalid_archive', model.check_coordination_event, wrong, 'r')

    def test_history_readers(self):
        model.require_coordinator({})
        model.require_coordinator(dict(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator'))
        for worker in (dict(COMPONENT='ticket_orchestrator'), dict(WORKER_NAME='w'), dict(DELIVERY_RECORD='/rec')):
            refuses(self, 'dispatch_identity', model.require_coordinator, {f'SOFTWARE_FACTORY_{name}': value for name, value in worker.items()})


if __name__ == '__main__':
    unittest.main()
