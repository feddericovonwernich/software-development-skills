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
        model.require_on_route({'gate': 'final', 'scope': 'ticket', 'mode': 'light'}, {**ROUTE, 'mode': 'light'})
        for fields, route in (({'gate': 'inputs', 'scope': 'ticket', 'mode': 'full'}, ROUTE),
                              ({'gate': 'code', 'scope': 'ticket', 'mode': 'light'}, ROUTE),
                              ({'gate': 'final', 'scope': 'ticket', 'mode': 'full'}, ROUTE),
                              ({'gate': 'code', 'scope': 'slice-01', 'mode': 'full'}, ROUTE),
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
        model.require_review_input('src/a.py', 'a.py', 'src', ('src', 'a.py'), [])
        for path in ('code/round-01/author/attempt-01/outcome.md', 'review-control/x.json', 'feedback/a.md',
                     'code/round-01/round.md', 'produced.md'):
            parts = tuple(path.split('/'))
            parent = parts[-2] if len(parts) > 1 else ''
            with self.subTest(path=path), self.refused('invalid_manifest'):
                model.require_review_input(path, parts[-1], parent, parts, [{'path': 'produced.md'}])

    def test_evidence_roles_label_baseline_and_candidate_evidence(self):
        revision = 'f' * 40
        inputs = {'evidence': [{'path': 'base.log', 'sha256': SHA}, {'path': 'run.log', 'sha256': 'b' * 64},
                               {'path': 'other.log', 'sha256': 'c' * 64}],
                  'proof': {'baseline': 'red', 'baseline_evidence': 'base.log', 'behavior_evidence': 'run.log'},
                  'baseline_revision': revision, 'revision': 'e' * 40}
        observations = {'baselines': {}, 'revisions': {}, 'candidate_evidence': ['run.log', 'other.log'],
                        'green': ['run.log']}
        roles = model.evidence_roles({'gate': 'tests', 'scope': 'ticket'}, inputs, {}, observations,
                                     lambda observed, digest, rev: rev == revision)
        self.assertEqual(roles, {
            'base.log': f'Predecessor {revision} (red): baseline',
            'run.log': f"Candidate {'e' * 40}: behavior",
            'other.log': f"Eligible for replay on {'e' * 40}; not setup or behavior proof",
        })
        self.assertEqual(model.evidence_roles({'gate': 'code', 'scope': 'ticket'}, {**inputs, 'revision': None}, {},
                                              observations, lambda *_: True), {})

    def test_attempts_are_positive_integers(self):
        model.require_attempt(1)
        for attempt in (0, -1, '1', 1.0):
            with self.subTest(attempt=attempt), self.refused('invalid_attempt'):
                model.require_attempt(attempt)

    def test_a_round_refuses_preflight_and_checklist_production(self):
        model.require_assignable({'gate': 'code'}, 'author')
        model.require_assignable({'gate': 'final', 'checklist': True}, 'verifier')
        with self.refused('invalid_round', 'Preflight'):
            model.require_assignable({'gate': 'inputs'}, 'verifier')
        with self.refused('invalid_round', 'checklist'):
            model.require_assignable({'gate': 'final', 'checklist': True}, 'fixer')

    def test_no_producer_dispatches_on_the_cumulative_review(self):
        # It approves the last GREEN slice candidate (ADR-026); before #186 admission refused it as a missing tests
        # decision (Astra review of #186).
        model.require_assignable({'gate': 'code', 'scope': 'cumulative'}, 'verifier')
        for role in ('author', 'fixer'):
            with self.subTest(role=role), self.refused('invalid_round', 'cumulative'):
                model.require_assignable({'gate': 'code', 'scope': 'cumulative'}, role)

    def test_ledger_entries_are_well_formed(self):
        entry = {'assignment': 'a1', 'writer': 'w1', 'role': 'author', 'attempt': 1, 'sha256': SHA}
        model.check_ledger_entry(entry)
        for changed in ({'role': 'planner'}, {'attempt': 0}, {'sha256': 'A' * 64}, {'writer': 3}):
            with self.subTest(changed=changed), self.refused('invalid_round'):
                model.check_ledger_entry({**entry, **changed})
        with self.refused('invalid_component'):
            model.check_ledger_entry({**entry, 'writer': '../w'})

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
        self.assertFalse(model.needs_approved_tests('final', 'fixer'))


if __name__ == '__main__':
    unittest.main()
