"""The GateRound model decides the gate sequence, staged proof and renewals."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, REV, route_event, FailureCase


def proof(baseline=True, classification='red'):
    names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
    value = {f'{name}_status': 'passed' for name in names}
    value.update({f'{name}_evidence': f'{name}.log' for name in names})
    if baseline:
        value['baseline'] = classification
    return value


class GateTest(FailureCase):
    def test_brief_and_route_checks(self):
        opened = {'record': 'r', 'run': 'run', 'ticket': 't'}
        gate.check_brief_pin({**opened, 'rounds': []}, opened)
        self.refuses('invalid_gate', gate.check_brief_pin, {**opened, 'rounds': None}, opened)
        gate.check_round_record({'record': 'r'}, 'r')
        self.refuses('invalid_gate', gate.check_round_record, {'record': 'other'}, 'r')
        ref = {'path': 'p'}
        self.assertEqual(gate.superseded_decisions({'renewals': [{'decisions': [ref]}]}), {'p': {'decisions': [ref]}})
        self.refuses('invalid_gate', gate.check_history_settled, [{'held': True}], [])
        self.refuses('invalid_gate', gate.check_history_settled, [], [{'code': 'x'}])
        self.refuses('invalid_gate', gate.active_route, {'routes': []}, {})
        light = route_event(mode='light')
        self.refuses('invalid_gate', gate.active_route, {'routes': [light]}, {('code', 'ticket'): 1})
        self.assertIs(gate.active_route({'routes': [light]}, {('final', 'ticket'): 1}), light)

    def test_proof(self):
        inputs = {'evidence': [{'path': f'{n}.log'} for n in ('baseline_setup', 'baseline')], 'proof': proof()}
        gate.check_proof(inputs, True)
        self.refuses('invalid_gate', gate.check_proof, {**inputs, 'proof': proof(classification='not_applicable')}, True)
        gate.check_proof({**inputs, 'proof': proof(classification='not_applicable')}, True, staged=True)
        self.refuses('invalid_gate', gate.check_proof, {**inputs, 'evidence': []}, True)

    def test_matches_baseline(self):
        fields = {'baselines': {A: ['base']}, 'revisions': {A: [REV], B: [REV]}}
        self.assertTrue(gate.matches_baseline(fields, A, 'base'))
        self.assertFalse(gate.matches_baseline(fields, B, 'base'))
        self.assertTrue(gate.matches_baseline(fields, C, 'base'))

    def test_renewed(self):
        old = {'gate': 'documentation', 'scope': 'ticket', 'round': 1, 'binding': A}
        self.assertFalse(gate.renewed(old, {'round': 1}, {}))
        self.assertTrue(gate.renewed(old, {'round': 2}, {}))
        plan = {**old, 'gate': 'tests', 'scope': 'plan'}
        self.assertTrue(gate.renewed(plan, {'round': 2, 'binding': A}, {}))
        architecture = {**old, 'gate': 'architecture', 'inspection': {'inputs': {'artifact': [{'path': 'h', 'sha256': A}],
                                                                             'technical_artifact': 'h'}}}
        unchanged = {'round': 2, 'inspection': architecture['inspection']}
        self.assertFalse(gate.renewed(architecture, unchanged, {'after_rounds': 1}))
        corrected = {'round': 2, 'first_seen': {}, 'production_evidence': [(1, 'fixer', [])],
                     'inspection': {'inputs': {'artifact': [{'path': 'h', 'sha256': B}], 'technical_artifact': 'h',
                                               'evidence': []}}}
        self.assertTrue(gate.renewed(architecture, corrected, {'after_rounds': 1}))

    def test_gate_sequence(self):
        self.assertEqual(gate.gate_sequence({}, 'light', None), [('final', 'ticket')])
        self.assertEqual(gate.gate_sequence({}, 'full', None, docs=True),
                         [('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket'), ('documentation', 'ticket')])
        self.refuses('invalid_gate', gate.gate_sequence, {}, 'full', None, staged=True)
        plan = lambda key: {'inspection': {'inputs': {'slices': ['slice-01']}}}
        self.assertEqual(gate.gate_sequence({('tests', 'plan'): 1}, 'full', None, staged=True, plan=plan),
                         [('architecture', 'ticket'), ('tests', 'plan'), ('tests', 'slice-01'), ('code', 'slice-01'),
                          ('code', 'cumulative')])
        self.refuses('invalid_gate', gate.gate_sequence, {('tests', 'plan'): 1, ('code', 'slice-02'): 1}, 'full', None,
                     staged=True, plan=plan)
        self.assertEqual(gate.gate_sequence({}, 'full', ('architecture', 'ticket'), staged=True)[0],
                         ('architecture', 'ticket'))

    def test_renewal_rules(self):
        self.assertEqual(gate.renewal_start({('tests', 'ticket'): [(None, {'after_rounds': 3})]}, ('tests', 'ticket')), 3)
        self.assertEqual(gate.renewal_start({}, ('tests', 'ticket')), 0)
        self.refuses('invalid_gate', gate.check_correctable, {'checklist': True, 'mode': 'light'}, False)
        self.refuses('invalid_gate', gate.check_correctable, {'checklist': False, 'mode': 'light'}, True)
        ordered = [('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket')]
        self.assertEqual(gate.affected_keys(True, None, 'full', 'ticket'), ([('architecture', 'ticket')], None))
        self.assertEqual(gate.affected_keys(False, ordered, 'full', 'ticket'), (ordered[1:], ('tests', 'ticket')))
        self.refuses('invalid_gate', gate.affected_keys, False, ordered, 'full', 'plan')
        self.refuses('invalid_gate', gate.check_renewable, True, False, None, set())
        self.refuses('invalid_gate', gate.check_renewable, False, True, ('tests', 'ticket'), {('architecture', 'ticket')})
        self.assertEqual(gate.frozen_keys('light'), {('final', 'ticket')})
        self.refuses('invalid_gate', gate.check_correction_complete, 1, {'after_rounds': 2})

    def test_held_prerequisites(self):
        states = [{'prerequisite': 'p1', 'held': True, 'unknown': False},
                  {'prerequisite': 'p2', 'held': True, 'unknown': True},
                  {'prerequisite': 'p3', 'held': False, 'unknown': False}]
        self.assertEqual(gate.held_prerequisites(states, [{'code': 'retry_unknown'}]), {'p1', 'p2'})
        self.assertEqual(gate.held_prerequisites(states, [], slot='p1'), {'p2'})
        self.refuses('invalid_gate', gate.held_prerequisites, states, [{'code': 'retry_invalid'}])

    def test_lane_may_proceed_asks_its_dependencies_only_while_held(self):
        held = [{'prerequisite': 'p1', 'held': True, 'unknown': False}]
        asked = []

        def dependencies():
            asked.append(True)
            yield 'p2'
            yield 'p1'
            raise AssertionError('Read past the held dependency')

        gate.check_lane_may_proceed([], [], dependencies)
        self.assertEqual(asked, [])
        self.refuses('invalid_gate', gate.check_lane_may_proceed, held, [], dependencies)
        gate.check_lane_may_proceed(held, [], lambda: iter(['p2']))
        gate.check_lane_may_proceed(held, [], dependencies, slot='p1')

    def test_paths_and_targets(self):
        gate.check_active_path(route_event(), 'full', 'full')
        self.refuses('invalid_gate', gate.check_active_path, route_event(checklist=True), 'full', 'full')
        # Compared as a boolean, without relying on validate_history to have forced one.
        gate.check_active_path(route_event(checklist=None), 'full', 'full')
        gate.check_active_path(route_event(mode='light', checklist=1), 'checklist', 'light')
        keys = [('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket')]
        self.assertEqual(gate.sequence_prefix(keys, ('code', 'ticket')), keys[:2])
        self.refuses('invalid_gate', gate.sequence_prefix, keys, ('final', 'ticket'))
        latest = {('tests', 'ticket'): (1, 'link', 0, A)}
        self.assertEqual(gate.current_target(keys, latest, ('tests', 'ticket'), 'link', A), keys[:2])
        self.refuses('invalid_gate', gate.current_target, keys, latest, ('tests', 'ticket'), 'link', B)
        self.assertEqual(gate.current_target(keys, latest, ('tests', 'ticket'), None, None, producing=True), keys[:2])
        previous = {'path': 'p', 'binding': A, 'assignments': []}
        gate.check_predecessor_approvals({'prerequisites': {'p': {'binding': A, 'verdicts': []}}}, previous)
        self.refuses('invalid_gate', gate.check_predecessor_approvals, {'prerequisites': {}}, previous)
        self.assertEqual(gate.path_mode({'checklist': True, 'mode': 'light'}), 'checklist')
        self.assertEqual(gate.path_mode({'mode': 'full'}), 'full')

    def test_verify_sequence(self):
        architecture = {'mode': 'full', 'prerequisites': {}, 'inspection': {'inputs': {}}, 'assignments': [],
                        'binding': A}
        tests = {'mode': 'full', 'binding': B, 'assignments': [{'outcome_sha256': C}], 'baselines': {}, 'revisions': {},
                 'prerequisites': {'arch': {'binding': A, 'verdicts': []}},
                 'inspection': {'inputs': {'baseline_revision': REV, 'proof': proof(),
                                           'evidence': [{'path': 'baseline_setup.log', 'sha256': A},
                                                        {'path': 'baseline.log', 'sha256': C}]}}}
        latest = {('architecture', 'ticket'): (1, 'arch', 0, A), ('tests', 'ticket'): (1, 'tests', 1, B)}
        rounds = {'arch': architecture, 'tests': tests}
        verified = gate.verify_sequence(latest, {}, list(latest), {}, 'full', 'full',
                                        review=lambda link, digest: dict(rounds[link]), commit=lambda revision: revision)
        self.assertEqual(list(verified), list(latest))
        self.refuses('invalid_gate', gate.verify_sequence, latest, {}, list(latest), {}, 'full', 'full',
                     review=lambda link, digest: dict(rounds[link]), commit=lambda revision: None)
        self.refuses('invalid_gate', gate.verify_sequence, latest, {}, list(latest), {}, 'light', 'light',
                     review=lambda link, digest: dict(rounds[link]), commit=lambda revision: revision)
        self.refuses('invalid_gate', gate.verify_sequence, {}, {}, list(latest), {}, 'full', 'full',
                     review=None, commit=None)


if __name__ == '__main__':
    unittest.main()
