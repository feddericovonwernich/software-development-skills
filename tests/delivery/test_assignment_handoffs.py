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
        with self.refused('review_seats'):
            model.check_verdict({**VERDICT, 'mode': 'full'}, 'Findings', verdicts)
        undecided = {key: value for key, value in VERDICT.items() if not key.startswith('approved_')}
        assigned, consistent = 'valid assigned decision', 'consistent status and verdict'
        for verdict, body, message in (
                ({**VERDICT, 'decision': None}, 'Findings', assigned), ({**VERDICT, 'decision': ' '}, 'Findings', assigned),
                ({**VERDICT, 'binding': None}, 'Findings', assigned), ({**VERDICT, 'binding': 'x'}, 'Findings', assigned),
                (VERDICT, ' ', consistent), ({**VERDICT, 'status': 'BLOCKED'}, 'Findings', consistent),
                ({**undecided, 'verdict': 'MAYBE'}, 'Findings', consistent),
                ({**VERDICT, 'approved_binding': 'b' * 64}, 'Findings', 'Approval must match'),
                ({**VERDICT, 'verdict': 'REQUEST_CHANGES'}, 'Findings', 'Only an approval')):
            with self.subTest(verdict=verdict, body=body), self.refused('invalid_verdict', message):
                model.check_verdict(verdict, body, verdicts)

    def test_verdict_evidence_exceptions(self):
        model.check_verdict_evidence(VERDICT, [{'path': 'p'}])
        model.check_verdict_evidence({**VERDICT, 'status': 'BLOCKED'}, [])
        with self.refused('invalid_evidence', 'plan-review exception'):
            model.check_verdict_evidence(VERDICT, [])
        plan = {**VERDICT, 'gate': 'tests', 'scope': 'plan', 'evidence': [], 'evidence_not_applicable': 'no code yet'}
        model.check_verdict_evidence(plan, [])
        for changed in ({'scope': 'ticket'}, {'evidence': [{'path': 'p'}]}, {'evidence_not_applicable': None},
                        {'evidence_not_applicable': ' '}):
            with self.subTest(changed=changed), self.refused('invalid_evidence', 'Only a plan review'):
                model.check_verdict_evidence({**plan, **changed}, [])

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

    def test_contribution(self):
        self.assertTrue(model.contributes({'gate': 'tests', 'scope': 'slice-01'}, {'gate': 'tests', 'scope': 'slice-01'}))
        self.assertTrue(model.contributes({'gate': 'final', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'cumulative'}))
        self.assertFalse(model.contributes({'gate': 'code', 'scope': 'slice-01'}, {'gate': 'code', 'scope': 'slice-02'}))
        self.assertFalse(model.contributes({'gate': 'tests', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'}))

    def test_slice_predecessors(self):
        self.assertIsNone(model.slice_predecessor(['slice-01', 'slice-02'], 'slice-01'))
        self.assertEqual(model.slice_predecessor(['slice-01', 'slice-02'], 'slice-02'), 'slice-01')
        for slices in (['slice-01'], None):
            with self.subTest(slices=slices), self.refused('invalid_gate', 'not in approved plan'):
                model.slice_predecessor(slices, 'slice-02')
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
        for fields, message in (({'gate': 'code', 'approved_tests': {'path': '/u'}}, 'prior approved test'),
                                ({'gate': 'code'}, 'prior approved test'),
                                ({'gate': 'tests', 'approved_inputs': {}}, 'Missing prior approvals'),
                                ({'gate': 'tests'}, 'Missing prior approvals'),
                                ({'gate': 'tests', 'approved_inputs': {'/t': {'verdicts': ['1']}}}, 'historical'),
                                ({'gate': 'tests', 'approved_inputs': {'/t': {}}}, 'historical')):
            with self.subTest(fields=fields), self.refused('invalid_gate', message):
                model.require_production_history(fields, expected, always)
        with self.refused('invalid_gate', 'historical'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': expected}, expected,
                                              lambda ref, current: False)

    def test_writer_independence(self):
        reviewers, tests = 'Keep reviewers distinct from producers and the other review seat', 'An implementer cannot correct tests'
        for work, role, prior, prior_role, correcting_light, reason in (
                # Reviewers stay apart from producers, and from the other seat, on work that overlaps theirs.
                ('code/ticket', 'contextual-a', 'code/ticket', 'author', False, reviewers),
                ('code/ticket', 'author', 'code/ticket', 'contextual-a', False, reviewers),
                ('code/ticket', 'fresh-b', 'code/cumulative', 'contextual-a', False, reviewers),
                ('code/ticket', 'contextual-a', 'code/ticket', 'contextual-a', False, None),
                ('code/ticket', 'contextual-a', 'final/ticket', 'author', False, reviewers),
                ('code/ticket', 'fresh-b', 'tests/plan', 'author', False, None),
                ('tests/ticket', 'contextual-a', 'final/ticket', 'author', False, reviewers),
                ('tests/plan', 'contextual-a', 'final/ticket', 'author', False, None),
                ('tests/slice-01', 'contextual-a', 'code/slice-01', 'author', False, None),
                ('documentation/ticket', 'contextual-a', 'final/ticket', 'author', False, None),
                # The same slice overlaps, and so does the whole ticket with each of its slices.
                ('code/slice-01', 'contextual-a', 'code/slice-01', 'author', False, reviewers),
                ('code/slice-01', 'contextual-a', 'code/slice-02', 'author', False, None),
                ('code/cumulative', 'contextual-a', 'code/slice-02', 'author', False, reviewers),
                ('code/slice-01', 'contextual-a', 'code/cumulative', 'author', False, reviewers),
                # Who implemented never corrects the tests that judge it; a light delivery corrects them at its final gate.
                ('code/ticket', 'author', 'code/ticket', 'fixer', True, None),
                ('tests/slice-01', 'fixer', 'code/slice-01', 'author', False, tests),
                ('tests/slice-01', 'fixer', 'tests/slice-01', 'author', False, None),
                ('tests/slice-01', 'verifier', 'code/slice-01', 'author', False, None),
                ('tests/slice-01', 'fixer', 'code/slice-01', 'verifier', False, None),
                ('tests/plan', 'fixer', 'code/slice-01', 'author', False, None),
                ('final/ticket', 'fixer', 'code/ticket', 'author', False, None),
                ('final/ticket', 'fixer', 'code/ticket', 'author', True, tests)):
            with self.subTest(work=work, role=role, prior=prior, prior_role=prior_role, light=correcting_light):
                gate_, scope = work.split('/')
                light = {'correcting_light': True} if correcting_light else {}
                conflict = model.writer_conflict({'gate': gate_, 'scope': scope}, role, *prior.split('/'), prior_role, **light)
                self.assertEqual(conflict and (conflict.code, str(conflict)), reason and ('review_independence', reason))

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
        for digest in (SHA.upper(), SHA[1:]):  # ADR-013: evidence and attested digests share this check.
            with self.subTest(digest=digest), self.refused('invalid_digest', 'lowercase SHA-256'):
                model.require_sha256(digest)
        model.require_attestation('w1', None, 'w1', SHA)
        model.require_attestation('w1', SHA, 'w1', SHA)
        with self.refused('attestation_mismatch'):
            model.require_attestation('w2', None, 'w1', SHA)
        with self.refused('attestation_mismatch'):
            model.require_attestation('w1', 'b' * 64, 'w1', SHA)


if __name__ == '__main__':
    unittest.main()
