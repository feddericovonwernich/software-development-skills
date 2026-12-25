"""Dispatch preparation.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest
from factorylib.delivery import assignment as model


ROUTE = {'mode': 'full', 'checklist': False, 'staged': False, 'docs_required': True}


class DispatchPreparationTest(ModelTest):
    def test_the_round_must_be_registered_in_the_pinned_brief(self):
        opened = {'record': 'r', 'run': 'u', 'ticket': 't'}
        brief = {**opened, 'rounds': ['/round.md'], 'routes': [ROUTE]}
        model.require_registered_round(brief, opened, '/round.md')
        for changed in ({'rounds': []}, {'routes': []}, {'run': 'other'}):
            with self.refused('invalid_brief'):
                model.require_registered_round({**brief, **changed}, opened, '/round.md')

    def test_the_round_must_follow_the_active_route(self):
        model.require_on_route({'gate': 'code', 'scope': 'ticket', 'mode': 'full'}, ROUTE)
        model.require_on_route({'gate': 'documentation', 'scope': 'ticket', 'mode': 'full'}, ROUTE)
        model.require_on_route({'gate': 'final', 'scope': 'ticket', 'mode': 'light'}, {**ROUTE, 'mode': 'light'})
        model.require_on_route({'gate': 'final', 'scope': 'ticket', 'mode': 'full', 'checklist': True},
                               {**ROUTE, 'checklist': True})
        for fields, route in (({'gate': 'inputs', 'scope': 'ticket', 'mode': 'full'}, ROUTE),
                              ({'gate': 'code', 'scope': 'ticket', 'mode': 'light'}, ROUTE),
                              ({'gate': 'final', 'scope': 'ticket', 'mode': 'full'}, ROUTE),
                              ({'gate': 'code', 'scope': 'slice-01', 'mode': 'full'}, ROUTE),
                              ({'gate': 'code', 'scope': 'ticket', 'mode': 'full', 'checklist': True}, ROUTE),
                              ({'gate': 'documentation', 'scope': 'ticket', 'mode': 'full'},
                               {**ROUTE, 'docs_required': False})):
            with self.subTest(fields=fields), self.refused('invalid_route'):
                model.require_on_route(fields, route)

    def test_producers_open_after_their_prerequisites(self):
        rounds = ['/a', '/b', '/c']
        model.require_after_prerequisites({'/a': {}, '/b': {}}, rounds, '/c')
        with self.refused('invalid_gate', 'after its prerequisites'):
            model.require_after_prerequisites({'/c': {}}, rounds, '/b')
        model.require_after_tests({'path': '/a'}, rounds, '/b')
        with self.refused('invalid_gate', 'approved tests'):
            model.require_after_tests({'path': '/c'}, rounds, '/b')
        with self.refused('invalid_gate'):
            model.require_after_tests({'path': '/a'}, rounds, '/d')

    def test_review_inputs_exclude_workflow_history(self):
        for path in ('src/a.py', 'src/outcome.md', 'code/round-01/author/attempt-01/result.log'):
            parts = tuple(path.split('/'))
            model.require_review_input(path, parts[-1], parts[-2], parts, [{'path': 'produced.md'}])
        for path in ('code/round-01/author/attempt-01/outcome.md', 'review-control/x.json', 'feedback/a.md',
                     'code/round-01/round.md', 'produced.md'):
            parts = tuple(path.split('/'))
            parent = parts[-2] if len(parts) > 1 else ''
            with self.subTest(path=path), self.refused('invalid_manifest'):
                model.require_review_input(path, parts[-1], parent, parts, [{'path': 'produced.md'}])

    def test_evidence_roles_label_baseline_and_candidate_evidence(self):
        baseline, candidate, slice_revision = 'f' * 40, 'e' * 40, 'd' * 40
        base, run, other = ({'path': f'{name}.log', 'sha256': digest * 64}
                            for name, digest in (('base', 'a'), ('run', 'b'), ('other', 'c')))
        inputs = {'evidence': [base, other, run], 'baseline_revision': baseline, 'revision': candidate,
                  'proof': {'baseline': 'red', 'baseline_evidence': 'base.log', 'behavior_evidence': 'run.log'}}
        prior = {'inspection': {'inputs': {**inputs, 'revision': slice_revision, 'baseline_revision': slice_revision}}}
        observed = {'candidate_evidence': ['run.log', 'other.log'], 'green': ['run.log']}
        replay = {'other.log': f'Eligible for replay on {candidate}; not setup or behavior proof'}
        red = {'base.log': f'Predecessor {baseline} (red): baseline'}
        tests, code = {'gate': 'tests', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'}
        for name, fields, changed, verified, observations, roles in (
                ('baseline', tests, {}, {}, {}, red),
                ('candidate', tests, {}, {}, observed, {**red, **replay, 'run.log': f'Candidate {candidate}: behavior'}),
                ('recorded candidate', code, {'proof': None}, {}, {**observed, 'revisions': {run['sha256']: [candidate]}},
                 {**replay, 'run.log': f'Candidate {candidate}: recorded observation'}),
                ('no candidate revision', code, {'revision': None}, {}, observed, {}),
                ('no baseline revision', tests, {'baseline_revision': None}, {}, {}, {}),
                ('unknown classification', tests, {'proof': {**inputs['proof'], 'baseline': 'green'}}, {}, {}, {}),
                ('tests plan', {**tests, 'scope': 'plan'}, {}, {}, {}, {}),
                # A verified slice's own review matched its baseline already.
                ('approved tests', code, {}, {('tests', 'slice-01'): prior}, {},
                 {'base.log': f'Predecessor {slice_revision} (red): baseline'}),
                ('approved plan', code, {}, {('tests', 'plan'): prior}, {}, {}),
                ('approved code', code, {}, {('code', 'slice-01'): prior}, {}, {}),
                ('recorded baseline', code, {}, {}, {'baselines': {SHA: [None, 'main', baseline]}},
                 {'base.log': f'Predecessor {baseline} (recorded baseline check)'})):
            with self.subTest(name):
                self.assertEqual(model.evidence_roles(
                    fields, {**inputs, **changed}, verified,
                    {'baselines': {}, 'revisions': {}, 'candidate_evidence': [], 'green': [], **observations},
                    lambda observations, digest, revision: revision != slice_revision), roles)

    def test_the_designated_artifact_is_labelled_by_its_digest(self):
        inputs = {'artifact': [{'path': 'other.md', 'sha256': 'b' * 64}, {'path': 'design.md', 'sha256': SHA}]}
        self.assertEqual(model.artifact_roles(inputs), {})
        (path, label), = model.artifact_roles({**inputs, 'technical_artifact': 'design.md'}).items()
        self.assertEqual(path, 'design.md')
        self.assertIn(SHA, label)

    def test_attempts_are_positive_integers(self):
        model.require_attempt(1)
        for attempt in (0, -1, '1', 1.0):
            with self.subTest(attempt=attempt), self.refused('invalid_attempt'):
                model.require_attempt(attempt)

    def test_a_round_refuses_preflight_checklist_and_cumulative_production(self):
        model.require_assignable({'gate': 'code'}, 'author')
        model.require_assignable({'gate': 'final', 'checklist': True}, 'verifier')
        with self.refused('invalid_round', 'Preflight'):
            model.require_assignable({'gate': 'inputs'}, 'verifier')
        with self.refused('invalid_round', 'checklist'):
            model.require_assignable({'gate': 'final', 'checklist': True}, 'fixer')
        # The cumulative review approves the last GREEN slice candidate (ADR-026); before #186 admission refused it as
        # a missing tests decision (Astra review of #186).
        model.require_assignable({'gate': 'code', 'scope': 'cumulative'}, 'verifier')
        for role in ('author', 'fixer'):
            with self.subTest(role=role), self.refused('invalid_round', 'cumulative'):
                model.require_assignable({'gate': 'code', 'scope': 'cumulative'}, role)

    def test_ledger_entries_are_well_formed(self):
        entry = {'assignment': 'a1', 'writer': 'w1', 'role': 'author', 'attempt': 1, 'sha256': SHA}
        model.check_ledger_entry(entry)
        with self.refused('invalid_round'):
            model.check_ledger_entry('a1')
        for changed in ({'role': 'planner'}, {'attempt': 0}, {'attempt': True}, {'sha256': 'A' * 64}, {'sha256': None},
                        {'writer': 3}, {'assignment': 3}):
            with self.subTest(changed=changed), self.refused('invalid_round'):
                model.check_ledger_entry({**entry, **changed})
        for name in ('assignment', 'writer'):
            with self.subTest(name=name), self.refused('invalid_component'):
                model.check_ledger_entry({**entry, name: '../w'})

    def test_an_assignment_or_lane_attempt_registers_once(self):
        ledger = [{'assignment': 'a1', 'role': 'author', 'attempt': 1}]
        model.require_new_assignment(ledger, 'a2', 'author', 2)
        with self.refused('assignment_exists'):
            model.require_new_assignment(ledger, 'a1', 'fixer', 1)
        with self.refused('assignment_exists'):
            model.require_new_assignment(ledger, 'a2', 'author', 1)

    def test_which_producers_bind_approvals(self):
        self.assertTrue(model.needs_approved_inputs('tests', 'author'))
        self.assertTrue(model.needs_approved_inputs('documentation', 'fixer'))
        self.assertFalse(model.needs_approved_inputs('tests', 'verifier'))
        self.assertFalse(model.needs_approved_inputs('code', 'author'))
        self.assertTrue(model.needs_approved_tests('code', 'fixer'))
        self.assertFalse(model.needs_approved_tests('code', 'verifier'))
        self.assertFalse(model.needs_approved_tests('final', 'fixer'))


if __name__ == '__main__':
    unittest.main()
