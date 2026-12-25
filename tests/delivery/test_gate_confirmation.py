"""The GateRound model decides an owner's confirmation that a historical reviewer is inactive."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import FailureCase


class InactivityTest(FailureCase):
    def test_approval_rules(self):
        decision = {key: key for key in gate.APPROVAL_FIELDS}
        self.assertEqual(gate.approval_state({**decision, 'extra': 1}), decision)
        lost = {k: v for k, v in decision.items() if k != 'settlement_digest'}
        self.assertEqual(gate.approval_state(lost), {**decision, 'settlement_digest': None})
        gate.check_request_key('a' * 64)
        for key in ('x', None):
            self.refuses('review_invalid', gate.check_request_key, key)
        gate.check_request({'binding': 'b', 'session': 's'}, 'b')
        gate.check_request({'binding': 'b', 'session': 's'}, 'b', 's')
        self.refuses('review_stale', gate.check_request, {'binding': 'b', 'session': 's'}, 'b', 'other')
        self.refuses('review_stale', gate.check_request, {'binding': 'b', 'session': 's'}, 'c')
        opened = {'factory_run': 'f', 'planning_root': '/root'}
        gate.check_decider(opened, {'factory_run': 'f'}, '/root')
        self.refuses('review_invalid', gate.check_decider, opened, {'factory_run': 'g'}, '/root')
        self.refuses('review_invalid', gate.check_decider, opened, {'factory_run': 'f'}, '/other')
        self.refuses('review_held', gate.check_inactivity_eligible, {'action': 'replace'})


if __name__ == '__main__':
    unittest.main()
