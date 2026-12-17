"""The GateRound model decides from plain values: rounds, routes, bindings, seats and series."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import gate

A, B, C = 'a' * 64, 'b' * 64, 'c' * 64
REV = '1' * 40


def link(gate_name, number=1, root='/run/rounds'):
    return f'{root}/{gate_name}/round-{number}/round.md'


def route_event(after=0, **flags):
    return {'mode': 'full', 'checklist': False, 'staged': False, 'docs_required': False, 'replay_required': False,
            'reason': 'Route', 'after_rounds': after, **flags}


def brief(rounds=(), routes=(), renewals=(), **extra):
    return {'owner': 'coordinator', 'rounds': list(rounds), 'routes': list(routes), 'renewals': list(renewals), **extra}


class FailureCase(unittest.TestCase):
    def refuses(self, code, function, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class PathTest(unittest.TestCase):
    def test_posix_path_matches_pure_posix_path_normal_form(self):
        self.assertEqual(gate.posix_path('a//b/./c/'), 'a/b/c')
        self.assertEqual(gate.posix_path('//a'), '//a')
        self.assertEqual(gate.posix_path('///a'), '/a')
        self.assertEqual(gate.posix_path(''), '.')
        with self.assertRaises(TypeError):
            gate.posix_path(None)

    def test_ancestor_and_gate_folder(self):
        self.assertEqual(gate.gate_folder(link('tests')), 'tests')
        self.assertEqual(gate.ancestor_name('/run/tests/slice-01/round-1/round.md', 3), 'tests')
        self.assertEqual(gate.ancestor_name('round.md', 2), '')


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


class BindingTest(FailureCase):
    def test_digests(self):
        self.assertTrue(gate.is_digest(A))
        self.assertFalse(gate.is_digest('A' * 64))
        self.assertEqual(gate.binding_digest({'b': 1, 'a': 'é'}), gate.binding_digest({'a': 'é', 'b': 1}))
        self.assertTrue(gate.valid_revision('a' * 64))
        self.assertFalse(gate.valid_revision('a' * 41))

    def test_manifest_shape(self):
        manifest = {'requirements': [], 'artifact': [], 'evidence': []}
        self.assertTrue(gate.manifest_shape_valid(manifest))
        self.assertFalse(gate.manifest_shape_valid({**manifest, 'other': 1}))
        self.assertFalse(gate.manifest_shape_valid([]))
        self.assertEqual(gate.bound_categories(manifest), ('requirements', 'artifact', 'evidence'))
        self.assertEqual(gate.bound_categories({**manifest, 'producers': []})[-1], 'producers')
        self.refuses('invalid_manifest', gate.check_draft_manifest, {**manifest, 'producers': []}, True)
        gate.check_draft_manifest({**manifest, 'producers': []}, False)

    def test_binding_entries(self):
        self.assertEqual(gate.binding_entry('evidence', 'log', draft=True), ({'path': 'log', 'sha256': None}, None))
        captured = {'path': 'p', 'sha256': A, 'factoryBuild': 'unknown', 'factorySourceRevision': 'unknown'}
        self.assertEqual(gate.binding_entry('evidence', captured, draft=False), ({'path': 'p', 'sha256': A}, None))
        self.assertEqual(gate.binding_entry('producers', captured, draft=False)[1]['code'], 'invalid_manifest')
        self.assertEqual(gate.binding_entry('artifact', {'path': 1, 'sha256': A}, draft=False)[1]['code'], 'invalid_path')
        self.assertEqual(gate.binding_entry('artifact', {'path': 'p', 'sha256': None}, draft=False)[1],
                         {'code': 'invalid_digest', 'message': "Invalid artifact digest for 'p'"})

    def test_safe_relative(self):
        self.assertTrue(gate.safe_relative('evidence/log.txt'))
        for unsafe in ('', '/abs', 'a/../b', 'a//b', './a', 'a/', 'a\\b', None):
            self.assertFalse(gate.safe_relative(unsafe), unsafe)

    def test_technical_artifact(self):
        inputs = {'artifact': [{'path': 'plan', 'sha256': A}], 'evidence': [{'path': 'log', 'sha256': B}]}
        self.assertEqual(gate.technical_artifact('plan', inputs), 'plan')
        self.refuses('invalid_manifest', gate.technical_artifact, 'other', inputs)
        self.refuses('invalid_manifest', gate.technical_artifact, 'plan', {**inputs, 'requirements': [{'sha256': A}]})

    def test_snapshot_revision(self):
        inputs = {'artifact': [{'path': 'artifact/x', 'sha256': A}]}
        snapshot = {'src/x.py': {'artifact': 'artifact/x', 'mode': '100644'}, 'old.py': None}
        revision = gate.snapshot_revision(dict(snapshot), inputs)
        self.assertEqual(gate.snapshot_revision(dict(snapshot), {**inputs, 'revision': revision}), revision)
        self.refuses('invalid_snapshot', gate.snapshot_revision, dict(snapshot), {**inputs, 'revision': B})
        self.refuses('invalid_snapshot', gate.snapshot_revision, {'.git/config': None}, inputs)
        self.refuses('invalid_snapshot', gate.snapshot_revision, {}, inputs)
        self.refuses('invalid_snapshot', gate.snapshot_revision, {'x': {'artifact': 'missing', 'mode': '100644'}}, inputs)

    def test_draft_snapshot_is_completed_from_the_checkout(self):
        inputs = {'artifact': [{'path': 'artifact/x', 'sha256': A}]}
        draft = {'src/x.py': 'artifact/x'}
        gate.snapshot_revision(draft, inputs, observe=lambda name: ('100755', A))
        self.assertEqual(draft, {'src/x.py': {'artifact': 'artifact/x', 'mode': '100755'}})
        error = self.refuses('invalid_snapshot', gate.snapshot_revision, {'src/x.py': 'artifact/x'}, inputs,
                             observe=lambda name: ('100644', B))
        self.assertIn('src/x.py', str(error))

    def test_binding_reference_drift_and_impact(self):
        fields = {'record': 'r', 'run': 'run', 'ticket': 't', 'binding': A, 'assignments': []}
        self.assertTrue(gate.binding_reference(fields, 'r', 'run', 't'))
        self.assertFalse(gate.binding_reference({**fields, 'binding': None}, 'r', 'run', 't'))
        self.assertFalse(gate.binding_drift({'binding': A, 'changes': [{'status': 'verified'}]}))
        self.assertTrue(gate.binding_drift({'binding': A, 'changes': [{'status': 'missing'}]}))
        review = {'role': 'fresh-b', 'assignment': 'r1', 'attempt': 1}
        changed, affected = gate.binding_impact(A, [review, {'role': 'author'}], B, False)
        self.assertTrue(changed)
        self.assertEqual([item['assignment'] for item in affected], ['r1'])
        self.assertEqual(gate.binding_impact(A, [review], A, False), (False, []))


def review_fields(**extra):
    return {'record': 'r', 'run': 'run', 'ticket': 't', 'gate': 'code', 'scope': 'ticket', 'round': 2,
            'mode': 'full', 'binding': A, 'assignments': [], **extra}


class ReviewTest(FailureCase):
    def test_technical_digest(self):
        inputs = {'artifact': [{'path': 'p', 'sha256': A}], 'technical_artifact': 'p'}
        self.assertEqual(gate.technical_digest(inputs), A)
        self.assertIsNone(gate.technical_digest({'artifact': []}))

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


def host(**extra):
    return {'pane': 'w1:p1', 'workspace': 'w1', 'name': 'reviewer', 'reservationDigest': A, 'session': 's-1',
            'instance': {}, **extra}


class ContextualSeriesTest(FailureCase):
    def test_fingerprint_and_reservation(self):
        self.assertEqual(gate.fingerprint('run', 1), gate.fingerprint('run', 1))
        self.assertNotEqual(gate.fingerprint('run', 1), gate.fingerprint('run', '1'))
        fields = {'run': 'run', 'ticket': 't', 'gate': 'code', 'binding': A, 'round': 2, 'scope': 'ticket'}
        item = {'dispatch': '/d', 'writer': 'w', 'assignment': 'a', 'attempt': 1, 'outcome': '/o', 'sha256': B}
        audits = []
        expected = gate.expected_reservation(fields, item, 'series', lambda path: audits.append(path) or C)
        self.assertEqual((expected['round'], expected['attempt'], expected['audit_digest'], audits),
                         ('2', '1', C, ['/d.audit.json']))
        self.assertEqual(expected['review_pair_id'], gate.fingerprint('run', 't', 'code', '2', A))

    def test_host_and_settlement(self):
        match = ('w1:p1', 'w1')
        self.assertTrue(gate.valid_host(host(), match, 'reviewer', A))
        self.assertFalse(gate.valid_host(host(session='bad session'), match, 'reviewer', A))
        self.assertFalse(gate.valid_host(host(), None, 'reviewer', A))
        receipt = dict(host(), assignment='a', turn='t1', reservationDigest=B, hostDigest=C, verdictDigest=A)
        gate.check_settlement(receipt, host(), 'a', A, B, C)
        self.refuses('review_held', gate.check_settlement, receipt, host(), 'a', None, B, C)
        self.refuses('review_held', gate.check_settlement, {**receipt, 'turn': ' '}, host(), 'a', A, B, C)

    def test_unstarted(self):
        info = {'state': 'retired', 'outcome_sha256': None, 'receipt_sha256': None}
        self.assertTrue(gate.unstarted(info))
        self.assertFalse(gate.unstarted({**info, 'record_sha256': A}))

    def test_successor_restart_and_continuation(self):
        fields, item = {'round': 2, 'binding': A}, {'attempt': 1, 'assignment': 'b', 'writer': 'reviewer'}
        gate.check_successor(fields, item, (1, 1), ('a', 1), B)
        self.refuses('review_held', gate.check_successor, fields, item, (2, 1), ('a', 1), A)
        self.refuses('review_held', gate.check_successor, {**fields, 'round': 1}, {**item, 'attempt': 2}, (1, 1),
                     ('a', 1), B)
        gate.check_restart({'restart_reason': 'retired'}, {'retirement_digest': A})
        self.refuses('review_held', gate.check_restart, {'restart_reason': 'pane_lost'}, {'retirement_digest': A})
        self.refuses('review_held', gate.check_restart, {'restart_reason': 'pane_lost'}, None)
        self.refuses('review_held', gate.check_restart_approval, 'x')
        self.refuses('review_held', gate.check_review_token, 'x')
        self.refuses('review_held', gate.check_fresh_writer, 'w', {'w'})
        self.refuses('review_held', gate.check_fresh_session, 's', {'s'})
        gate.check_continuation(item, host(), fields, (1, 1), ('a', 1))
        self.refuses('review_held', gate.check_continuation, item, host(), fields, (2, 1), ('a', 1))

    def test_series_decisions(self):
        self.assertEqual(gate.first_route(), dict(action='start', writer='fresh', used_writers=[],
                                                  reason='First contextual review in the series'))
        previous = {'predecessor_name': 'w1'}
        route = dict(action='replace', writer='fresh', reason='gone')
        nxt = gate.series_decision(route, dict(previous), None, {'dispatch': None}, names={'w1'}, round_number=1,
                                   assignment='a', invalid=False)
        self.assertEqual((nxt['predecessor'], nxt['previous_round'], nxt['used_writers']), ('w1', 1, ['w1']))
        held = gate.series_decision(route, dict(previous), None, {'dispatch': '/d', 'writer': 'w1'}, names={'w1'},
                                    round_number=1, assignment='a', invalid=False)
        self.assertEqual((held['action'], held['required_action']), ('hold', 'replace'))
        target = {'dispatch': '/d', 'writer': 'w1', 'round': 2, 'assignment': 'b'}
        go = gate.series_decision(dict(action='continue', writer='original', round='later', reason='ok'),
                                  dict(previous), {'path': '/session'}, target, names={'w1'}, round_number=1,
                                  assignment='a', invalid=False)
        self.assertEqual((go['action'], go['session_file']), ('continue', '/session'))
        self.assertNotIn('writer', go)

    def test_dispatch_and_launch(self):
        target = {'role': 'contextual-a', 'mode': 'full', 'writer': 'reviewer', 'model': None}
        gate.check_contextual_dispatch(target, True)
        self.refuses('review_held', gate.check_contextual_dispatch, target, False)
        self.refuses('review_held', gate.check_contextual_dispatch, {**target, 'writer': 'Bad'}, True)
        self.refuses('review_held', gate.check_retry_model, 'other', target)
        decision = {'action': 'request_decision', 'reason': 'confirm'}
        self.assertEqual(self.refuses('review_held', gate.check_launch, decision).args[0], 'confirm')
        gate.owner_approved(decision, A)
        self.assertEqual((decision['action'], decision['restart_approval_digest']), ('replace', A))
        gate.check_launch(decision)


class InactivityTest(FailureCase):
    def test_approval_rules(self):
        decision = {key: key for key in gate.APPROVAL_FIELDS}
        self.assertEqual(gate.approval_state({**decision, 'extra': 1}), decision)
        self.refuses('review_invalid', gate.check_request_key, 'x')
        gate.check_request({'binding': 'b', 'session': 's'}, 'b')
        gate.check_request({'binding': 'b', 'session': 's'}, 'b', 's')
        self.refuses('review_stale', gate.check_request, {'binding': 'b', 'session': 's'}, 'b', 'other')
        self.refuses('review_stale', gate.check_request, {'binding': 'b', 'session': 's'}, 'c')
        opened = {'factory_run': 'f', 'planning_root': '/root'}
        gate.check_decider(opened, {'factory_run': 'f'}, '/root')
        self.refuses('review_invalid', gate.check_decider, opened, {'factory_run': 'g'}, '/root')
        self.refuses('review_held', gate.check_inactivity_eligible, {'action': 'replace'})


if __name__ == '__main__':
    unittest.main()
