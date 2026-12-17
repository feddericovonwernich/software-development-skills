"""Does a launch claim belong to its dispatch? (ADR-013)

Assignment's `check_launch_claim` answers it for every reader and every claim. The
dispatch reader checked the claim's dispatch, outcome, assignment and writer name; the
execution reader checked only that the claim was a mapping, so a legacy claim (no execution
id) naming another writer counted as a legacy launch of this dispatch.
"""
import json
from pathlib import Path
import sys
import unittest

from support import rounds
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.assignment import check_launch_claim, launch_identity


class LaunchClaimDecisionTest(unittest.TestCase):
    initial_gate = 'architecture'
    setUp = rounds.RoundFixture.setUp
    factory = rounds.RoundFixture.factory

    def test_a_legacy_claim_for_another_writer_is_uncertain(self):
        body = self.root / 'instructions.md'
        body.write_text('Implement AC1.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'author-1',
                                '--attempt', '1', '--writer', 'implementer', '--body', body)
        dispatch = prepared['dispatch']
        claim = Path(dispatch + '.launch.json')
        identity = dict(dispatch=dispatch, outcome=prepared['outcome'], assignment='author-1', name='implementer')
        claim.write_text(json.dumps(identity))
        self.assertEqual(self.factory('execution', 'inspect', dispatch)['state'], 'legacy')
        for changed in ({'name': 'other'}, {'outcome': str(self.root / 'other.md')}, {'assignment': 'author-2'}):
            with self.subTest(changed=changed):
                claim.write_text(json.dumps({**identity, **changed}))
                launch = self.factory('execution', 'inspect', dispatch)
                self.assertEqual(launch['state'], 'uncertain')
                self.assertIn('Launch identity differs from the dispatch', launch['reason'])


class LaunchClaimRuleTest(unittest.TestCase):
    def test_both_readers_ask_one_check(self):
        item = dict(dispatch='/d.md', outcome='/o.md', assignment='a1', writer='w1')
        claim = dict(dispatch='/d.md', outcome='/o.md', assignment='a1', name='w1')
        check_launch_claim(claim, launch_identity('/d.md', item))
        check_launch_claim(claim, launch_identity('/d.md', {**item, 'orchestrator': 'w1'}), ticket=True)
