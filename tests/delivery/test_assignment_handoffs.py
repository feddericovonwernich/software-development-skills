"""Handoffs, and the evidence digests they attest.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest
from factorylib.delivery import assignment as model
from factorylib.delivery import gate


VERDICT = {'role': 'independent', 'mode': 'light', 'decision': 'Ship it', 'binding': SHA, 'verdict': 'APPROVED',
           'status': 'COMPLETE', 'approved_decision': 'Ship it', 'approved_binding': SHA, 'gate': 'code',
           'scope': 'ticket'}


class HandoffTest(ModelTest):
    def test_producer_snapshot_and_approval_evidence(self):
        model.require_producer_snapshot({'accepted_producers': []}, {})
        with self.refused('unaccepted_handoff'):
            model.require_producer_snapshot({}, {'producers': []})
        bound = [{'path': 'p', 'sha256': SHA}]
        model.check_approval_evidence({'evidence': [{'path': 'p', 'sha256': SHA, 'producer': 'x'}]}, bound)
        with self.refused('invalid_evidence'):
            model.check_approval_evidence({'evidence': [{'path': 'q', 'sha256': SHA}]}, bound)

    def test_evidence_references(self):
        model.check_evidence_list([])
        with self.refused('invalid_evidence', 'list'):
            model.check_evidence_list({})
        model.check_evidence_reference({'path': 'p', 'sha256': SHA})
        for entry in ({'path': 'p'}, {'path': 1, 'sha256': SHA}, {'path': 'p', 'sha256': SHA.upper()}, 'p'):
            with self.subTest(entry=entry), self.refused('invalid_evidence', 'Malformed'):
                model.check_evidence_reference(entry)

    def test_seats_and_verdicts(self):
        self.assertTrue(model.plan_review({'gate': 'tests', 'scope': 'plan'}))
        self.assertFalse(model.plan_review({'gate': 'tests', 'scope': 'ticket'}))
        model.require_seat('fresh-b', 'full')
        for role, mode in (('fresh-b', 'light'), ('independent', 'other')):
            with self.refused('review_seats'):
                model.require_seat(role, mode)
        verdicts = gate.VERDICTS
        model.check_verdict(VERDICT, 'Findings', verdicts)
        for changed, code in (({'mode': 'full'}, 'review_seats'), ({'binding': 'x'}, 'invalid_verdict'),
                              ({'status': 'BLOCKED'}, 'invalid_verdict'), ({'approved_binding': 'b' * 64}, 'invalid_verdict')):
            with self.subTest(changed=changed), self.refused(code):
                model.check_verdict({**VERDICT, **changed}, 'Findings', verdicts)
        with self.refused('invalid_verdict', 'Only an approval'):
            model.check_verdict({**VERDICT, 'verdict': 'REQUEST_CHANGES'}, 'Findings', verdicts)
        with self.refused('invalid_verdict'):
            model.check_verdict(VERDICT, ' ', verdicts)

    def test_verdict_evidence_exceptions(self):
        model.check_verdict_evidence(VERDICT, [{'path': 'p'}])
        model.check_verdict_evidence({**VERDICT, 'status': 'BLOCKED'}, [])
        with self.refused('invalid_evidence', 'plan-review exception'):
            model.check_verdict_evidence(VERDICT, [])
        plan = {**VERDICT, 'gate': 'tests', 'scope': 'plan', 'evidence': [], 'evidence_not_applicable': 'no code yet'}
        model.check_verdict_evidence(plan, [])
        with self.refused('invalid_evidence', 'Only a plan review'):
            model.check_verdict_evidence({**plan, 'scope': 'ticket'}, [])

    def test_outcome_checks(self):
        self.assertTrue(model.orchestrated([{'owner': 'w0'}, {'owner': 'lead'}], 'lead'))
        self.assertFalse(model.orchestrated([{'owner': 'lead'}], 'w1'))
        model.require_independent([{'owner': 'lead'}], 'w1')
        with self.refused('review_independence'):
            model.require_independent([{'owner': 'lead'}], 'lead')
        model.require_outcome_identity({'run': 'u', 'x': 1}, {'run': 'u'})
        with self.refused('outcome_identity'):
            model.require_outcome_identity({'run': 'v'}, {'run': 'u'})
        model.require_accepted_digest(None, SHA)
        model.require_accepted_digest(SHA, SHA)
        with self.refused('outcome_digest', 'Accepted outcome digest changed'):
            model.require_accepted_digest('b' * 64, SHA)
        model.require_outcome_status('BLOCKED')
        with self.refused('invalid_outcome'):
            model.require_outcome_status('PARTIAL')

    def test_contribution_and_writer_history(self):
        self.assertTrue(model.contributes({'gate': 'tests', 'scope': 'slice-01'}, {'gate': 'tests', 'scope': 'slice-01'}))
        self.assertTrue(model.contributes({'gate': 'final', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'cumulative'}))
        self.assertFalse(model.contributes({'gate': 'tests', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'}))
        ledger = {'record': 'r', 'round': 1, 'assignments': [{}], 'gate': 'code', 'scope': 'ticket'}
        model.check_writer_ledger(ledger, 'r')
        # ADR-013: the dispatch surface once accepted a ledger with only its record and list.
        for changed in ({'record': 's'}, {'assignments': ['x']}, {'round': '1'}, {'gate': None}, {'scope': None}):
            with self.subTest(changed=changed), self.refused('invalid_round', 'Malformed writer history'):
                model.check_writer_ledger({**ledger, **changed}, 'r')
        with self.refused('invalid_round'):
            model.check_writer_ledger({'record': 'r', 'assignments': []}, 'r')

    def test_slice_predecessors(self):
        self.assertIsNone(model.slice_predecessor(['slice-01', 'slice-02'], 'slice-01'))
        self.assertEqual(model.slice_predecessor(['slice-01', 'slice-02'], 'slice-02'), 'slice-01')
        with self.refused('invalid_gate', 'not in approved plan'):
            model.slice_predecessor(['slice-01'], 'slice-02')
        with self.refused('invalid_gate', 'predecessor'):
            model.slice_predecessor([1, 'slice-02'], 'slice-02')

    def test_production_history(self):
        self.assertTrue(model.requires_production_history({'gate': 'documentation', 'role': 'fixer'}))
        self.assertFalse(model.requires_production_history({'gate': 'final', 'role': 'fixer'}))
        self.assertFalse(model.requires_production_history({'gate': 'tests', 'role': 'verifier'}))
        expected = {'/t': {'binding': SHA, 'verdicts': ['1', '2']}}
        def always(ref, current):
            return True

        model.require_production_history({'gate': 'code', 'approved_tests': {'path': '/t', 'verdicts': ['1', '2']}},
                                         expected, always)
        with self.refused('invalid_gate', 'prior approved test'):
            model.require_production_history({'gate': 'code', 'approved_tests': {'path': '/u'}}, expected, always)
        with self.refused('invalid_gate', 'Missing prior approvals'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': {}}, expected, always)
        with self.refused('invalid_gate', 'historical'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': {'/t': {'verdicts': ['1']}}},
                                              expected, always)
        with self.refused('invalid_gate', 'historical'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': expected}, expected,
                                              lambda ref, current: False)

    def test_writer_independence(self):
        code = {'gate': 'code', 'scope': 'ticket'}
        self.assertIsNone(model.writer_conflict(code, 'author', 'code', 'ticket', 'fixer'))
        conflict = model.writer_conflict(code, 'contextual-a', 'code', 'ticket', 'author')
        self.assertEqual((conflict.code, str(conflict)),
                         ('review_independence', 'Keep reviewers distinct from producers and the other review seat'))
        self.assertIsNotNone(model.writer_conflict(code, 'fresh-b', 'code', 'cumulative', 'contextual-a'))
        self.assertIsNone(model.writer_conflict(code, 'fresh-b', 'tests', 'plan', 'author'))
        tests = {'gate': 'tests', 'scope': 'slice-01'}
        self.assertEqual(str(model.writer_conflict(tests, 'fixer', 'code', 'slice-01', 'author')),
                         'An implementer cannot correct tests')
        final = {'gate': 'final', 'scope': 'ticket'}
        self.assertIsNone(model.writer_conflict(final, 'fixer', 'code', 'ticket', 'author'))
        self.assertIsNotNone(model.writer_conflict(final, 'fixer', 'code', 'ticket', 'author', True))

    def test_mutable_rounds(self):
        model.require_mutable_round('/a', ['/a'], set(), 'author', {})
        model.require_mutable_round('/a', ['/a'], set(), 'fresh-b', {'manifest': 'm'})
        for args, code in ((('/b', ['/a'], set(), 'author', {}), 'invalid_brief'),
                           (('/a', ['/a'], {'/a'}, 'author', {}), 'invalid_route'),
                           (('/a', ['/a'], set(), 'author', {'manifest': 'm'}), 'invalid_round'),
                           (('/a', ['/a'], set(), 'independent', {}), 'invalid_round')):
            with self.subTest(args=args), self.refused(code):
                model.require_mutable_round(*args)
        model.require_unfrozen_producer({'gate': 'tests', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'})
        with self.refused('invalid_route'):
            model.require_unfrozen_producer({'gate': 'code', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'})
        renewals = [{'test_correction': True, 'after_rounds': 1, 'n': 1}, {'test_correction': False, 'after_rounds': 2},
                    {'test_correction': True, 'after_rounds': 5, 'n': 2}]
        self.assertEqual(model.test_correction(renewals, 3)['n'], 1)
        self.assertEqual(model.test_correction(renewals, 5)['n'], 2)
        self.assertIsNone(model.test_correction(renewals, 0))
        model.require_latest_round({'round': 1}, {'round': 2})
        with self.refused('dispatch_stale'):
            model.require_latest_round({'round': 2}, {'round': 2})

    def test_acceptance_attestation(self):
        model.require_sha256(SHA)
        with self.refused('invalid_digest', 'lowercase SHA-256'):
            model.require_sha256(SHA.upper())
        model.require_attestation('w1', None, 'w1', SHA)
        model.require_attestation('w1', SHA, 'w1', SHA)
        with self.refused('attestation_mismatch'):
            model.require_attestation('w2', None, 'w1', SHA)
        with self.refused('attestation_mismatch'):
            model.require_attestation('w1', 'b' * 64, 'w1', SHA)


class EvidenceDigestTest(ModelTest):
    def test_evidence_digests(self):
        # ADR-013: evidence and attested digests share one check and one message.
        model.require_sha256(SHA)
        with self.refused('invalid_digest', 'Digest must be a lowercase SHA-256'):
            model.require_sha256('a' * 63)


if __name__ == '__main__':
    unittest.main()
