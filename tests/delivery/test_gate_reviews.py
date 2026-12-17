"""The GateRound model decides reviews: approval, evidence, production, seats and independence."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import gate
from support.gate import A, B, REV, FailureCase


def review_fields(**extra):
    return {'record': 'r', 'run': 'run', 'ticket': 't', 'gate': 'code', 'scope': 'ticket', 'round': 2,
            'mode': 'full', 'binding': A, 'assignments': [], **extra}


class ReviewTest(FailureCase):
    def test_round_approval_is_the_whole_check(self):
        verified = review_fields()
        self.assertEqual(gate.round_approval(lambda: verified),
                         dict(approved=True, round=verified, failure=None, invalid=False))

        def refused(code):
            def check():
                raise Failure(code, 'refused')
            return gate.round_approval(check)

        rejected = refused('review_not_approved')
        self.assertEqual((rejected['approved'], rejected['invalid'], rejected['failure'].code),
                         (False, False, 'review_not_approved'))
        # Seats that say APPROVED do not make a round approved when the rest of its check refuses it.
        for code in ('review_independence', 'unaccepted_handoff'):
            self.assertEqual((refused(code)['approved'], refused(code)['invalid']), (False, True))

    def test_associate_records_revisions_and_baselines(self):
        paths = {'logs/run.txt': A, 'logs/base.txt': B}
        first_seen = {A: (3, 1), B: (3, 1)}
        revisions, baselines = {}, {}
        record = {'revision': REV, 'evidence': [{'sha256': A}, {'sha256': B}],
                  'checks': [{'name': 'baseline', 'evidence': 'logs//base.txt', 'revision': 'base'},
                             {'name': 'behavior', 'evidence': './logs/run.txt'}]}
        gate.associate(record, paths, (1, 1), first_seen, revisions, baselines)
        self.assertEqual((first_seen, baselines, revisions), ({A: (1, 1), B: (1, 1)}, {B: ['base']}, {A: [REV]}))

    def test_candidate_evidence(self):
        fields = review_fields()
        inputs = {'revision': REV, 'evidence': [{'path': 'new', 'sha256': A}, {'path': 'old', 'sha256': B}]}
        production = [(0, 'author', [{'path': 'new', 'sha256': A}])]
        current, green = gate.candidate_evidence(fields, inputs, [], production, {A: (1, 1), B: (0, 1)},
                                                 (1, 0), {}, {})
        self.assertEqual((current, green), (['new'], ['new']))
        changed = [(0, 'link', {'inspection': {'inputs': {'revision': '2' * 40}}}, 1, None)]
        self.refuses('invalid_gate', gate.candidate_evidence, fields, inputs, changed, production,
                     {A: (1, 1), B: (0, 1)}, (0, 0), {}, {})

    def test_review_input_rules(self):
        inputs = {'artifact': []}
        self.refuses('invalid_brief', gate.check_review_inputs, review_fields(), {'record': 'other'}, inputs)
        linked = {'record': 'r', 'run': 'run', 'ticket': 't'}
        self.refuses('invalid_gate', gate.check_review_inputs, review_fields(gate='tests'), linked, inputs)
        gate.check_review_inputs(review_fields(), linked, inputs)
        self.assertTrue(gate.executable(review_fields()))
        self.assertFalse(gate.executable(review_fields(gate='tests', scope='plan')))

    def test_code_boundaries(self):
        matrices = {}
        before = {'revision': '2' * 40, 'artifact': [{'path': 't', 'sha256': A}], 'technical_artifact': 't'}
        prior = {'gate': 'tests', 'scope': 'ticket'}
        self.assertEqual(gate.code_boundaries(review_fields(), prior, before, {'revision': REV}, 4, 0, 0, matrices),
                         (5, 0))
        changed = {**before, 'artifact': [{'path': 't', 'sha256': B}]}
        self.assertEqual(gate.code_boundaries(review_fields(), prior, changed, {'revision': '2' * 40}, 6, 5, 0,
                                              matrices), (5, 7))

    def test_producer_rules(self):
        self.refuses('invalid_round', gate.check_producer_order, {'record': 'r', 'round': 2}, review_fields(), True)
        gate.check_producer_order({'record': 'r', 'round': 1}, review_fields(), True)
        item = {'role': 'author', 'attempt': 1}
        gate.require_superseded(item, [item, {'role': 'author', 'attempt': 2}])
        self.refuses('unaccepted_handoff', gate.require_superseded, item, [item])
        outcome = {'evidence': [{'sha256': A}, {'sha256': B}], 'progress': {'execution_proof': [B]}}
        self.assertEqual(gate.proven_evidence(outcome), [{'sha256': B}])
        self.assertEqual(gate.proven_evidence({'evidence': [{'sha256': A}]}), [{'sha256': A}])

    def test_producing_roles_and_production(self):
        self.refuses('invalid_round', gate.check_producing_roles, review_fields(checklist=True, gate='final'),
                     {'verifier', 'author'})
        gate.check_producing_roles(review_fields(checklist=True, gate='final'), {'verifier'})
        self.refuses('unaccepted_handoff', gate.check_producing_roles, review_fields(), {'verifier'})
        gate.check_producing_roles(review_fields(scope='cumulative'), set())
        never = lambda: self.fail('predecessors are only resolved for test and documentation reviews')
        self.refuses('invalid_gate', gate.check_production, review_fields(), {'x': 1}, None, never)
        gate.check_production(review_fields(), {'x': 1}, {'x': 1}, never)
        self.refuses('invalid_gate', gate.check_production, review_fields(gate='tests'), 1, None, lambda: 2)

    def test_link_producers(self):
        originals = [{'path': 'o', 'sha256': A}]
        inputs = {'artifact': [{'path': 'p', 'sha256': B}], 'technical_artifact': 'p'}
        gate.link_producers(inputs, originals, True)
        self.assertEqual(inputs['producers'], originals)
        gate.link_producers(inputs, originals, False)
        self.refuses('unaccepted_handoff', gate.link_producers, inputs, [], False)
        self.refuses('invalid_manifest', gate.link_producers, {**inputs, 'technical_artifact': 'o',
                                                              'artifact': originals}, originals, True)

    def test_evidence_start(self):
        self.assertEqual(gate.evidence_start(2, 3, None), (3, 0))
        self.assertEqual(gate.evidence_start(2, 3, {'event': {'after_rounds': 3, 'after_reports': 1}}), (3, 0, 1))

    def test_round_check_rules(self):
        self.refuses('invalid_binding', gate.check_expected_binding, None)
        self.refuses('stale_binding', gate.check_current_binding, review_fields(), B)
        self.refuses('invalid_brief', gate.check_linked, 'x', ['y'])
        self.refuses('invalid_evidence', gate.check_review_evidence,
                     {'requirements': [1], 'artifact': [1], 'evidence': []}, False)
        gate.check_review_evidence({'requirements': [1], 'artifact': [1], 'evidence': []}, True)

    def test_ledger(self):
        good = {'assignment': 'a1', 'writer': 'w', 'role': 'author', 'attempt': 1}
        observed = []
        gate.check_ledger([good], observed.append)
        self.assertEqual(observed, [good])
        self.refuses('invalid_round', gate.check_ledger, [{**good, 'role': 'other'}], observed.append)
        self.refuses('invalid_round', gate.check_ledger, [good, {**good, 'assignment': 'a2'}], observed.append)

    def test_seats_and_independence(self):
        latest = {'contextual-a': {'writer': 'r1'}, 'fresh-b': {'writer': 'r2'}}
        reviewers = gate.review_seats(latest, 'full')
        self.assertEqual(reviewers, {'contextual-a', 'fresh-b'})
        self.refuses('review_seats', gate.review_seats, latest, 'light')
        self.refuses('invalid_round', gate.check_review_round, {**latest, 'author': {}}, reviewers, {})
        self.refuses('invalid_round', gate.check_review_round, latest, reviewers, None)
        gate.check_independence(latest, reviewers, {'author'})
        self.refuses('review_independence', gate.check_independence, latest, reviewers, {'r1'})
        same = {'contextual-a': {'writer': 'r'}, 'fresh-b': {'writer': 'r'}}
        self.refuses('review_independence', gate.check_independence, same, reviewers, set())

    def test_latest_handoff(self):
        item = {'outcome_sha256': A}
        gate.check_latest_handoff('fresh-b', item, {'fresh-b'}, {'status': 'COMPLETE', 'verdict': 'APPROVED'}, A)
        self.refuses('unaccepted_handoff', gate.check_latest_handoff, 'author', item, set(), {'status': 'COMPLETE'}, B)
        self.refuses('review_not_approved', gate.check_latest_handoff, 'fresh-b', item, {'fresh-b'},
                     {'status': 'COMPLETE', 'verdict': 'REQUEST_CHANGES'}, A)


if __name__ == '__main__':
    unittest.main()
