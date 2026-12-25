"""The GateRound model decides reviews: approval, evidence, production, seats and independence."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import gate
from support.gate import A, B, C, REV, FailureCase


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

    def test_latest_seats(self):
        first, second = {'role': 'fresh-b', 'attempt': 1}, {'role': 'fresh-b', 'attempt': 2}
        other = {'role': 'contextual-a', 'attempt': 1}
        for assignments in ([first, other, second], [second, first, other]):
            self.assertEqual(gate.latest_seats(assignments), {'fresh-b': second, 'contextual-a': other})

    def test_associate_records_revisions_and_baselines(self):
        """A named check has its own revision; the record's covers the evidence no baseline check claims."""
        attached = [{'sha256': A}, {'sha256': B}, {'sha256': C}]
        base = {'name': 'baseline', 'evidence': 'logs//base.txt', 'revision': 'base'}
        behavior = {'name': 'behavior', 'evidence': './logs/run.txt'}
        for name, record, baselines, revisions, seen in (
                ('neither revision nor checks', {'evidence': attached}, {}, {}, ''),
                ('only a revision', {'revision': REV, 'evidence': attached}, {}, {A: [REV], B: [REV], C: [REV]}, ''),
                ('only checks', {'checks': [base, {**behavior, 'revision': 'green'}]}, {B: ['base']}, {A: ['green']}, 'AB'),
                ('checks and a revision', {'revision': REV, 'evidence': attached, 'checks': [base, behavior]},
                 {B: ['base']}, {A: [REV], C: [REV]}, 'AB'),
                ('one log for both checks', {'revision': REV, 'checks': [base, {**base, 'name': 'behavior'}]},
                 {B: ['base']}, {B: ['base', REV]}, 'B'),
                ('malformed or unobserved checks', {'checks': ['x', {'name': 'setup'}, {'evidence': 'lost.txt'}, base]},
                 {B: ['base']}, {}, 'B')):
            with self.subTest(name):
                first_seen, found, associated = dict.fromkeys((A, B, C), (3, 1)), {}, {}
                gate.associate(record, {'logs/run.txt': A, 'logs/base.txt': B}, (1, 1), first_seen, associated, found)
                self.assertEqual((found, associated), (baselines, revisions))
                self.assertEqual(first_seen, {digest: (1, 1) if letter in seen else (3, 1)
                                              for letter, digest in zip('ABC', (A, B, C))})

    def test_candidate_evidence(self):
        """What the current candidate observed, and which of it its own producer did (GREEN)."""
        one, two = {'path': 'one', 'sha256': A}, {'path': 'two', 'sha256': B}
        inputs = {'revision': REV, 'evidence': [one, two]}
        both, latest = [(0, 'author', [one]), (1, 'fixer', [two])], [(0, 'author', [one, two])]
        late = {A: (2, 0), B: (2, 0)}

        def reviewed(revision, count, evidence=()):
            return [(1, 'link', {'inspection': {'inputs': {'revision': revision, 'evidence': list(evidence)}}}, count, None)]
        for name, fields, reviews, production, facts, current, green in (
                ('the latest producer', {}, [], both, {}, ['one', 'two'], ['two']),
                ('observed too early', {}, [], latest, {'first_seen': {A: (0, 9), B: (1, 0)}}, ['two'], ['two']),
                ('another revision', {}, [], latest, {'revisions': {A: ['x', REV], B: [REV]}}, ['two'], ['two']),
                ('only the baseline', {}, [], latest, {'baselines': {A: ['base']}}, ['two'], ['two']),
                ('the baseline and the candidate', {}, [], latest, {'baselines': {A: ['base']}, 'revisions': {A: [REV]}},
                 ['one', 'two'], ['one', 'two']),
                ('reviewed again', {}, reviewed(REV, 1, [one]), both, {}, ['one', 'two'], ['one', 'two']),
                ('reviewed on other bytes', {}, reviewed(REV, 1, [{**one, 'sha256': B}]), both, {}, ['one', 'two'], ['two']),
                ('before a new candidate', {}, reviewed('x', 1), both, {}, [], []),
                ('since a new candidate', {}, reviewed('x', 1), both, {'first_seen': late}, ['one', 'two'], ['two']),
                ('a checklist', {'checklist': True}, reviewed('x', 1), latest, {'first_seen': late}, ['one', 'two'],
                 ['one', 'two']),
                ('the cumulative review', {'scope': 'cumulative'}, [], [], {}, ['one', 'two'], ['one', 'two'])):
            with self.subTest(name):
                facts = {'first_seen': {A: (1, 0), B: (1, 0)}, 'revisions': {}, 'baselines': {}, **facts}
                self.assertEqual(gate.candidate_evidence(review_fields(**fields), inputs, reviews, production,
                                                         boundary=(1, 0), **facts), (current, green))
        self.refuses('invalid_gate', gate.candidate_evidence, review_fields(), inputs, reviewed('x', 1), latest, late,
                     (0, 0), {}, {})

    def test_review_input_rules(self):
        inputs = {'artifact': []}
        linked = {'record': 'r', 'run': 'run', 'ticket': 't'}
        self.refuses_each('invalid_brief', lambda brief: gate.check_review_inputs(review_fields(), brief, inputs), linked,
                          {'record': 'x'}, {'run': 'x'}, {'ticket': 'x'})
        self.refuses('invalid_gate', gate.check_review_inputs, review_fields(gate='tests'), linked, inputs)
        gate.check_review_inputs(review_fields(gate='final', checklist=True), linked, inputs)
        for name, scope, executable in (('code', 'ticket', True), ('final', 'ticket', True), ('tests', 'slice-01', True),
                                        ('tests', 'plan', False), ('architecture', 'ticket', False)):
            self.assertEqual(gate.executable(review_fields(gate=name, scope=scope)), executable, name)

    def test_code_boundaries(self):
        """A changed candidate restarts its evidence, and a changed matrix of the reviewed scope its GREEN."""
        changed = {'revision': '2' * 40, 'artifact': [{'path': 't', 'sha256': A}], 'technical_artifact': 't'}
        same = {**changed, 'revision': REV}
        for name, scope, prior, before, seen, expected in (
                ('a changed candidate', 'ticket', ('code', 'ticket'), changed, B, (5, 1)),
                ('the same candidate', 'ticket', ('code', 'ticket'), same, B, (1, 1)),
                ('not a candidate', 'ticket', ('architecture', 'ticket'), changed, B, (1, 1)),
                ('a plan', 'cumulative', ('tests', 'plan'), changed, B, (1, 1)),
                ('a changed matrix', 'ticket', ('tests', 'ticket'), same, B, (1, 5)),
                ('the same matrix', 'ticket', ('tests', 'ticket'), same, A, (1, 1)),
                ('a first matrix', 'ticket', ('tests', 'ticket'), same, None, (1, 1)),
                ("a slice's matrix, for the whole", 'cumulative', ('tests', 'slice-01'), same, B, (1, 5)),
                ("another slice's matrix", 'slice-02', ('tests', 'slice-01'), same, B, (1, 1))):
            with self.subTest(name):
                self.assertEqual(gate.code_boundaries(
                    review_fields(scope=scope), dict(zip(('gate', 'scope'), prior)), before, {'revision': REV}, 4, 1, 1,
                    {prior[1]: seen} if seen else {}), expected)

    def test_producer_rules(self):
        self.refuses_each('invalid_round', lambda prior: gate.check_producer_order(prior, review_fields(), True),
                          {'record': 'r', 'round': 1}, {'round': 2}, {'record': 'x'})
        gate.check_producer_order({'record': 'r', 'round': 5}, review_fields(), False)
        item = {'role': 'author', 'attempt': 1}
        gate.require_superseded(item, [item, {'role': 'author', 'attempt': 2}])
        self.refuses('unaccepted_handoff', gate.require_superseded, item, [item, {'role': 'fixer', 'attempt': 2}])
        outcome = {'evidence': [{'sha256': A}, {'sha256': B}], 'progress': {'execution_proof': [B]}}
        self.assertEqual(gate.proven_evidence(outcome), [{'sha256': B}])
        self.assertEqual(gate.proven_evidence({'evidence': [{'sha256': A}]}), [{'sha256': A}])

    def test_producing_roles_and_production(self):
        self.refuses('invalid_round', gate.check_producing_roles, review_fields(checklist=True, gate='final'),
                     {'verifier', 'author'})
        gate.check_producing_roles(review_fields(checklist=True, gate='final'), {'verifier'})
        self.refuses('invalid_round', gate.check_producing_roles, review_fields(checklist=True), {'verifier'})
        self.refuses('unaccepted_handoff', gate.check_producing_roles, review_fields(), {'verifier'})
        gate.check_producing_roles(review_fields(scope='cumulative'), set())
        never = lambda: self.fail('predecessors are only resolved for test and documentation reviews')
        for production, tests in (({'x': 1}, None), (None, None), ({'x': 1}, {'x': 2})):
            self.refuses('invalid_gate', gate.check_production, review_fields(), production, tests, never)
        gate.check_production(review_fields(scope='cumulative'), {'x': 1}, None, never)
        gate.check_production(review_fields(), {'x': 1}, {'x': 1}, never)
        gate.check_production(review_fields(gate='tests'), 1, None, lambda: 1)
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
        # A renewal that counts no reports cannot say that one at its boundary came later.
        self.assertEqual(gate.evidence_start(2, 3, {'event': {'after_rounds': 3}}), (3, 1))
        self.assertEqual(gate.evidence_start(2, 3, {'event': {'after_rounds': 3, 'after_reports': 1}}), (3, 0, 1))

    def test_round_check_rules(self):
        gate.check_expected_binding(A)
        for binding in (None, 'x'):
            self.refuses('invalid_binding', gate.check_expected_binding, binding)
        self.refuses('stale_binding', gate.check_current_binding, review_fields(), B)
        self.refuses('invalid_brief', gate.check_linked, 'x', ['y'])
        self.refuses_each('invalid_evidence', lambda inputs: gate.check_review_evidence(inputs, False),
                          {'requirements': [1], 'artifact': [1], 'evidence': [1]}, {'requirements': []}, {'artifact': []},
                          {'evidence': []})
        gate.check_review_evidence({'requirements': [1], 'artifact': [1], 'evidence': []}, True)

    def test_ledger(self):
        good = {'assignment': 'a1', 'writer': 'w', 'role': 'author', 'attempt': 1}
        observed = []
        gate.check_ledger([good], observed.append)
        self.assertEqual(observed, [good])
        gate.check_ledger([good, {**good, 'assignment': 'a2', 'attempt': 2}], observed.append)
        for invalid, change in ((True, {'role': 'other'}), (True, {'assignment': None}), (True, {'writer': None}),
                                (True, {'writer': ' '}), (True, {'attempt': None}), (True, {'attempt': 0}),
                                (False, {'assignment': 'a2'}), (False, {'attempt': 2})):
            with self.subTest(change=change):
                refused = self.refuses('invalid_round', gate.check_ledger, [good, {**good, **change}], observed.append)
                self.assertIn('Malformed' if invalid else 'Duplicate', str(refused))
        self.refuses('invalid_round', gate.check_ledger, ['x'], observed.append)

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
        gate.check_latest_handoff('author', item, {'fresh-b'}, {'status': 'COMPLETE'}, A)
        for role, outcome in (('fresh-b', {'status': 'COMPLETE', 'verdict': 'REQUEST_CHANGES'}),
                              ('fresh-b', {'status': 'BLOCKED', 'verdict': 'APPROVED'}), ('author', {'status': 'BLOCKED'})):
            self.refuses('review_not_approved', gate.check_latest_handoff, role, item, {'fresh-b'}, outcome, A)


if __name__ == '__main__':
    unittest.main()
