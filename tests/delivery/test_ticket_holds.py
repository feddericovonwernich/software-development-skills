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
        for effect in ('a\nb', 'a\rb', ' ', None):
            refuses(self, 'invalid_effect', model.hold_effects, [effect])
        refuses(self, 'duplicate_effect', model.hold_effects, ['a', 'a '])

    def test_ledger_and_projection(self):
        model.validate_hold_events([self.RECORD, self.RESOLVE])
        model.validate_hold_events([self.RECORD, self.RESOLVE, dict(self.RESOLVE, sequence=3, replaces=2)])
        for wrong in (dict(attempt='a/b'), dict(sequence=2), dict(effects='push'), dict(effects=[]), dict(effects=[1]),
                      dict(effects=[' ']), dict(effects=['a', 'a'])):
            with self.subTest(record=wrong):
                refuses(self, 'hold_invalid', model.validate_hold_events, [dict(self.RECORD, **wrong)])
        refuses(self, 'hold_invalid', model.validate_hold_events, [self.RECORD, dict(self.RECORD, sequence=2)])
        for wrong in (dict(attempt='replay-2'), dict(action='drop'), dict(replaces=1), dict(authorized='yes'), dict(evidence=None), dict(sha256='a')):
            with self.subTest(resolution=wrong):
                refuses(self, 'hold_invalid', model.validate_hold_events, [self.RECORD, dict(self.RESOLVE, **wrong)])
        self.assertEqual(model.project_holds([self.RECORD, self.RESOLVE], lambda event: True),
                         [dict(attempt='replay-1', effects=['push'], state='resolved')])
        self.assertEqual(model.project_holds([self.RECORD, self.RESOLVE], lambda event: False)[0]['state'], 'unknown')
        self.assertTrue(model.effects_unknown([dict(state='unknown')]))

    def test_resolution_cites_independent_evidence(self):
        self.assertEqual(model.hold_evidence_path('round/evidence/x.log', DIGEST), 'round/evidence/x.log')
        for path, digest in (('evidence/x.log', 'A' * 64), ('evidence/x.log', None), (None, DIGEST)):
            refuses(self, 'invalid_digest', model.hold_evidence_path, path, digest)
        for path in ('', '/evidence/x', 'evidence//x', 'holds/evidence/x', 'x.log', './evidence/x', 'evidence/../x', '.'):
            with self.subTest(path=path):
                refuses(self, 'invalid_path', model.hold_evidence_path, path, DIGEST)

    def test_records_and_resolutions(self):
        refuses(self, 'attempt_used', model.require_new_hold, [self.RECORD], 'replay-1')
        model.require_new_hold([self.RECORD], 'replay-2')
        refuses(self, 'authorization_required', model.require_hold_authorization, False)
        holds = {'replay-1': dict(state='unknown', effects=['push'])}
        other = [dict(self.RECORD, sequence=3, attempt='replay-2'), dict(self.RESOLVE, sequence=4, attempt='replay-2')]
        for events, previous in (([self.RECORD, *other], None), ([self.RECORD, self.RESOLVE, *other], 2)):
            self.assertEqual(model.hold_resolution(holds, events, 'replay-1'), (holds['replay-1'], previous))
        for settled in ({}, {'replay-1': dict(state='resolved', effects=['push'])}):
            refuses(self, 'hold_not_open', model.hold_resolution, settled, [], 'replay-1')


if __name__ == '__main__':
    unittest.main()
