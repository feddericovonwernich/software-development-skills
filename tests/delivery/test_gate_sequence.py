"""The GateRound model decides the gate sequence, staged proof and renewals."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import gate
from support.gate import A, B, C, REV, proof, route_event, FailureCase

GREEN = '2' * 40
LAST = '3' * 40


class GateTest(FailureCase):
    def test_brief_and_route_checks(self):
        opened = {'record': 'r', 'run': 'run', 'ticket': 't'}
        self.refuses_each('invalid_gate', lambda fields: gate.check_brief_pin(fields, opened), {**opened, 'rounds': []},
                          {'record': 'x'}, {'run': 'x'}, {'ticket': 'x'}, {'rounds': None})
        gate.check_round_record({'record': 'r'}, 'r')
        self.refuses('invalid_gate', gate.check_round_record, {'record': 'other'}, 'r')
        ref = {'path': 'p'}
        self.assertEqual(gate.superseded_decisions({'renewals': [{'decisions': [ref]}]}), {'p': {'decisions': [ref]}})
        self.refuses('invalid_gate', gate.active_route, {'routes': []}, {})
        light, full = route_event(mode='light'), route_event()
        for route, opened, allowed in (
                (light, ('final', 'ticket'), True), (light, ('inputs', 'ticket'), True),
                (light, ('code', 'ticket'), False),
                (full, ('code', 'ticket'), True), (route_event(checklist=True), ('code', 'ticket'), False),
                (full, ('documentation', 'ticket'), False),
                (route_event(docs_required=True), ('documentation', 'ticket'), True),
                (full, ('tests', 'plan'), False), (route_event(staged=True), ('tests', 'plan'), True)):
            with self.subTest(route=route, opened=opened):
                if allowed:
                    self.assertIs(gate.active_route({'routes': [route]}, {opened: 1}), route)
                else:
                    self.refuses('invalid_gate', gate.active_route, {'routes': [route]}, {opened: 1})

    def test_matches_baseline(self):
        fields = {'baselines': {A: ['base']}, 'revisions': {A: [REV], B: [REV]}}
        self.assertTrue(gate.matches_baseline(fields, A, 'base'))
        self.assertFalse(gate.matches_baseline(fields, B, 'base'))
        self.assertTrue(gate.matches_baseline(fields, C, 'base'))

    def test_gate_sequence(self):
        self.assertEqual(gate.gate_sequence({}, 'light', None), [('final', 'ticket')])
        self.assertEqual(gate.gate_sequence({}, 'full', None, docs=True),
                         [('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket'), ('documentation', 'ticket')])
        self.refuses('invalid_gate', gate.gate_sequence, {}, 'full', None, staged=True)

        def plan(key, slices=('slice-01',)):
            self.assertEqual(key, ('tests', 'plan'))
            return {'inspection': {'inputs': {'slices': list(slices) if isinstance(slices, tuple) else slices}}}
        self.assertEqual(gate.gate_sequence({('tests', 'plan'): 1}, 'full', None, staged=True, plan=plan),
                         [('architecture', 'ticket'), ('tests', 'plan'), ('tests', 'slice-01'), ('code', 'slice-01'),
                          ('code', 'cumulative')])
        self.refuses('invalid_gate', gate.gate_sequence, {('tests', 'plan'): 1, ('code', 'slice-02'): 1}, 'full', None,
                     staged=True, plan=plan)
        for slices in (None, {'slice-01': 1}, (), (1,), ('slice-1',), ('slice-01', 'slice-01')):
            with self.subTest(slices=slices):
                refused = self.refuses('invalid_gate', gate.gate_sequence, {('tests', 'plan'): 1}, 'full', None,
                                       staged=True, plan=lambda key: plan(key, slices))
                self.assertIn('ordered unique slice IDs', str(refused))
        self.assertEqual(gate.gate_sequence({}, 'full', ('architecture', 'ticket'), staged=True)[0],
                         ('architecture', 'ticket'))

    def test_renewal_rules(self):
        self.assertEqual(gate.renewal_start({('tests', 'ticket'): [(None, {'after_rounds': 3})]}, ('tests', 'ticket')), 3)
        self.assertEqual(gate.renewal_start({}, ('tests', 'ticket')), 0)
        for mode, drift in (('light', False), ('full', True)):
            gate.check_correctable({'checklist': False, 'mode': mode}, drift)
        self.refuses('invalid_gate', gate.check_correctable, {'checklist': True, 'mode': 'light'}, False)
        self.refuses('invalid_gate', gate.check_correctable, {'checklist': False, 'mode': 'light'}, True)
        ordered = [('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket')]
        self.assertEqual(gate.affected_keys(True, None, 'full', 'ticket'), ([('architecture', 'ticket')], None))
        self.assertEqual(gate.affected_keys(False, ordered, 'full', 'ticket'), (ordered[1:], ('tests', 'ticket')))
        self.refuses('invalid_gate', gate.affected_keys, False, ordered, 'full', 'plan')
        architecture, tests = ordered[:2]
        for drift, correction, approved, renewable in (
                (True, False, {architecture}, True), (True, False, {tests}, False), (False, True, {tests}, True),
                (False, True, {architecture}, False), (True, True, {architecture, tests}, True)):
            with self.subTest(drift=drift, correction=correction, approved=approved):
                if renewable:
                    gate.check_renewable(drift, correction, tests, approved)
                else:
                    self.refuses('invalid_gate', gate.check_renewable, drift, correction, tests, approved)
        self.assertEqual(gate.frozen_keys('light'), {('final', 'ticket')})
        self.refuses('invalid_gate', gate.check_correction_complete, 1, {'after_rounds': 2})
        gate.check_correction_complete(2, {'after_rounds': 2})

    def test_a_held_retry_unsettles_the_history_and_holds_only_the_lanes_that_depend_on_it(self):
        """ADR-012: verifying a sequence asks for a settled history, producing in it only for the lane's own dependencies."""
        def held(name, unknown=False):
            return {'prerequisite': name, 'held': True, 'unknown': unknown}
        idle, unknown = {'prerequisite': 'docs', 'held': False, 'unknown': False}, [{'code': 'retry_unknown'}]
        for name, states, violations, settled, lanes in (
                ('nothing held', [idle], [], True, {('docs', None): True}),
                ('a known outcome holds others, not its own slot', [held('compile'), idle], [], False,
                 {('docs', None): True, ('compile', None): False, ('compile', 'compile'): True}),
                ('an unknown outcome holds even its own slot', [held('compile', unknown=True), idle], unknown, False,
                 {('docs', None): True, ('compile', None): False, ('compile', 'compile'): False}),
                ('an invalid ledger is refused by both', [], [{'code': 'retry_invalid'}], False, {('docs', None): False})):
            with self.subTest(name):
                def answers(check, *args):
                    if check:
                        return args[0](states, violations, *args[1:])
                    return self.refuses('invalid_gate', args[0], states, violations, *args[1:])
                answers(settled, gate.check_history_settled)
                for (dependency, slot), proceeds in lanes.items():
                    answers(proceeds, gate.check_lane_may_proceed, lambda: iter(['other', dependency]), slot)
        self.refuses('invalid_gate', gate.check_history_settled, [], unknown)
        self.assertEqual(gate.held_prerequisites([held('p1'), held('p2', unknown=True), idle], unknown), {'p1', 'p2'})
        self.assertEqual(gate.held_prerequisites([held('p1'), held('p2', unknown=True), idle], [], slot='p1'), {'p2'})
        # A lane reads its dependencies only while something is held, and only up to the held one.
        asked = []

        def dependencies():
            asked.append(True)
            yield from ('p2', 'p1')
            raise AssertionError('Read past the held dependency')
        gate.check_lane_may_proceed([idle], [], dependencies)
        gate.check_lane_may_proceed([held('p1')], [], dependencies, slot='p1')
        self.assertEqual(asked, [])
        self.refuses('invalid_gate', gate.check_lane_may_proceed, [held('p1')], [], dependencies)

    def test_paths_and_targets(self):
        gate.check_active_path(route_event(), 'full', 'full')
        self.refuses('invalid_gate', gate.check_active_path, route_event(checklist=True), 'full', 'full')
        self.refuses('invalid_gate', gate.check_active_path, route_event(), 'light', 'light')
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
        self.refuses('invalid_gate', gate.current_target, keys, latest, ('code', 'ticket'), None, None, producing=True)
        self.refuses('invalid_gate', gate.current_target, keys[:1], latest, ('tests', 'ticket'), 'link', A)
        previous = {'path': 'p', 'binding': A, 'assignments': []}
        gate.check_predecessor_approvals({'prerequisites': {'p': {'binding': A, 'verdicts': []}}}, previous)
        self.refuses('invalid_gate', gate.check_predecessor_approvals, {'prerequisites': {}}, previous)
        self.assertEqual(gate.path_mode({'checklist': True, 'mode': 'light'}), 'checklist')
        self.assertEqual(gate.path_mode({'mode': 'full'}), 'full')

    def staged_delivery(self):
        """Two approved slices and their cumulative review, each round bound to the one before."""
        observed = [{'path': f'{name}.log', 'sha256': C} for name in ('baseline_setup', 'baseline', 'setup', 'behavior')]
        green = dict(proof=proof(names=('setup', 'behavior')), evidence=observed)
        red = dict(proof=proof(), evidence=observed)
        rounds, previous = {}, None
        for key, inputs, writer in (
                (('architecture', 'ticket'), {}, 'architect'),
                (('tests', 'plan'), {'slices': ['slice-01', 'slice-02']}, 'planner'),
                (('tests', 'slice-01'), {**red, 'revision': REV}, 'author'),
                (('code', 'slice-01'), {**green, 'baseline_revision': REV, 'revision': GREEN}, 'coder-1'),
                (('tests', 'slice-02'), {**red, 'revision': GREEN}, 'author'),
                (('code', 'slice-02'), {**green, 'baseline_revision': GREEN, 'revision': LAST}, 'coder-2'),
                (('code', 'cumulative'), {**green, 'baseline_revision': REV, 'revision': LAST}, 'nobody')):
            number = len(rounds)
            rounds[key] = previous = dict(
                mode='full', binding=A, baselines={}, revisions={}, producer_writers=[writer],
                green=['setup.log', 'behavior.log'], inspection={'inputs': inputs}, path=f'round-{number}',
                assignments=[{'writer': 'reviewer', 'outcome_sha256': B}],
                prerequisites={previous['path']: {'binding': A, 'verdicts': [B]}} if previous else {})
        return rounds

    def verify(self, rounds, renewals=None, order=None):
        latest = {key: (1, current['path'], index, A) for index, (key, current) in enumerate(rounds.items())}
        latest.update(order or {})
        by_link = {current['path']: current for current in rounds.values()}
        return gate.verify_sequence(latest, renewals or {}, list(rounds), {}, 'full', 'full',
                                    review=lambda link, digest: dict(by_link[link]),
                                    commit=lambda revision: None if revision == 'f' * 40 else revision)

    def test_verify_sequence(self):
        rounds = self.staged_delivery()
        verified = self.verify(rounds)
        self.assertEqual(list(verified), list(rounds))
        gate.verify_sequence({('final', 'ticket'): (1, 'final', 0, A)}, {}, [('final', 'ticket')], {
            ('final', 'ticket'): {**rounds['code', 'cumulative'], 'mode': 'light'}}, 'light', 'light', review=None,
            commit=lambda revision: revision)
        self.refuses('invalid_gate', gate.verify_sequence, {}, {}, list(rounds), {}, 'full', 'full', review=None,
                     commit=None)

        approval = {'gate': 'code', 'scope': 'cumulative', 'round': 1, 'binding': A}
        architecture, first, last = ('architecture', 'ticket'), ('code', 'slice-01'), ('code', 'cumulative')
        commit = 'exact commit or immutable snapshot'
        for name, key, change, inputs, message in (
                ('unbound', first, {'prerequisites': {}}, {}, 'not bound to current accepted'),
                ('another mode', first, {'mode': 'light'}, {}, 'does not match delivery mode'),
                ('a checklist', first, {'checklist': True}, {}, 'does not match delivery mode'),
                ('no revision', first, {}, {'revision': None}, commit),
                ('not a commit', first, {}, {'revision': C}, commit),
                ('an unknown commit', first, {}, {'revision': 'f' * 40}, commit),
                ('no GREEN', first, {'green': []}, {}, 'evidence from the current candidate'),
                ('an earlier GREEN', first, {'green': ['behavior.log']}, {}, 'current implementation observations'),
                ('an unknown baseline', ('tests', 'slice-01'), {}, {'revision': 'f' * 40}, 'exact pre-change commit'),
                ('another baseline', first, {}, {'baseline_revision': GREEN}, 'approved test baseline'),
                ('tests on an earlier candidate', ('tests', 'slice-02'), {}, {'revision': REV}, 'previous approved GREEN'),
                ('another whole baseline', last, {}, {'baseline_revision': GREEN}, 'approved test baseline'),
                ('another candidate', last, {}, {'revision': GREEN}, 'commit the approved tests after'),
                ('reviewed by a slice writer', last, {'assignments': [{'writer': 'coder-1'}]}, {},
                 'approve the last GREEN candidate')):
            with self.subTest(name):
                changed = {**rounds, key: {**rounds[key], **change, 'inspection': {
                    'inputs': {**rounds[key]['inspection']['inputs'], **inputs}}}}
                self.assertIn(message, str(self.refuses('invalid_gate', self.verify, changed)))
        self.assertIn('predates', str(self.refuses('invalid_gate', self.verify, rounds, order={
            ('tests', 'plan'): (1, 'round-1', 0, A)})))
        renewal = {architecture: [({**approval, 'gate': 'architecture'}, {'after_rounds': 1})]}
        self.assertIn('Affected approval', str(self.refuses('invalid_gate', self.verify, {
            **rounds, architecture: {**rounds[architecture], 'round': 1}}, renewal)))

    def test_whole_ticket_sequence(self):
        """The baseline is the ticket's, documentation binds a snapshot and renews by a later round alone."""
        staged = self.staged_delivery()
        tests, code = staged['tests', 'slice-01'], staged['code', 'slice-01']
        rounds, previous = {}, None
        for key, current, inputs in (
                (('architecture', 'ticket'), staged['architecture', 'ticket'], {}),
                (('tests', 'ticket'), tests, {'baseline_revision': REV, 'revision': GREEN}),
                (('code', 'ticket'), {**code, 'green': ['setup.log']}, {}),
                (('documentation', 'ticket'), {**code, 'green': [], 'round': 2}, {'snapshot': {}, 'revision': C})):
            rounds[key] = previous = {
                **current, 'path': key[0], 'inspection': {'inputs': {**current['inspection']['inputs'], **inputs}},
                'prerequisites': {previous['path']: {'binding': A, 'verdicts': [B]}} if previous else {}}
        renewals = {('documentation', 'ticket'): [({'gate': 'documentation', 'scope': 'ticket', 'round': 1}, {})]}
        verified = self.verify(rounds, renewals)
        self.assertEqual(list(verified), list(rounds))
        # A round verified once is not checked again.
        again = gate.verify_sequence({('architecture', 'ticket'): (1, 'architecture', 0, A)}, {}, list(rounds)[:1],
                                     verified, 'full', 'full', review=None, commit=None)
        self.assertIs(again, verified)


if __name__ == '__main__':
    unittest.main()
