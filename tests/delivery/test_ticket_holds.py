"""TicketDelivery's hold rules (delivery/ticket/model/holds.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class HoldTest(unittest.TestCase):
    RECORD = dict(sequence=1, action='record', attempt='replay-1', effects=['push'])
    RESOLVE = dict(sequence=2, action='resolve', attempt='replay-1', replaces=None, authorized=True,
                   evidence='evidence/x.log', sha256=DIGEST)

    def test_effects_are_unique_single_lines(self):
        self.assertEqual(model.hold_effects([' push ']), ['push'])
        refuses(self, 'invalid_effect', model.hold_effects, ['a\nb'])
        refuses(self, 'duplicate_effect', model.hold_effects, ['a', 'a '])

    def test_ledger_and_projection(self):
        model.validate_hold_events([self.RECORD, self.RESOLVE])
        refuses(self, 'hold_invalid', model.validate_hold_events, [self.RECORD, dict(self.RECORD, sequence=2)])
        refuses(self, 'hold_invalid', model.validate_hold_events, [dict(self.RESOLVE, sequence=1)])
        self.assertEqual(model.project_holds([self.RECORD, self.RESOLVE], lambda event: True),
                         [dict(attempt='replay-1', effects=['push'], state='resolved')])
        self.assertEqual(model.project_holds([self.RECORD, self.RESOLVE], lambda event: False)[0]['state'], 'unknown')
        self.assertTrue(model.effects_unknown([dict(state='unknown')]))

    def test_resolution_cites_independent_evidence(self):
        self.assertEqual(model.hold_evidence_path('round/evidence/x.log', DIGEST), 'round/evidence/x.log')
        refuses(self, 'invalid_digest', model.hold_evidence_path, 'evidence/x.log', 'A' * 64)
        for path in ('/evidence/x', 'evidence//x', 'holds/evidence/x', 'x.log', './evidence/x', 'evidence/../x', '.'):
            with self.subTest(path=path):
                refuses(self, 'invalid_path', model.hold_evidence_path, path, DIGEST)

    def test_records_and_resolutions(self):
        refuses(self, 'attempt_used', model.require_new_hold, [self.RECORD], 'replay-1')
        model.require_new_hold([self.RECORD], 'replay-2')
        refuses(self, 'authorization_required', model.require_hold_authorization, False)
        holds = {'replay-1': dict(state='unknown', effects=['push'])}
        self.assertEqual(model.hold_resolution(holds, [self.RECORD, self.RESOLVE], 'replay-1')[1], 2)
        refuses(self, 'hold_not_open', model.hold_resolution, {}, [], 'replay-1')


if __name__ == '__main__':
    unittest.main()
