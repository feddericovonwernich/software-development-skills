"""How does the factory name the sessions it starts? (ADR-044)

Assignment's naming decides every name: the coordinator's, each ticket owner's and each worker's. Before, models chose
them, so two factories named the same seats differently and the Herdr name carried a hash to stay unique.
"""
import re
import sys
import unittest

from support import rounds
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.assignment import (coordinator_label, coordinator_name, factory_writer, owner_name,
                                            session_name)
from factorylib.delivery.assignment.model.naming import LANE_WORDS, LIMIT, decision_word
from factorylib.delivery.assignment.model.vocabulary import LANES

HERDR = re.compile(r'[a-z][a-z0-9_-]{0,31}')


class SessionNameDecisionTest(unittest.TestCase):
    def test_every_lane_and_decision_has_a_herdr_name(self):
        self.assertEqual(set(LANE_WORDS), set(LANES))
        # A four-digit ticket, slice 99 and a lane's tenth session still fit with the project key shortened.
        for gate in ('architecture', 'tests', 'code', 'documentation', 'final'):
            for scope in ('ticket', 'cumulative', 'slice-99'):
                for lane in LANES:
                    used = [(gate, scope, lane, f'used-{n}') for n in range(9)]
                    name = session_name('DEMO-T-9999', gate, scope, lane, used)
                    self.assertRegex(name, HERDR, (gate, scope, lane))
                    self.assertTrue(name.endswith('-10'), name)
        with self.assertRaises(Failure) as refused:
            decision_word('code', 'slice-1')
        self.assertEqual(refused.exception.code, 'invalid_route')
        with self.assertRaises(Failure) as refused:
            session_name('DEM-T-001', 'code', 'ticket', 'reviewer', [])
        self.assertEqual(refused.exception.code, 'invalid_role')

    def test_a_name_says_which_ticket_decision_and_lane_it_serves(self):
        names = {('architecture', 'ticket', 'author'): 'dem-t-002-arch-author-1',
                 ('tests', 'plan', 'contextual-a'): 'dem-t-002-plan-a-1',
                 ('tests', 'slice-01', 'fixer'): 'dem-t-002-tests-s01-fixer-1',
                 ('code', 'slice-01', 'fresh-b'): 'dem-t-002-code-s01-b-1',
                 ('code', 'cumulative', 'verifier'): 'dem-t-002-code-all-verifier-1',
                 ('documentation', 'ticket', 'author'): 'dem-t-002-docs-author-1',
                 ('final', 'ticket', 'independent'): 'dem-t-002-final-review-1'}
        for (gate, scope, lane), name in names.items():
            self.assertEqual(session_name('DEM-T-002', gate, scope, lane, []), name)
        self.assertEqual(owner_name('DEM-T-002', 3), 'dem-t-002-owner-3')
        self.assertEqual((coordinator_name('DEM'), factory_writer('DEM-T-002')), ('dem-factory', 'dem-factory'))
        self.assertEqual((coordinator_label('DEM'), coordinator_label(None)), ('Software Factory - DEM', 'Software Factory'))
        with self.assertRaises(Failure) as refused:
            owner_name('dem-t-002', 1)
        self.assertEqual(refused.exception.code, 'dispatch_identity')

    def test_each_new_session_takes_the_next_number_and_a_continuation_keeps_its_name(self):
        writers = [('code', 'slice-01', 'contextual-a', 'dem-t-001-code-s01-a-1'),
                   ('code', 'slice-01', 'fresh-b', 'dem-t-001-code-s01-b-1'),
                   ('code', 'slice-02', 'contextual-a', 'dem-t-001-code-s02-a-1')]
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'contextual-a', writers), 'dem-t-001-code-s01-a-2')
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'contextual-a', writers,
                                      original='dem-t-001-code-s01-a-1'), 'dem-t-001-code-s01-a-1')
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'author', writers), 'dem-t-001-code-s01-author-1')
        # A name an earlier record already holds, under another decision, is skipped rather than shared.
        writers.append(('tests', 'slice-01', 'author', 'dem-t-001-code-s01-author-1'))
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'author', writers), 'dem-t-001-code-s01-author-2')

    def test_a_long_project_key_is_shortened_and_a_name_that_cannot_fit_is_refused(self):
        name = session_name('ABCDEFGHIJ-T-002', 'tests', 'slice-01', 'verifier', [])
        self.assertEqual(name, 'abcde-t-002-tests-s01-verifier-1')
        self.assertEqual(len(name), LIMIT)
        self.assertEqual(coordinator_name('A' * 40), 'a' * (LIMIT - len('-factory')) + '-factory')
        with self.assertRaises(Failure) as refused:
            session_name('DEM-T-999999', 'documentation', 'slice-999999', 'verifier', [])
        self.assertEqual(refused.exception.code, 'name_unavailable')


class PreparedNameTest(rounds.RoundFixture):
    """dispatch prepare names the session it prepares, and refuses a caller's name. A replay keeps the name its
    published dispatch holds (tests/delivery/test_round.py)."""
    initial_gate = 'architecture'

    def prepare(self, role, assignment, attempt):
        body = self.root / f'{assignment}-{attempt}.md'
        body.write_text('Implement AC1.\n')
        return self.factory('dispatch', 'prepare', self.round, role, '--assignment', assignment,
                            '--attempt', str(attempt), '--body', body)

    def test_prepare_names_each_session_from_the_lane_and_its_sessions(self):
        first = self.prepare('author', 'author-1', 1)
        self.assertEqual(first['writer'], 'dem-t-001-arch-author-1')
        self.assertEqual(self.prepare('author', 'author-2', 2)['writer'], 'dem-t-001-arch-author-2')
        self.assertEqual(self.prepare('fixer', 'fixer-1', 1)['writer'], 'dem-t-001-arch-fixer-1')
        self.factory('dispatch', 'prepare', self.round, 'verifier', '--assignment', 'verifier-1', '--attempt', '1',
                     '--writer', 'chosen', '--body', self.root / 'author-1-1.md', status=2, violation='usage')


if __name__ == '__main__':
    unittest.main()
