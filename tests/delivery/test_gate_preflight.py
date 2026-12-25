"""GateRound's staged proof findings: what is missing or wrong, and how to remedy it (ADR-018)."""
import sys

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import assignment, gate
from support.gate import A, B, REV, proof, FailureCase

OTHER = '2' * 40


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
        for outputs in (None, {}):
            self.assertEqual(codes(gate.proof_findings({**inputs, 'proof': {'extra': 1}}, True, outputs=outputs)),
                             [('proof_missing', f'proof.{key}', 'rebind') for key in sorted(proof())]
                             + [('proof_unexpected', 'proof.extra', 'rebind')])
        for cited in ('other.log', ['baseline.log']):
            failed = {**proof(), 'baseline_setup_status': 'failed', 'baseline_evidence': cited}
            self.assertEqual(codes(gate.proof_findings({**inputs, 'proof': failed}, True)),
                             [('proof_status', 'proof.baseline_setup_status', 'new_proof'),
                              ('proof_evidence', 'proof.baseline_evidence', 'rebind')])
        green = {'evidence': [{'path': 'setup.log'}, {'path': 'behavior.log'}],
                 'proof': {**proof(names=('setup', 'behavior')), 'baseline': 'unknown'}}
        self.assertEqual(codes(gate.proof_findings(green, False)), [('proof_unexpected', 'proof.baseline', 'rebind')])
        not_applicable = {**inputs, 'proof': proof('not_applicable')}
        self.assertEqual(codes(gate.proof_findings(not_applicable, True)),
                         [('baseline_classification', 'proof.baseline', 'rebind')])
        self.assertEqual(gate.proof_findings(not_applicable, True, staged=True), [])

    def test_sequence_refuses_with_the_first_finding(self):
        current = tests_round(proof=proof('unknown'))
        evidence = current['inspection']['inputs']['evidence']
        missing = evidence.pop()
        self.assertEqual(self.sequence_failure(current),
                         'Require successful setup and bound observations for the reviewed decision')
        evidence.append(missing)
        self.assertEqual(self.sequence_failure(current), 'Invalid reviewed baseline classification')

    def sequence_failure(self, current):
        latest = {('tests', 'slice-01'): (1, 'tests', 0, A)}
        return str(self.refuses('invalid_gate', gate.verify_sequence, latest, {}, list(latest), {}, 'full', 'full',
                                review=lambda link, digest: dict(current, mode='full'), commit=lambda revision: revision))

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
        unobserved = {typed: facts[typed]}
        for observed, reason in (({**facts, captured: {'authored': True, 'empty': False}}, 'authored'),
                                 ({**facts, captured: {'authored': False, 'empty': True}}, 'empty'),
                                 (unobserved, 'empty')):
            with self.subTest(observed=observed):
                found = gate.proof_findings(inputs, True, outputs=observed)
                self.assertEqual(found[0]['field'], 'proof.baseline_setup_evidence')
                self.assertEqual(found[0]['reason'], assignment.NOT_OUTPUT[reason])
        current = {'evidence_origins': facts}
        # A round keeps the rule it was stamped with, so rule 2 holds for every round that carries it.
        for rule, expected in ((None, None), (True, None), (1, None), (2, facts), (gate.PROOF_RULE, facts)):
            self.assertEqual(gate.proof_outputs({**current, 'proof_rule': rule}), expected, rule)
        self.assertEqual(gate.proof_outputs({'proof_rule': gate.PROOF_RULE}), {})
        stamped = {**tests_round(**inputs), **current, 'proof_rule': gate.PROOF_RULE}
        self.assertEqual(self.sequence_failure(stamped),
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
        unassociated = {'baselines': {}, 'revisions': {}}
        for current, commit in ((tests_round(), lambda revision: None), ({**tests_round(None), **unassociated}, exact),
                                (tests_round('1' * 64), exact)):
            self.assertEqual(codes(gate.staged_test_findings(current, 'slice-01', None, commit)),
                             [('baseline_commit', 'revision', 'rebind')])
        for cited, uncited in (({}, []), ({'baseline_setup_evidence': None},
                                          [('proof_evidence', 'proof.baseline_setup_evidence', 'rebind')])):
            stale = tests_round(proof={**proof(), **cited})
            stale['revisions'][B] = [OTHER]
            self.assertEqual(codes(gate.staged_test_findings(stale, 'slice-01', None, exact)),
                             [*uncited, ('baseline_evidence_revision', 'proof.baseline_evidence', 'new_proof')])

    def test_a_slice_starts_from_the_last_approved_slice_candidate(self):
        for name, scope, field in (('tests', 'slice-01', 'revision'), ('tests', 'ticket', 'baseline_revision'),
                                   ('code', 'slice-01', 'baseline_revision')):
            self.assertEqual(gate.predecessor_field(name, scope), field)
        verified = {key: {'inspection': {'inputs': {'revision': f'{key[0]} {key[1]}'}}} for key in (
            ('code', 'slice-01'), ('tests', 'slice-02'), ('code', 'slice-02'), ('code', 'cumulative'))}
        self.assertEqual(gate.slice_predecessor(list(verified), verified), 'code slice-02')
        self.assertIsNone(gate.slice_predecessor([('tests', 'slice-02')], verified))


class ReviewPreflightTest(FailureCase):
    def current(self, name='tests', scope='slice-01', **inputs):
        """A round whose producer retained both baseline logs at REV."""
        current = tests_round(**inputs)
        produced = current['inspection']['inputs']['evidence']
        return {**current, 'gate': name, 'scope': scope, 'round': 4, 'green': [],
                'production_evidence': [(3, 'author', list(produced))]}

    def preflight(self, current, renewals=(), predecessor=None):
        return gate.review_preflight(current, renewals, predecessor, lambda revision: revision)

    def test_each_decision_is_asked_only_what_its_gate_requires(self):
        unproven = {'proof': None}
        green = {'proof': proof(names=('setup', 'behavior')), 'evidence': [
            {'path': 'setup.log', 'sha256': A}, {'path': 'behavior.log', 'sha256': B}]}
        documentation = {'gate': 'documentation', 'scope': 'ticket', 'round': 4, 'binding': A}
        missing, stale = [('proof_missing', 'proof', 'rebind')], [('green_stale', 'proof.behavior_evidence', 'new_proof')]
        earlier = [({**documentation, 'round': number}, {}) for number in (4, 5)]
        for name, current, renewals, expected in (
                ('tests', self.current(), (), []),
                ('unproven tests', self.current(**unproven), (), missing),
                ('unproven plan', self.current(scope='plan', **unproven), (), []),
                ('unproven whole code', self.current('code', 'ticket', **unproven), (), []),
                ('unproven slice code', self.current('code', **unproven), (), missing),
                ('slice code', {**self.current('code', **green), 'green': ['setup.log', 'behavior.log']}, (), []),
                ('stale slice code', {**self.current('code', **green), 'green': ['setup.log']}, (), stale),
                ('slice code citing no path', self.current('code', **{**green, 'proof': {
                    **green['proof'], 'setup_evidence': None, 'behavior_evidence': None}}), (),
                 [('proof_evidence', f'proof.{name}_evidence', 'rebind') for name in ('setup', 'behavior')]),
                ('its own approval, or a later one', self.current('documentation', 'ticket'), earlier, []),
                ('one finding of two renewals', self.current(artifact=[]), [
                    ({**self.current(artifact=[]), 'round': number}, {'correction_scope': 'slice-01', 'after_rounds': 2})
                    for number in (1, 2)], [('renewal_artifact', 'technical_artifact', 'rebind')])):
            with self.subTest(name):
                decision = self.preflight(current, renewals)
                self.assertEqual((decision['ready'], codes(decision['findings'])), (not expected, expected))
                if not expected:
                    gate.check_review_ready(decision)
                    continue
                refused = self.refuses('review_preflight', gate.check_review_ready, decision)
                self.assertIn(expected[0][1], str(refused))

    def test_a_rebind_lists_the_retained_observations_of_its_revision(self):
        setup, baseline = {'path': 'baseline_setup.log', 'sha256': A}, {'path': 'baseline.log', 'sha256': B}

        def candidates(current, predecessor=None):
            return {finding['field']: finding.get('candidates')
                    for finding in self.preflight(current, predecessor=predecessor)['findings']}
        current = self.current(proof={**proof('unknown'), 'baseline_evidence': 'other.log', 'baseline_status': 'failed'})
        self.assertEqual(candidates(current), {'proof.baseline_status': None, 'proof.baseline': [],
                                               'proof.baseline_evidence': [setup, baseline]})
        current = self.current(proof=None)
        self.assertEqual(candidates(current), {'proof': [setup, baseline]})
        again = {**current, 'production_evidence': [(1, 'author', [{'path': 'baseline.log', 'sha256': A}]),
                                                    *current['production_evidence']]}
        self.assertEqual(candidates(again), {'proof': [setup, baseline]})
        self.assertEqual(candidates({**current, 'revisions': {A: [REV, OTHER], B: [REV]}}), {'proof': [baseline]})
        self.assertEqual(candidates({**current, 'revisions': {B: [REV]}}), {'proof': [baseline]})
        self.assertEqual(candidates({**current, 'revisions': {A: [OTHER], B: [REV]}}, OTHER),
                         {'proof': [setup], 'revision': [{'revision': OTHER}]})
        # The exact predecessor is already named.
        self.assertEqual(candidates(self.current(revision=None), REV)['revision'], [{'revision': REV}])
        slice_code = {**self.current('code', proof=None, baseline_revision=OTHER), 'revisions': {A: [REV], B: [OTHER]}}
        self.assertEqual(candidates(slice_code), {'proof': [setup]})
