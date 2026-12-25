"""Artifact publication.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest
from factorylib.delivery import assignment as model


class PublicationTest(ModelTest):
    def test_select_the_one_assignment(self):
        ledger = [{'assignment': 'a1', 'role': 'author', 'attempt': 1, 'writer': 'w1'},
                  {'assignment': 'a2', 'role': 'author', 'attempt': 2, 'writer': 'w1'}, 'junk']
        self.assertEqual(model.select_assignment(ledger, role='author', attempt=2)['assignment'], 'a2')
        with self.refused('assignment_missing'):
            model.select_assignment(ledger, role='author')
        for changed in ({'role': 'planner'}, {'attempt': None}, {'writer': None}):
            with self.subTest(changed=changed), self.refused('invalid_assignment'):
                model.select_assignment([{**ledger[0], **changed}])

    def test_dispatch_identity_matches_the_ledger_and_round(self):
        item = {'assignment': 'a1', 'role': 'author', 'attempt': 1, 'writer': 'w1', 'prerequisite': 'p'}
        pinned = {'record': 'r', 'run': 'u', 'ticket': 't', 'gate': 'code', 'scope': 'ticket', 'round': 1, 'outcome': '/o'}
        round_fields = {'decision': 'd', 'binding': SHA, 'mode': 'full'}
        dispatch = {**pinned, **round_fields, 'role': 'author', 'writer': 'w1', 'assignment': 'a1', 'attempt': 1,
                    'prerequisite': 'p', 'approved_tests': {'path': '/t'}}
        identity = model.dispatch_identity(dispatch, item, pinned, round_fields)
        self.assertEqual(identity['approved_tests'], {'path': '/t'})
        self.assertNotIn('approved_inputs', identity)
        self.assertEqual(set(identity) - {'approved_tests'}, set(model.OUTCOME_IDENTITY))
        for changed, message in (({'prerequisite': 'q'}, 'prerequisite'), ({'writer': 'w2'}, 'round assignment'),
                                 ({'mode': 'light'}, 'round record')):
            with self.subTest(changed=changed), self.refused('dispatch_identity', message):
                model.dispatch_identity({**dispatch, **changed}, item, pinned, round_fields)
        with self.refused('dispatch_identity', 'prerequisite'):
            model.dispatch_identity({**dispatch, 'prerequisite': None}, {**item, 'prerequisite': None}, pinned, round_fields)

    def test_merge_identity(self):
        identity = {'writer': 'w1', 'run': 'u'}
        self.assertEqual(model.merge_identity({'writer': 'w1', 'x': 1}, identity, False), {'writer': 'w1', 'x': 1, 'run': 'u'})
        self.assertEqual(model.merge_identity({}, identity, True), identity)
        with self.refused('writer_mismatch'):
            model.merge_identity({'writer': 'w2'}, identity, False)
        with self.refused('writer_mismatch'):
            model.merge_identity([], identity, True)
        with self.refused('identity_conflict'):
            model.merge_identity({'writer': 'w1', 'run': 'v'}, identity, False)

    def test_reviewers_submit_verdicts_and_producers_outcomes(self):
        model.require_reviewer('independent')
        model.require_producer('verifier')
        with self.refused('invalid_dispatch', 'reviewer dispatch'):
            model.require_reviewer('author')
        with self.refused('invalid_dispatch', 'artifact verdict'):
            model.require_producer('fresh-b')

    def test_verdict_evidence(self):
        model.require_evidence_or_exception([{'path': 'p'}], None, True)
        model.require_evidence_or_exception([], 'plan only', False)
        for evidence, exception, supplied in (({}, None, False), ([{'path': 'p'}], 'why', False), ([], 'why', True)):
            with self.refused('invalid_evidence'):
                model.require_evidence_or_exception(evidence, exception, supplied)
        self.assertTrue(model.checks_bound_references('fresh-b', ['p']))
        self.assertFalse(model.checks_bound_references('fresh-b', []))
        self.assertFalse(model.checks_bound_references('contextual-a', ['p']))
        model.require_bound_references(['p'], {'p', 'q'})
        with self.refused('invalid_evidence'):
            model.require_bound_references(['r'], {'p'})

    def test_verdict_fields(self):
        dispatch = {key: key for key in model.OUTCOME_IDENTITY}
        approved = model.verdict_fields(dispatch, 'APPROVED', [], None)
        self.assertEqual((approved['status'], approved['approved_binding'], approved['approved_decision']),
                         ('COMPLETE', 'binding', 'decision'))
        blocked = model.verdict_fields(dispatch, 'BLOCKED', [], 'n/a')
        self.assertEqual((blocked['status'], blocked['evidence_not_applicable']), ('BLOCKED', 'n/a'))
        self.assertNotIn('approved_binding', blocked)
        self.assertEqual(model.verdict_fields(dispatch, 'REQUEST_CHANGES', [], None)['status'], 'COMPLETE')

    def test_complete_work_needs_evidence(self):
        model.require_complete_evidence('BLOCKED', [])
        model.require_complete_evidence('COMPLETE', [{'path': 'p'}])
        with self.refused('invalid_evidence'):
            model.require_complete_evidence('COMPLETE', [])

    def test_proof_exclusions(self):
        progress = {'changed_paths': {'a': {'sha256': 'b' * 64}, 'gone': None}}
        evidence = [{'sha256': 'c' * 64}, {'sha256': 'd' * 64}]
        dispatch = {'fresh_after_repair': [SHA]}
        self.assertEqual(model.proof_exclusions(dispatch, progress, evidence, ['src/a', None], True),
                         {SHA, 'b' * 64, 'c' * 64})
        self.assertEqual(model.proof_exclusions(dispatch, progress, evidence, [None, None], False), {'b' * 64})

    def test_receipts(self):
        self.assertEqual(model.receipt_operation('contextual-a'), 'verdict')
        self.assertEqual(model.receipt_operation('verifier'), 'outcome')
        self.assertEqual(model.publication_writes(False, False, None, b'r'), (True, True))
        self.assertEqual(model.publication_writes(True, False, b'r', b'r'), (False, False))
        self.assertEqual(model.publication_writes(False, False, b'r', b'r'), (False, True))
        with self.refused('missing_receipt'):
            model.publication_writes(True, True, None, b'r')
        with self.refused('outcome_missing'):
            model.publication_writes(False, True, None, b'r')
        with self.refused('invalid_receipt'):
            model.publication_writes(True, False, b'other', b'r')

    def test_worker_environment(self):
        fields = {'run': 'u', 'writer': 'w1', 'assignment': 'a1', 'ticket': 't', 'attempt': 1}
        model.require_worker(fields, '/d', {'SOFTWARE_FACTORY_DISPATCH': '/d', 'SOFTWARE_FACTORY_ATTEMPT': '1'})
        model.require_worker(fields, '/d', {})
        with self.refused('worker_mismatch', 'dispatch'):
            model.require_worker(fields, '/d', {'SOFTWARE_FACTORY_DISPATCH': '/e'})
        with self.refused('worker_mismatch', 'attempt'):
            model.require_worker(fields, '/d', {'SOFTWARE_FACTORY_ATTEMPT': '2'})

    def test_remaining_checks(self):
        author = {'role': 'author', 'gate': 'code'}
        self.assertEqual(model.remaining_checks(author), [])
        self.assertEqual(model.remaining_checks({**author, 'milestone': {'check': 'm'}}), ['m'])
        self.assertEqual(model.remaining_checks({**author, 'step': 's2', 'steps': [{'id': 's1', 'check': 'a'},
                                                                                     {'id': 's2', 'check': 'b'}]}),
                         ['b'])
        # Only implementation work owes a unit's check (ADR-021).
        self.assertEqual(model.remaining_checks({'role': 'independent', 'gate': 'code', 'milestone': {'check': 'm'}}),
                         [])

    def test_source_purpose(self):
        roles = {'logs/run.log': 'Candidate x: behavior'}
        self.assertEqual(model.source_purpose('current_evidence', 'logs/run.log', roles, False, 'code', {}),
                         'Candidate x: behavior')
        self.assertEqual(model.source_purpose('current_evidence', 'logs/other.log', roles, False, 'code', {}),
                         'Supporting evidence (no designated proof role)')
        self.assertEqual(model.source_purpose('current_artifact', 'src/a', roles, True, 'final', {'revision': 'r'}),
                         'Candidate r: snapshot file')
        self.assertEqual(model.source_purpose('current_artifact', 'src/a', roles, True, 'final', {'revision': 'r'},
                                              {'src/a': 'Designated artifact'}), 'Designated artifact; Candidate r: snapshot file')
        self.assertIsNone(model.source_purpose('current_artifact', 'src/a', roles, False, 'final', {'revision': 'r'}))
        self.assertIsNone(model.source_purpose('current_artifact', 'src/a', roles, True, 'tests', {}))
        self.assertIsNone(model.source_purpose('dispatch', None, roles, False, 'code', {}))


if __name__ == '__main__':
    unittest.main()
