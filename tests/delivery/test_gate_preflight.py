"""GateRound's staged proof findings: what is missing or wrong, and how to remedy it (ADR-018)."""
import sys

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import assignment, gate
from support.gate import A, B, REV, FailureCase

OTHER = '2' * 40


def proof(classification='red'):
    value = {f'{name}_{suffix}': ('passed' if suffix == 'status' else f'{name}.log')
             for name in ('baseline_setup', 'baseline') for suffix in ('status', 'evidence')}
    value['baseline'] = classification
    return value


def tests_round(revision=REV, **inputs):
    """A slice tests decision whose baseline observations are associated with revision."""
    evidence = [{'path': 'baseline_setup.log', 'sha256': A}, {'path': 'baseline.log', 'sha256': B}]
    return {'inspection': {'inputs': {'evidence': evidence, 'proof': proof(), 'revision': revision, **inputs}},
            'baselines': {}, 'revisions': {A: [revision], B: [revision]}}


def codes(findings):
    return [(f['code'], f['field'], f['remedy']) for f in findings]


class PreflightFindingsTest(FailureCase):
    def test_proof_findings_name_each_field(self):
        inputs = {'evidence': [{'path': 'baseline_setup.log'}, {'path': 'baseline.log'}], 'proof': proof()}
        self.assertEqual(gate.proof_findings(inputs, True), [])
        self.assertEqual(codes(gate.proof_findings({**inputs, 'proof': None}, True)),
                         [('proof_missing', 'proof', 'rebind')])
        partial = {k: v for k, v in proof().items() if k != 'baseline_evidence'}
        self.assertEqual(codes(gate.proof_findings({**inputs, 'proof': {**partial, 'extra': 1}}, True)),
                         [('proof_missing', 'proof.baseline_evidence', 'rebind'),
                          ('proof_unexpected', 'proof.extra', 'rebind')])
        failed = {**proof(), 'baseline_setup_status': 'failed', 'baseline_evidence': 'other.log'}
        self.assertEqual(codes(gate.proof_findings({**inputs, 'proof': failed}, True)),
                         [('proof_status', 'proof.baseline_setup_status', 'new_proof'),
                          ('proof_evidence', 'proof.baseline_evidence', 'rebind')])
        not_applicable = {**inputs, 'proof': proof('not_applicable')}
        self.assertEqual(codes(gate.proof_findings(not_applicable, True)),
                         [('baseline_classification', 'proof.baseline', 'rebind')])
        self.assertEqual(gate.proof_findings(not_applicable, True, staged=True), [])

    def test_proof_wrapper_refuses_with_the_first_finding(self):
        inputs = {'evidence': [{'path': 'baseline_setup.log'}], 'proof': proof('unknown')}
        failure = self.refuses('invalid_gate', gate.check_proof, inputs, True)
        self.assertEqual(str(failure), 'Require successful setup and bound observations for the reviewed decision')
        inputs['evidence'].append({'path': 'baseline.log'})
        self.assertEqual(str(self.refuses('invalid_gate', gate.check_proof, inputs, True)),
                         'Invalid reviewed baseline classification')

    def test_a_stamped_round_cites_execution_output(self):
        """ADR-025: only a round stamped with the proof rule asks the Assignment's execution_output."""
        captured = f'tests/slice-01/round-01/evidence/{A}/baseline.log'
        typed = f'tests/slice-01/round-01/evidence/authored/{B}/evidence.md'
        inputs = {'evidence': [{'path': captured, 'sha256': A}, {'path': typed, 'sha256': B}],
                  'proof': {**proof(), 'baseline_setup_evidence': captured, 'baseline_evidence': typed}}
        facts = {captured: {'authored': False, 'empty': False}, typed: {'authored': False, 'empty': False}}
        self.assertEqual(gate.proof_findings(inputs, True), [])
        self.assertEqual(codes(gate.proof_findings(inputs, True, outputs=facts)),
                         [('evidence_authored', 'proof.baseline_evidence', 'new_proof')])
        for fact, reason in (({'authored': True, 'empty': False}, 'authored'),
                             ({'authored': False, 'empty': True}, 'empty')):
            with self.subTest(reason=reason):
                found = gate.proof_findings(inputs, True, outputs={**facts, captured: fact})
                self.assertEqual(found[0]['field'], 'proof.baseline_setup_evidence')
                self.assertEqual(found[0]['reason'], assignment.NOT_OUTPUT[reason])
        current = {'evidence_origins': facts}
        self.assertIsNone(gate.proof_outputs(current))
        self.assertIsNone(gate.proof_outputs({**current, 'proof_rule': True}))
        self.assertEqual(gate.proof_outputs({**current, 'proof_rule': gate.PROOF_RULE}), facts)
        self.assertEqual(str(self.refuses('invalid_gate', gate.check_proof, inputs, True, outputs=facts)),
                         'Proof must cite execution output, never authored text')

    def test_staged_test_findings_require_the_exact_predecessor(self):
        exact = lambda revision: revision
        self.assertEqual(gate.staged_test_findings(tests_round(), 'slice-01', None, exact), [])
        self.assertEqual(gate.staged_test_findings(tests_round(), 'slice-02', REV, exact), [])
        missing = tests_round()
        del missing['inspection']['inputs']['revision']
        missing['inspection']['inputs']['baseline_revision'] = REV
        self.assertEqual(codes(gate.staged_test_findings(missing, 'slice-02', REV, exact)),
                         [('baseline_evidence_revision', 'proof.baseline_setup_evidence', 'rebind'),
                          ('baseline_evidence_revision', 'proof.baseline_evidence', 'rebind'),
                          ('predecessor_revision', 'revision', 'rebind')])
        self.assertEqual(gate.staged_test_findings(missing, 'slice-02', REV, exact)[-1]['candidates'], [{'revision': REV}])
        # The whole-ticket baseline is the ticket's, not the slice's.
        self.assertEqual(gate.staged_test_findings(missing, 'ticket', None, exact), [])
        self.assertEqual(codes(gate.staged_test_findings(tests_round(), 'slice-02', OTHER, exact)),
                         [('predecessor_revision', 'revision', 'new_proof')])
        self.assertEqual(codes(gate.staged_test_findings(tests_round(), 'slice-01', None, lambda revision: None)),
                         [('baseline_commit', 'revision', 'rebind')])
        stale = tests_round()
        stale['revisions'][B] = [OTHER]
        self.assertEqual(codes(gate.staged_test_findings(stale, 'slice-01', None, exact)),
                         [('baseline_evidence_revision', 'proof.baseline_evidence', 'new_proof')])

    def test_renewal_findings_say_why_a_replacement_does_not_renew(self):
        old = {'gate': 'documentation', 'scope': 'ticket', 'round': 3, 'binding': A}
        self.assertEqual(codes(gate.renewal_findings(old, {'round': 3}, {})), [('renewal_order', 'round', 'order')])
        self.assertFalse(gate.renewed(old, {'round': 3}, {}))
        self.assertEqual(gate.renewal_findings(old, {'round': 4}, {}), [])
        tests = {'gate': 'tests', 'scope': 'slice-01', 'round': 3, 'binding': A,
                 'inspection': {'inputs': {'artifact': [{'path': 't.py', 'sha256': A}], 'technical_artifact': 't.py',
                                           'revision': REV}}}
        replacement = {'round': 5, 'inspection': {'inputs': {'artifact': [{'path': 'u.py', 'sha256': B}],
                                                             'technical_artifact': 'u.py'}}}
        event = {'correction_scope': 'slice-01', 'after_rounds': 4}
        found = gate.renewal_findings(tests, replacement, event)
        self.assertEqual(codes(found), [('renewal_baseline', 'revision', 'rebind')])
        self.assertEqual(found[0]['candidates'], [{'revision': REV}])
        self.assertFalse(gate.renewed(tests, replacement, event))
        unchanged = {'round': 5, 'inspection': tests['inspection']}
        self.assertEqual(codes(gate.renewal_findings(tests, unchanged, event)),
                         [('renewal_unchanged', 'artifact', 'fix')])
        self.assertEqual(set(gate.REMEDIES), {'rebind', 'new_proof', 'fix', 'order'})
