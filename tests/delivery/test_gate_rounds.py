"""The GateRound model decides rounds and the delivery route: history, ordinals, decisions and admission."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, link, route_event, brief, FailureCase


class RouteHistoryTest(FailureCase):
    def test_valid_history_returns_frozen_approvals(self):
        rounds = [link('tests'), link('code')]
        ref = {'path': rounds[0], 'binding': A, 'verdicts': [B]}
        history = brief(rounds, [route_event()], [{'after_rounds': 1, 'reason': 'Fix', 'architecture_drift': False,
                                                  'test_correction': True, 'correction_scope': 'ticket',
                                                  'decisions': [ref]}])
        self.assertEqual(gate.validate_history(history), {rounds[0]: ref})

    def test_history_refusals(self):
        self.refuses('invalid_route', gate.validate_history, {'rounds': []})
        self.refuses('invalid_route', gate.validate_history, brief([link('code')]))
        self.assertEqual(gate.validate_history(brief([link('inputs')])), {})
        self.refuses('invalid_route', gate.validate_history, brief(routes=[route_event(after=3)]))
        self.refuses('invalid_report', gate.validate_history, brief(reports={}))
        downgrade = [route_event(), route_event(mode='light')]
        self.assertIn('downgrade', str(self.refuses('invalid_route', gate.validate_history, brief(routes=downgrade))))
        lost = [route_event(predecessor='present', staged=True), route_event(staged=True)]
        self.refuses('invalid_route', gate.validate_history, brief(routes=lost))

    def test_correction_scope_must_match_the_frozen_decision(self):
        rounds = [link('code')]
        ref = {'path': rounds[0], 'binding': A, 'verdicts': [B]}
        renewal = {'after_rounds': 1, 'reason': 'Fix', 'architecture_drift': False, 'test_correction': True,
                   'correction_scope': 'ticket', 'decisions': [ref]}
        self.refuses('invalid_route', gate.validate_history, brief(rounds, [route_event()], [renewal]))

    def test_route_change_appends_only_what_changes(self):
        history = brief(routes=[route_event()])
        self.assertIsNone(gate.route_change(history, 'full', False, 'Same', factory_run=None))
        change = gate.route_change(history, 'full', False, 'Stage', factory_run=None, staged=True)
        self.assertEqual((change['staged'], change['after_rounds'], change['reason']), (True, 0, 'Stage'))
        self.assertNotIn('replacements', change)

    def test_route_change_freezes_replacements_only_with_renewals(self):
        history = brief(routes=[route_event(mode='light')], renewals=[{'decisions': []}])
        asked = []
        change = gate.route_change(history, 'full', False, 'Escalate', factory_run=None,
                                   replacements=lambda previous: asked.append(previous) or {'x': 1})
        self.assertEqual((change['replacements'], asked), ({'x': 1}, [history['routes'][0]]))

    def test_route_change_refusals(self):
        self.refuses('invalid_route', gate.route_change, brief(routes=[route_event()]), 'light', False, 'r',
                     factory_run=None)
        self.refuses('invalid_route', gate.route_change, brief([link('inputs')]), 'full', False, 'r', factory_run='f')
        self.refuses('invalid_route', gate.route_change, brief(), 'light', False, 'r', factory_run=None, staged=True)
        planning = brief(planning={'role': 'Integration checklist', 'replay_required': False})
        self.refuses('invalid_route', gate.route_change, planning, 'light', False, 'r', factory_run=None)
        absent = gate.route_change(brief(), 'light', False, 'r', factory_run=None, predecessor='absent')
        self.assertEqual((absent['mode'], absent['staged'], absent['predecessor']), ('full', True, 'absent'))


class RoundTest(FailureCase):
    def test_accepted_inputs_and_historical_snapshots(self):
        fields = {'binding': A, 'assignments': [{'outcome_sha256': B}, {}, {'outcome_sha256': C}]}
        current = gate.accepted_inputs(fields)
        self.assertEqual(current, {'binding': A, 'verdicts': [B, C]})
        self.assertTrue(gate.historical_inputs({'binding': A, 'verdicts': [C]}, current))
        self.assertFalse(gate.historical_inputs({'binding': A, 'verdicts': [C, B]}, current))

    def test_ordinals_increase_within_gate_and_scope(self):
        latest = {}
        gate.check_ordinal(latest, {'gate': 'code', 'scope': 'ticket', 'round': 1})
        gate.check_ordinal(latest, {'gate': 'tests', 'scope': 'ticket', 'round': 1})
        self.refuses('invalid_round', gate.check_ordinal, latest, {'gate': 'code', 'scope': 'ticket', 'round': 1})

    def test_record_decision(self):
        prior = {}
        gate.record_decision(prior, {}, 'one', {'binding': A, 'assignments': []})
        self.assertEqual(prior, {})
        self.refuses('invalid_round', gate.record_decision, prior, {'one': {}}, 'one', {})
        fields = {'manifest': 'm', 'prerequisites': {}, 'binding': A, 'assignments': [{'outcome_sha256': B}]}
        gate.record_decision(prior, {}, 'one', fields)
        self.assertEqual(prior, {'one': {'binding': A, 'verdicts': [B]}})
        self.refuses('invalid_round', gate.record_decision, prior, {}, 'two', {**fields, 'prerequisites': {}})
        frozen = {'two': {'path': 'two', 'binding': C, 'verdicts': []}}
        self.refuses('invalid_round', gate.record_decision, prior, frozen, 'two',
                     {**fields, 'prerequisites': {'one': {'binding': A, 'verdicts': [B]}}})

    def test_round_requests(self):
        self.refuses('invalid_manifest', gate.check_round_request, None, 'd', manifest='m', draft='i')
        self.refuses('invalid_binding', gate.check_round_request, 'A' * 64, 'd', manifest=None, draft=None)
        self.refuses('invalid_decision', gate.check_round_request, A, ' ', manifest=None, draft=None)
        gate.check_round_request(A, 'd', manifest=None, draft=None)
        self.refuses('invalid_round', gate.check_checklist_round, 'code')
        self.refuses('invalid_brief', gate.check_brief_record, {'record': 'r', 'rounds': None}, 'r')
        self.refuses('round_exists', gate.check_unregistered, ['x'], 'x')

    def test_admit_round(self):
        self.refuses('invalid_route', gate.admit_round, 'inputs', 'ticket', 'full', False, retained=True, brief=brief())
        gate.admit_round('inputs', 'ticket', 'full', False, retained=False, brief=brief())
        self.refuses('invalid_route', gate.admit_round, 'final', 'ticket', 'full', False, retained=False, brief=brief())
        self.refuses('invalid_route', gate.admit_round, 'code', 'plan', 'full', False, retained=False, brief=brief())
        gate.admit_round('tests', 'slice-01', 'full', False, retained=False, brief=brief())
        whole = brief([link('tests')], [route_event()])
        self.refuses('invalid_route', gate.admit_round, 'tests', 'plan', 'full', False, retained=False, brief=whole)

    def test_staged_scope_and_planned_slice(self):
        self.refuses('invalid_route', gate.check_staged_scope, {'staged': True}, 'code', 'ticket')
        gate.check_staged_scope({'staged': True}, 'architecture', 'ticket')
        plan = {'inspection': {'inputs': {'slices': ['slice-01']}}}
        gate.check_planned_slice('slice-01', plan)
        self.refuses('invalid_gate', gate.check_planned_slice, 'slice-02', plan)


if __name__ == '__main__':
    unittest.main()
