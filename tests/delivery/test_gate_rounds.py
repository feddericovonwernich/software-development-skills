"""The GateRound model decides rounds and the delivery route: history, ordinals, decisions and admission."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, link, route_event, brief, FailureCase


class RouteHistoryTest(FailureCase):
    ROUNDS = [link('architecture'), link('tests'), link('slice-01', root='/run/rounds/tests'),
              link('slice-01', root='/run/rounds/code')]

    def reference(self, index, **changes):
        return {'path': self.ROUNDS[index], 'binding': A, 'verdicts': [B], **changes}

    def correction(self, index=1, **changes):
        """A correction of the approved ticket tests after every round, or with another index of that decision."""
        return {'after_rounds': 4, 'reason': 'Fix', 'architecture_drift': False, 'test_correction': True,
                'correction_scope': 'ticket', 'decisions': [self.reference(index)], **changes}

    def history(self, **changes):
        return {**brief(self.ROUNDS, [route_event()]), **changes}

    def test_valid_history_returns_frozen_approvals(self):
        replaced = [route_event(mode='light'), route_event(after=1, replacements={self.ROUNDS[0]: self.reference(0)})]
        self.assertEqual(gate.validate_history(self.history(routes=replaced, renewals=[self.correction()])),
                         {self.ROUNDS[0]: self.reference(0), self.ROUNDS[1]: self.reference(1)})
        self.assertEqual(gate.validate_history(brief([link('inputs')])), {})

    def test_histories_and_events_are_well_formed(self):
        self.refuses_each('invalid_route', gate.validate_history, brief(), {'rounds': None}, {'routes': {}},
                          {'renewals': {}}, {'owner': None}, {'owner': ' '}, message='Missing delivery owner')
        self.refuses_each('invalid_route', gate.validate_history, self.history(), {'routes': []}, {'rounds': [1]},
                          message='Missing route for registered rounds')
        broken = ({'after_rounds': None}, {'after_rounds': 5}, {'reason': None}, {'reason': ' '})
        for name, event, flag in (('routes', route_event(), 'staged'),
                                  ('renewals', self.correction(), 'architecture_drift')):
            self.refuses_each('invalid_route', gate.validate_history, self.history(**{name: [event]}), {name: ['x']},
                              {name: [{**event, 'after_rounds': 4}, {**event, 'after_rounds': 3}]},
                              *({name: [{**event, **change}]} for change in (*broken, {flag: None})),
                              message='Invalid route or renewal event')

    def test_report_positions_never_decrease_or_pass_the_rounds(self):
        self.refuses_each('invalid_report', gate.validate_history,
                          self.history(reports=[{}, {'after_rounds': 0}, {'after_rounds': 4}, {'after_rounds': 4}]),
                          {'reports': {}}, {'reports': ['x']}, {'reports': [{'after_rounds': '1'}]},
                          {'reports': [{'after_rounds': 5}]},
                          {'reports': [{'after_rounds': 1}, {'after_rounds': 3}, {'after_rounds': 2}]})

    def test_a_renewal_follows_exactly_the_reports_of_its_rounds(self):
        def check(renewals, positions=(1, 2, 3)):
            reports = [{'after_rounds': position} for position in positions]
            gate.validate_history(self.history(reports=reports, renewals=[
                self.correction(after_rounds=after, **({} if count is None else {'after_reports': count}))
                for after, count in renewals]))
        for valid in ([(2, 1)], [(2, 2)], [(3, 3)], [(2, 1), (2, 2)], [(2, 2), (2, 2)], [(2, None), (2, 1)]):
            with self.subTest(valid=valid):
                check(valid)
        for invalid in ([(2, 0)], [(2, 3)], [(4, 4)], [(2, '1')], [(2, 2), (2, 1)], [(2, None), (2, 3)]):
            with self.subTest(invalid=invalid):
                self.assertIn('report boundary', str(self.refuses('invalid_route', check, invalid)))
        check([(2, 0)], positions=(4,))

    def test_each_route_continues_the_one_before(self):
        light, full, staged = route_event(mode='light'), route_event(), route_event(staged=True)
        docs, replay = route_event(docs_required=True), route_event(replay_required=True)
        present, absent = route_event(predecessor='present'), route_event(predecessor='absent', staged=True)
        checklist = route_event(mode='light', checklist=True)
        predecessor, downgrade = 'predecessor assessment', 'delivery route or downgrade'
        for routes, message in (
                ([light, light], None), ([light, full], None), ([full, staged], None), ([full, docs], None),
                ([checklist, checklist], None), ([full, present], None), ([absent, absent], None),
                ([route_event(predecessor='unknown')], predecessor),
                ([{**checklist, 'predecessor': 'present'}], predecessor),
                ([route_event(predecessor='absent')], predecessor),
                ([present, full], predecessor), ([absent, {**absent, 'predecessor': 'present'}], predecessor),
                ([route_event(mode='other')], downgrade),
                ([{**staged, 'mode': 'light'}], downgrade), ([{**docs, 'mode': 'light'}], downgrade),
                ([{**staged, 'checklist': True}], downgrade), ([light, checklist], downgrade),
                ([full, light], downgrade), ([staged, full], downgrade), ([docs, full], downgrade),
                ([replay, full], downgrade)):
            with self.subTest(routes=routes):
                if message:
                    refused = self.refuses('invalid_route', gate.validate_history, brief(routes=routes))
                    self.assertIn(message, str(refused))
                else:
                    gate.validate_history(brief(routes=routes))

    def test_a_route_freezes_only_earlier_decisions(self):
        def check(route):
            gate.validate_history(self.history(routes=[route]))
        valid = route_event(after=1, replacements={self.ROUNDS[0]: self.reference(0)})
        self.refuses_each('invalid_route', check, valid, {'replacements': []}, message='Invalid route replacements')
        self.refuses_each('invalid_route', check, valid, {'after_rounds': 0}, message='Invalid superseded decision')
        self.refuses_each('invalid_route', check, valid, {'replacements': {self.ROUNDS[0]: {}}},
                          message='Invalid renewal approval reference')

    def test_a_renewal_names_the_approvals_it_supersedes(self):
        def check(event):
            gate.validate_history(self.history(renewals=[event]))
        drift = self.correction(0, architecture_drift=True, test_correction=False, correction_scope=None)
        self.refuses_each('invalid_route', check, drift, {'architecture_drift': False}, {'decisions': 'x'},
                          {'decisions': []}, message='Missing renewal decisions')
        self.refuses_each('invalid_route', check, drift, {'correction_scope': 'ticket'}, message='Unexpected')
        self.refuses_each('invalid_route', check, drift, {'decisions': ['x']}, {'after_rounds': 0},
                          *({'decisions': [self.reference(0, **change)]} for change in (
                              {'verdicts': {B: 1}}, {'verdicts': []}, {'verdicts': ['x']}, {'binding': None})),
                          message='Invalid renewal approval reference')
        unrouted = brief([link('inputs')], renewals=[{**drift, 'after_rounds': 1, 'decisions': [
            self.reference(0, path=link('inputs'))]}])
        self.assertIn('Missing renewal decisions', str(self.refuses('invalid_route', gate.validate_history, unrouted)))
        conflicting = self.history(renewals=[drift, {**drift, 'decisions': [self.reference(0, verdicts=[C])]}])
        self.assertIn('Conflicting', str(self.refuses('invalid_route', gate.validate_history, conflicting)))

    def test_a_correction_scope_matches_the_frozen_decision(self):
        def check(event):
            gate.validate_history(self.history(renewals=[event]))
        both = {'architecture_drift': True, 'decisions': [self.reference(0), self.reference(1)]}
        check(self.correction(**both))
        self.refuses_each('invalid_route', check, self.correction(), {'correction_scope': None},
                          {'correction_scope': 'slice-1'}, message='Missing or invalid correction scope')
        self.refuses_each('invalid_route', check, self.correction(), {**both, 'decisions': [self.reference(0)]},
                          message='Missing affected approval')
        self.refuses_each('invalid_route', check, self.correction(2, correction_scope='slice-01'),
                          {'correction_scope': 'ticket'}, {'correction_scope': 'slice-02'},
                          {'decisions': [self.reference(3)]}, message='differs from frozen decision')


class RouteChangeTest(FailureCase):
    def change(self, history, mode='full', checklist=False, **options):
        return gate.route_change(history, mode, checklist, 'Reason', **{'factory_run': None, **options})

    def test_a_change_adds_to_the_active_route(self):
        plain = {key: value for key, value in route_event().items() if key not in ('reason', 'after_rounds')}
        light, checklist = {**plain, 'mode': 'light'}, {**plain, 'mode': 'light', 'checklist': True}
        planning = {'role': 'Implementation', 'replay_required': True}
        for name, history, options, expected in (
                ('first', brief(), {}, plain),
                ('unchanged', brief(routes=[route_event()]), {}, None),
                ('light again', brief(routes=[route_event(mode='light')]), {'mode': 'light', 'replay_required': True},
                 {**light, 'replay_required': True}),
                ('stage', brief(routes=[route_event()]), {'staged': True}, {**plain, 'staged': True}),
                ('document', brief(routes=[route_event()]), {'docs_required': True}, {**plain, 'docs_required': True}),
                ('keep every requirement', brief(routes=[route_event(
                    staged=True, docs_required=True, predecessor='present')]), {'replay_required': True},
                 {**plain, 'staged': True, 'docs_required': True, 'predecessor': 'present', 'replay_required': True}),
                ('keep the replay', brief(routes=[route_event(replay_required=True)]), {'staged': True},
                 {**plain, 'staged': True, 'replay_required': True}),
                ('absent predecessor', brief(), {'mode': 'light', 'predecessor': 'absent'},
                 {**plain, 'staged': True, 'predecessor': 'absent'}),
                ('still absent', brief(routes=[route_event(predecessor='absent', staged=True)]),
                 {'docs_required': True}, {**plain, 'staged': True, 'docs_required': True, 'predecessor': 'absent'}),
                ('planned', brief(planning=planning), {'predecessor': 'present'},
                 {**plain, 'predecessor': 'present', 'replay_required': True}),
                ('checklist', brief(), {'mode': 'light', 'checklist': True, 'factory_run': 'f'}, checklist),
                ('legacy production', brief([link('code')], [route_event()]), {'factory_run': 'f', 'staged': True},
                 {**plain, 'staged': True})):
            with self.subTest(name):
                self.assertEqual(self.change(history, **options), expected and {
                    **expected, 'reason': 'Reason', 'after_rounds': len(history['rounds'])})

    def test_replacements_are_frozen_when_a_mode_or_staging_change_drops_renewed_approvals(self):
        light, asked = route_event(mode='light'), []

        def replacements(previous):
            asked.append(previous)
            return {'x': 1}
        renewed = brief(routes=[light], renewals=[{'decisions': []}])
        self.assertEqual(self.change(renewed, replacements=replacements)['replacements'], {'x': 1})
        self.assertEqual(asked, [light])
        self.assertNotIn('replacements', self.change(renewed, 'light', replay_required=True, replacements=replacements))
        self.assertNotIn('replacements', self.change(brief(routes=[light]), replacements=replacements))

    def test_refusals(self):
        checklist = route_event(mode='light', checklist=True)
        planning = {'role': 'Integration checklist', 'replay_required': False}
        implementation = {**planning, 'role': 'Implementation'}
        for message, history, options in (
                ('planning ticket role', brief(planning=planning), {'mode': 'light'}),
                ('no implementation predecessor', brief(),
                 {'mode': 'light', 'checklist': True, 'predecessor': 'present'}),
                ('Cannot reverse', brief(routes=[route_event(predecessor='absent', staged=True)]),
                 {'predecessor': 'present'}),
                ('--predecessor', brief([link('inputs')]), {'factory_run': 'f'}),
                ('--predecessor', brief(planning=implementation), {}),
                ('Cannot downgrade', brief(routes=[route_event()]), {'mode': 'light'}),
                ('Cannot downgrade', brief(routes=[checklist]), {'mode': 'light'}),
                ('require full implementation', brief(), {'mode': 'light', 'staged': True}),
                ('require full implementation', brief(), {'mode': 'light', 'docs_required': True}),
                ('require full implementation', brief(), {'checklist': True, 'staged': True})):
            with self.subTest(message=message, options=options):
                self.assertIn(message, str(self.refuses('invalid_route', self.change, history, **options)))


class RoundTest(FailureCase):
    def test_round_identity(self):
        fields = {'record': 'r', 'run': 'run', 'ticket': 't', 'gate': 'code', 'scope': 'ticket', 'round': 2, 'mode': 'full',
                  'decision': 'Approve?', 'binding': A, 'assignments': []}
        self.false_each(gate.round_shape_valid, fields, {'gate': None}, {'scope': None}, {'round': None}, {'round': True},
                        {'round': 0})
        self.false_each(lambda item: gate.round_pinned(item, 'round.md', {'round': 'round.md'}, {'run': 'run', 'ticket': 't'}),
                        fields, {'run': 'x'}, {'ticket': 'x'}, {'assignments': None}, {'mode': 'other'},
                        {'decision': None}, {'decision': ' '}, {'binding': None}, {'binding': 'a' * 63}, {'binding': 'A' * 64})
        self.assertFalse(gate.round_pinned(fields, 'other.md', {'round': 'round.md'}, {'run': 'run', 'ticket': 't'}))
        for scope, others in (('ticket', ('plan', 'cumulative')), ('plan', ('ticket', 'slice-01')), (None, ('plan', 'slice-01'))):
            self.false_each(lambda item: gate.round_matches(item, 'r', 'run', 't', 'code', scope, 2),
                            {**fields, 'scope': scope or 'ticket'},
                            {'record': 'x'}, {'run': 'x'}, {'ticket': 'x'}, {'gate': 'tests'}, {'round': 3},
                            *({'scope': other} for other in others))

    def test_accepted_inputs_and_historical_snapshots(self):
        self.assertTrue(gate.accepted_digests_valid([{}, {'outcome_sha256': A}]))
        for wrong in ({'outcome_sha256': 'x'}, 'x'):
            self.assertFalse(gate.accepted_digests_valid([wrong]), wrong)
        fields = {'binding': A, 'assignments': [{'outcome_sha256': B}, {}, {'outcome_sha256': C}]}
        current = gate.accepted_inputs(fields)
        self.assertEqual(current, {'binding': A, 'verdicts': [B, C]})
        self.assertTrue(gate.historical_inputs({'binding': A, 'verdicts': [C]}, current))
        for ref in ({'binding': A, 'verdicts': [C, B]}, {'binding': B, 'verdicts': [C]},
                    {'binding': A, 'verdicts': [C], 'path': 'one'}):
            self.assertFalse(gate.historical_inputs(ref, current), ref)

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
        following = {**fields, 'prerequisites': {'one': {'binding': A, 'verdicts': [B]}}}
        frozen = {'two': {'path': 'two', 'binding': A, 'verdicts': [B]}}
        gate.record_decision(dict(prior), frozen, 'two', following)
        for message, decisions, changed in (
                ('must reference', {}, {**fields, 'prerequisites': {}}),
                ('differs from retained', {}, {**fields, 'prerequisites': {'one': {'binding': C, 'verdicts': [B]}}}),
                ('Frozen approval changed', frozen, {**following, 'binding': C})):
            with self.subTest(message):
                self.assertIn(message, str(self.refuses('invalid_round', gate.record_decision, dict(prior), decisions,
                                                        'two', changed)))

    def test_round_requests(self):
        self.refuses('invalid_manifest', gate.check_round_request, None, 'd', manifest='m', draft='i')
        self.refuses('invalid_binding', gate.check_round_request, 'A' * 64, 'd', manifest=None, draft=None)
        self.refuses('invalid_decision', gate.check_round_request, A, ' ', manifest=None, draft=None)
        for binding, manifest, draft in ((A, None, None), (None, 'm', None), (None, None, 'i')):
            gate.check_round_request(binding, 'd', manifest=manifest, draft=draft)
        self.refuses('invalid_round', gate.check_checklist_round, 'code')
        self.refuses_each('invalid_brief', lambda fields: gate.check_brief_record(fields, 'r'),
                          {'record': 'r', 'rounds': []}, {'record': 'other'}, {'rounds': None})
        self.refuses('round_exists', gate.check_unregistered, ['x'], 'x')

    def test_admit_round(self):
        unstaged = brief([link('tests')], [route_event()])
        for gate_name, scope, mode, options, message in (
                ('inputs', 'ticket', 'full', {}, None),
                ('inputs', 'ticket', 'full', {'retained': True}, 'preflight evidence'),
                ('inputs', 'plan', 'full', {}, 'preflight evidence'),
                ('final', 'ticket', 'light', {}, None),
                ('final', 'ticket', 'full', {'checklist': True}, None),
                ('final', 'ticket', 'full', {}, 'does not match'),
                ('code', 'ticket', 'light', {}, 'does not match'),
                ('other', 'ticket', 'full', {}, 'does not match'),
                ('tests', 'plan', 'full', {}, None),
                ('code', 'plan', 'full', {}, 'does not match'),
                ('code', 'cumulative', 'full', {}, None),
                ('tests', 'cumulative', 'full', {}, 'does not match'),
                ('tests', 'slice-01', 'full', {}, None),
                ('code', 'slice-01', 'full', {}, None),
                ('documentation', 'slice-01', 'full', {}, 'does not match'),
                ('tests', 'ticket', 'full', {'brief': unstaged}, None),
                ('tests', 'plan', 'full', {'brief': unstaged}, '--staged'),
                ('tests', 'plan', 'full', {'brief': {**unstaged, 'routes': [route_event(staged=True)]}}, None),
                ('tests', 'plan', 'full', {'brief': {**unstaged, 'rounds': [link('architecture')]}}, None)):
            with self.subTest(gate=gate_name, scope=scope, mode=mode, options=options):
                request = {'retained': False, 'brief': brief(), 'checklist': False, **options}
                checklist = request.pop('checklist')
                if message:
                    self.assertIn(message, str(self.refuses('invalid_route', gate.admit_round, gate_name, scope, mode,
                                                            checklist, **request)))
                else:
                    gate.admit_round(gate_name, scope, mode, checklist, **request)

    def test_staged_scope_and_planned_slice(self):
        self.refuses('invalid_route', gate.check_staged_scope, {'staged': True}, 'code', 'ticket')
        for staged, name, scope in ((True, 'architecture', 'ticket'), (True, 'code', 'slice-01'),
                                    (False, 'code', 'ticket')):
            gate.check_staged_scope({'staged': staged}, name, scope)
        plan = {'inspection': {'inputs': {'slices': ['slice-01']}}}
        gate.check_planned_slice('slice-01', plan)
        self.refuses('invalid_gate', gate.check_planned_slice, 'slice-02', plan)


if __name__ == '__main__':
    unittest.main()
