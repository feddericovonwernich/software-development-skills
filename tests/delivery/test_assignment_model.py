"""The Assignment aggregate's decisions, asked with plain values.

Each rule moved from a command in cli/ into delivery/assignment/model.py (and a few round and report
rules into the GateRound and TicketDelivery models); the commands' behavioural tests still cover them
end to end. These pin each rule on its own.
"""
from contextlib import contextmanager
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import assignment as model
from factorylib.delivery import gate, ticket

SHA = 'a' * 64
UUID = '12345678-abcd-4def-8123-567812345678'


class ModelTest(unittest.TestCase):
    @contextmanager
    def refused(self, code, message=None):
        with self.assertRaises(Failure) as caught:
            yield
        self.assertEqual(caught.exception.code, code)
        if message is not None:
            self.assertIn(message, str(caught.exception))


class ProgressTest(ModelTest):
    def test_status_follows_the_disposition(self):
        self.assertEqual(model.status_of('COMPLETE'), 'COMPLETE')
        for disposition in ('PARTIAL', 'IMPEDIMENT', 'NO_PROGRESS'):
            self.assertEqual(model.status_of(disposition), 'BLOCKED')

    def test_only_writers_track_progress(self):
        self.assertTrue(model.tracks_progress('author'))
        self.assertTrue(model.tracks_progress('verifier'))
        self.assertFalse(model.tracks_progress('fresh-b'))

    def test_approved_inputs_include_the_approved_tests(self):
        tests = {'path': '/t/round.md', 'binding': SHA, 'verdicts': []}
        refs = model.approved_input_refs({'approved_inputs': {'/a/round.md': {}}, 'approved_tests': tests})
        self.assertEqual(refs, {'/a/round.md': {}, '/t/round.md': tests})
        self.assertEqual(model.approved_input_refs({}), {})

    def test_approved_verdicts_refuse_a_changed_binding_or_a_lost_verdict(self):
        decision = {'binding': SHA, 'assignments': [{'outcome_sha256': 'b' * 64, 'outcome': '/o.md'}, {'outcome': '/p.md'}]}
        verdicts = model.approved_verdicts({'binding': SHA}, decision)
        self.assertEqual(model.approved_verdict(verdicts, 'b' * 64), '/o.md')
        with self.refused('invalid_progress', 'disappeared'):
            model.approved_verdict(verdicts, 'c' * 64)
        with self.refused('invalid_progress', 'binding changed'):
            model.approved_verdicts({'binding': 'c' * 64}, decision)

    def test_snapshot_protection_maps_paths_to_retained_digests(self):
        snapshot = {'src/a.py': {'mode': '100644', 'artifact': 'art/a'}, 'src/gone.py': None}
        self.assertEqual(model.snapshot_protection(snapshot, {'art/a': SHA}),
                         {'src/a.py': {'mode': '100644', 'sha256': SHA}, 'src/gone.py': None})

    def test_a_path_is_unchanged_against_its_dirty_capture_blob_or_absence(self):
        entry = {'mode': '100644', 'sha256': SHA}
        self.assertTrue(model.path_unchanged('a', entry, None, {'a': entry}, None))
        self.assertFalse(model.path_unchanged('a', None, None, {'a': entry}, None))
        self.assertTrue(model.path_unchanged('a', entry, ('100644', 'x'), {}, ('100644', 'x')))
        self.assertFalse(model.path_unchanged('a', entry, ('100644', 'y'), {}, ('100644', 'x')))
        self.assertTrue(model.path_unchanged('a', None, None, {}, None))
        self.assertFalse(model.path_unchanged('a', entry, None, {}, None))

    def test_publication_inputs_keep_scoped_deliverables_measured(self):
        dispatch = {'role': 'author', 'gate': 'code', 'progress_baseline': {'writes': ['src/a.py']}}
        refs = [{'path': 'x', 'sha256': SHA}, {'path': 'y', 'sha256': 'b' * 64}, {'path': 'z', 'sha256': 'c' * 64}]
        # A separate result (z) keeps the scoped deliverable a measured change; an out-of-scope capture is an input.
        self.assertEqual(model.publication_inputs(dispatch, refs, ['src/a.py', 'docs/b.md', None], [None, None, None]),
                         {'docs/b.md'})
        # Without a separate result, the deliverable is the publication itself.
        self.assertEqual(model.publication_inputs(dispatch, refs[:2], ['src/a.py', 'docs/b.md'], [None, None]),
                         {'src/a.py', 'docs/b.md'})
        # A checkpoint only excludes authored captures.
        self.assertEqual(model.publication_inputs({**dispatch, 'persistence': True}, refs[:2], ['src/a.py', 'docs/b.md'],
                                                  [None, 'notes.md']), {'notes.md'})

    def test_progress_must_be_unchanged_since_submission(self):
        clean = {'changed_paths': {'a': None}, 'outside_scope': [],
                 'protected_inputs': {'changed_paths': [], 'retained_intact': True}}
        model.require_unchanged_progress({'changed_paths': {'a': None}}, clean)
        with self.refused('progress_mismatch'):
            model.require_unchanged_progress({'changed_paths': {}}, clean)
        with self.refused('progress_mismatch'):
            model.require_unchanged_progress({'changed_paths': {'a': None}}, {**clean, 'outside_scope': ['b']})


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


ITEM = {'dispatch': '/d.md', 'outcome': '/o.md', 'assignment': 'a1', 'writer': 'w1', 'sha256': SHA, 'role': 'author'}


class LaunchTest(ModelTest):
    def test_launch_identity_and_claim(self):
        model.check_launch_identity(ITEM)
        with self.refused('invalid_assignment'):
            model.check_launch_identity({**ITEM, 'writer': None})
        claim = {'dispatch': '/d.md', 'outcome': '/o.md', 'assignment': 'a1', 'name': 'w1'}
        identity = model.launch_identity('/d.md', ITEM)
        self.assertEqual(identity, claim)
        self.assertEqual(model.launch_identity('/t.md', {'outcome': '/o.md', 'assignment': 'a1', 'orchestrator': 'o'})['name'], 'o')
        model.check_launch_claim(claim, identity)
        with self.refused('launch_claim_invalid', 'Malformed'):
            model.check_launch_claim([], identity)
        for changed in ({'name': 'w2'}, {'state': 'unknown'}, {'status': 'unknown'}):
            with self.subTest(changed=changed), self.refused('launch_claim_invalid'):
                model.check_launch_claim({**claim, **changed}, identity)

    def test_every_launch_claim_proves_its_identity(self):
        # ADR-013: a legacy claim (no execution id) is checked as far as it carries identity. Only a legacy
        # ticket claim may lack its assignment, which ticket claims never recorded before the protocol.
        legacy = {'dispatch': '/d.md', 'outcome': '/o.md', 'name': 'w1'}
        identity = model.launch_identity('/d.md', ITEM)
        model.check_launch_claim(legacy, identity, ticket=True)
        for claim, ticket in (({**legacy, 'name': 'other'}, True), ({**legacy, 'outcome': '/x.md'}, True),
                              ({**legacy, 'assignment': 'a2'}, True), (legacy, False),
                              ({**legacy, 'generation': 1}, True)):
            with self.subTest(claim=claim, ticket=ticket), self.refused('launch_claim_invalid', 'differs'):
                model.check_launch_claim(claim, identity, ticket=ticket)

    def test_a_settlement_matches_the_attempt_it_retires(self):
        never = {'never_launched': True, 'claim_sha256': None, 'dispatch_sha256': SHA, 'dispatch': '/d.md',
                 'authorized': True, 'reason': 'obsolete', 'receipt_sha256': None, 'rejected_sha256': None}
        model.check_settlement(never, ITEM, None, None, None, None)
        with self.refused('launch_conflict'):
            model.check_settlement(never, ITEM, 'submitted', None, None, None)
        rejected = {**never, 'never_launched': False, 'claim_sha256': 'c' * 64, 'rejected_sha256': 'd' * 64,
                    'violation': 'invalid_receipt'}
        with self.refused('launch_conflict'):
            model.check_settlement(rejected, ITEM, None, 'c' * 64, 'd' * 64, None)
        model.check_settlement({**rejected, 'writer_inactive': True}, ITEM, None, 'c' * 64, 'd' * 64, None)

    def test_launch_state_and_claimed_attempts(self):
        model.check_launch_state(None, None, False)
        model.check_launch_state('submitted', SHA, True)
        for state, claim, outcome in (('active', None, False), ('not_started', SHA, False), ('not_started', None, True)):
            with self.subTest(state=state), self.refused('launch_state_unknown'):
                model.check_launch_state(state, claim, outcome)
        self.assertTrue(model.claimed(ITEM, None, SHA))
        self.assertTrue(model.claimed(ITEM, 'submitted', None))
        self.assertTrue(model.claimed({**ITEM, 'outcome_sha256': SHA}, None, None))
        self.assertFalse(model.claimed(ITEM, 'not_started', None))

    def test_dispatch_identity_and_binding(self):
        fields = {'record': 'r', 'gate': 'code', 'scope': 'ticket', 'round': 1, 'role': 'author', 'attempt': 1,
                  'assignment': 'a1', 'writer': 'w1'}
        model.check_dispatch_identity(fields)
        for changed in ({'round': 0}, {'role': 'planner'}, {'attempt': '1'}, {'record': None}):
            with self.subTest(changed=changed), self.refused('invalid_dispatch'):
                model.check_dispatch_identity({**fields, **changed})
        model.check_dispatch_binding({'mode': 'light', 'binding': SHA})
        with self.refused('invalid_dispatch'):
            model.check_dispatch_binding({'mode': 'other', 'binding': SHA})
        with self.refused('invalid_dispatch'):
            model.check_dispatch_binding({'mode': 'full', 'binding': 'x'})

    def test_retirement_preconditions(self):
        model.require_retirable('obsolete', True, ITEM, True)
        for reason, safe, item, authorized in ((' ', True, ITEM, True), ('r', False, ITEM, True),
                                               ('r', True, {**ITEM, 'outcome_sha256': SHA}, True), ('r', True, ITEM, False)):
            with self.refused('launch_conflict'):
                model.require_retirable(reason, safe, item, authorized)
        model.require_claimed_producer(SHA, True, 'fixer')
        with self.refused('launch_conflict', 'claimed producer'):
            model.require_claimed_producer(SHA, True, 'verifier')
        model.require_complete_original({'status': 'COMPLETE'})
        with self.refused('launch_conflict', 'blocked'):
            model.require_complete_original({'status': 'BLOCKED'})
        model.require_never_launched(None, 'not_started', False, None, False, None)
        for changed in ((SHA, None, False, None, False, None), (None, None, True, None, False, None),
                        (None, None, False, b'r', False, None), (None, None, False, None, True, None)):
            with self.refused('launch_conflict', 'prior launch'):
                model.require_never_launched(*changed)

    def test_retiring_an_unsupported_original_confirms_the_inactive_writer(self):
        self.assertFalse(model.needs_inactive_writer(True, True, None, False, None))
        self.assertFalse(model.needs_inactive_writer(False, False, SHA, False, None))
        self.assertTrue(model.needs_inactive_writer(False, True, SHA, False, None))
        self.assertTrue(model.needs_inactive_writer(False, False, None, False, None))
        model.require_inactive_writer({'rejected_sha256': SHA}, True, SHA)
        model.require_inactive_writer({'receipt_sha256': SHA}, True, SHA)
        with self.refused('launch_conflict', 'inactive writer'):
            model.require_inactive_writer({'rejected_sha256': SHA}, False, SHA)
        with self.refused('launch_conflict'):
            model.require_inactive_writer({'rejected_sha256': SHA}, True, 'b' * 64)

    def test_exclusive_writers(self):
        ledger = {'record': 'r', 'round': 1, 'assignments': [], 'gate': 'code', 'scope': 'ticket'}
        model.check_writer_ledger(ledger, 'r')
        with self.refused('invalid_round', 'Malformed writer history'):
            model.check_writer_ledger({**ledger, 'record': 'other'}, 'r')
        model.check_writer_entry({'role': 'author', 'prerequisite': 'p'})
        with self.refused('invalid_assignment'):
            model.check_writer_entry({'role': 'author'})
        fields = {'dispatch': '/d.md', 'prerequisite': 'p'}
        self.assertTrue(model.competing_writer({'dispatch': '/e.md', 'role': 'fixer', 'prerequisite': 'p'}, fields))
        self.assertFalse(model.competing_writer({'dispatch': '/d.md', 'role': 'fixer', 'prerequisite': 'p'}, fields))
        self.assertFalse(model.competing_writer({'dispatch': '/e.md', 'role': 'verifier', 'prerequisite': 'p'}, fields))
        self.assertFalse(model.competing_writer({'dispatch': '/e.md', 'role': 'fixer', 'prerequisite': 'q'}, fields))

    def test_lane_attempts(self):
        self.assertEqual(model.lane_attempt({'attempt': 1}, 2, 'p'), 'earlier')
        self.assertEqual(model.lane_attempt({'attempt': 2, 'prerequisite': 'p'}, 2, 'p'), 'current')
        with self.refused('dispatch_stale'):
            model.lane_attempt({'attempt': 3}, 2, 'p')
        for changed in ({'launch_state': 'submitted'}, {'outcome_sha256': SHA}, {'prerequisite': 'q'}):
            with self.subTest(changed=changed), self.refused('dispatch_held'):
                model.lane_attempt({'attempt': 2, 'prerequisite': 'p', **changed}, 2, 'p')

    def test_review_tokens(self):
        model.require_review_token(None, {'action': 'start', 'token': 't'})
        model.require_review_token('t', {'action': 'continue', 'token': 't'})
        with self.refused('review_stale'):
            model.require_review_token(None, {'action': 'continue', 'token': 't'})
        with self.refused('review_stale'):
            model.require_review_token('u', {'action': 'start', 'token': 't'})
        self.assertTrue(model.binds_review_token('contextual-a', None, 'run', False))
        self.assertTrue(model.binds_review_token('contextual-a', None, None, True))
        self.assertFalse(model.binds_review_token('contextual-a', None, None, False))
        self.assertFalse(model.binds_review_token('fresh-b', 't', 'run', True))

    def test_launch_view(self):
        self.assertEqual(model.launch_view('code', 'ticket', 'author'),
                         dict(assignment_role='author', role='implementation', review_mode=None))
        self.assertEqual(model.launch_view('tests', 'plan', 'author'),
                         dict(assignment_role='planner', role='planning', review_mode=None))
        self.assertEqual(model.launch_view('architecture', 'ticket', 'fixer'),
                         dict(assignment_role='fixer', role='planning', review_mode=None))
        self.assertEqual(model.launch_view('code', 'ticket', 'contextual-a'),
                         dict(assignment_role='reviewer', role='review', review_mode='contextual'))


DISPATCH_FIELDS = {'record': 'r', 'run': 'u', 'ticket': 't', 'assignment': 'a1', 'attempt': 1, 'outcome': '/o.md',
                   'writer': 'w1', 'role': 'author', 'scope': 'ticket', 'gate': 'code', 'round': 1, 'binding': SHA,
                   'prerequisite': 'p'}
CLAIM = {'dispatch': '/d.md', 'assignment': 'a1', 'name': 'w1', 'outcome': '/o.md', 'generation': 1,
         'execution_id': UUID}


class ExecutionTest(ModelTest):
    def test_only_a_coordinator_reserves(self):
        model.require_coordinator('/d.md', None, True, 'ticket_orchestrator')
        model.require_coordinator('/d.md', None, False, 'worker')
        with self.refused('execution_stale'):
            model.require_coordinator('/d.md', '/d.md', False, 'ticket_orchestrator')
        with self.refused('execution_stale'):
            model.require_coordinator('/d.md', None, True, 'worker')

    def test_execution_binding(self):
        info = model.execution_binding('/d.md', DISPATCH_FIELDS, SHA, CLAIM, 'b' * 64, '/w')
        self.assertEqual((info['state'], info['writer'], info['execution_id'], info['worktree']),
                         ('reserved', 'w1', UUID, '/w'))
        ticket = model.execution_binding('/d.md', {**DISPATCH_FIELDS, 'orchestrator': 'w1'}, SHA, CLAIM, 'b' * 64, None)
        self.assertEqual((ticket['role'], ticket['scope']), ('ticket_orchestrator', 'ticket'))
        for changed in ({'generation': 2}, {'name': 'w2'}, {'execution_id': UUID.upper()}):
            with self.subTest(changed=changed), self.refused('execution_invalid'):
                model.execution_binding('/d.md', DISPATCH_FIELDS, SHA, {**CLAIM, **changed}, 'b' * 64, '/w')

    def test_launch_protocol(self):
        self.assertTrue(model.legacy_launch({}, {'dispatch': '/d.md'}))
        self.assertFalse(model.legacy_launch({'reserved': '/r'}, CLAIM))
        with self.refused('execution_invalid'):
            model.legacy_launch({}, {'generation': 1})
        with self.refused('execution_invalid'):
            model.legacy_launch({'reserved': '/r'}, {'generation': 1})

    def test_closing_events(self):
        model.check_closing_event('released', 'active', {'outcome_sha256': SHA})
        with self.refused('execution_invalid', 'Release'):
            model.check_closing_event('released', 'reserved', {'outcome_sha256': SHA})
        model.check_closing_event('retired', 'active', {'reason': 'lost'})
        with self.refused('execution_invalid', 'retirement'):
            model.check_closing_event('retired', 'released', {'reason': 'lost'})
        with self.refused('execution_invalid', 'retirement'):
            model.check_closing_event('retired', 'active', {'reason': ' '})
        self.assertTrue(all(model.execution_closed(s) for s in ('legacy', 'released', 'retired')))
        self.assertFalse(any(model.execution_closed(s) for s in ('reserved', 'active', 'uncertain')))

    def test_writer_authority(self):
        info = {'dispatch': '/d.md', 'execution_id': UUID, 'generation': 1, 'state': 'active', **DISPATCH_FIELDS}
        model.require_execution(info, '/d.md', UUID, '1')
        for args in (('/e.md', UUID, '1'), ('/d.md', 'x', '1'), ('/d.md', UUID, '2')):
            with self.subTest(args=args), self.refused('execution_stale'):
                model.require_execution(info, *args)
        model.require_execution_environment(info, {'SOFTWARE_FACTORY_RUN_ID': 'u', 'SOFTWARE_FACTORY_ATTEMPT': ''})
        with self.refused('execution_stale', 'writer'):
            model.require_execution_environment(info, {'SOFTWARE_FACTORY_WORKER_NAME': 'w2'})
        model.require_slot([{'a': 1, 'b': 2}], {'a': 1})
        for entries in ([], [{'a': 1}, {'a': 1}], [{'a': 2}]):
            with self.subTest(entries=entries), self.refused('execution_stale'):
                model.require_slot(entries, {'a': 1})
        self.assertTrue(model.unmanaged_legacy({'state': 'legacy'}, False))
        self.assertFalse(model.unmanaged_legacy({'state': 'legacy'}, True))
        model.require_active(info, False)
        with self.refused('execution_stale', 'writer authority denied'):
            model.require_active(info, True)
        with self.refused('execution_stale'):
            model.require_active({**info, 'state': 'reserved'}, False)

    def test_transitions(self):
        info = {'execution_id': UUID, 'generation': 1, 'worktree': '/w', 'reason': 'lost', 'run': 'u', 'ticket': 't'}
        model.require_retirement(info, 'lost', 'ticket_orchestrator', UUID, 1)
        for args in ((' ', None, UUID, 1), ('r', 'worker', UUID, 1), ('r', None, 'x', 1), ('r', None, UUID, 2)):
            with self.subTest(args=args), self.refused('execution_stale'):
                model.require_retirement(info, *args)
        model.require_worktree(info, '/w')
        model.require_worktree({**info, 'worktree': None}, '/v')
        with self.refused('execution_stale'):
            model.require_worktree(info, '/v')
        self.assertFalse(model.replayed('active', 'released', info, None))
        self.assertTrue(model.replayed('retired', 'retired', info, 'lost'))
        self.assertTrue(model.replayed('active', 'active', info, None))
        with self.refused('execution_conflict'):
            model.replayed('retired', 'retired', info, 'other')
        model.require_transition('reserved', 'active')
        model.require_transition('active', 'released')
        model.require_transition('reserved', 'retired')
        for current, target in (('reserved', 'released'), ('released', 'retired'), ('legacy', 'active')):
            with self.subTest(current=current), self.refused('execution_stale'):
                model.require_transition(current, target)
        model.require_pinned_launch({'run': 'u', 'ticket': 't'}, info, False)
        with self.refused('execution_stale'):
            model.require_pinned_launch({'run': 'v', 'ticket': 't'}, info, False)
        with self.refused('execution_stale'):
            model.require_pinned_launch({'run': 'u', 'ticket': 't'}, info, True)

    def test_ticket_handoff_matches_its_execution(self):
        info = {'dispatch': '/d', 'dispatch_sha256': SHA, 'claim_sha256': SHA, 'writer': 'w', 'assignment': 'a',
                'attempt': 1}
        model.require_ticket_handoff({**info, 'status': 'BLOCKED'}, info)
        with self.refused('execution_held'):
            model.require_ticket_handoff({**info, 'status': 'PARTIAL'}, info)
        with self.refused('execution_held'):
            model.require_ticket_handoff({**info, 'status': 'COMPLETE', 'attempt': 2}, info)


class PublicationTest(ModelTest):
    def test_select_the_one_assignment(self):
        ledger = [{'assignment': 'a1', 'role': 'author', 'attempt': 1, 'writer': 'w1'},
                  {'assignment': 'a2', 'role': 'author', 'attempt': 2, 'writer': 'w1'}, 'junk']
        self.assertEqual(model.select_assignment(ledger, role='author', attempt=2)['assignment'], 'a2')
        with self.refused('assignment_missing'):
            model.select_assignment(ledger, role='author')
        with self.refused('invalid_assignment'):
            model.select_assignment([{'assignment': 'a1', 'role': 'planner', 'attempt': 1, 'writer': 'w'}])

    def test_dispatch_identity_matches_the_ledger_and_round(self):
        item = {'assignment': 'a1', 'role': 'author', 'attempt': 1, 'writer': 'w1', 'prerequisite': 'p'}
        pinned = {'record': 'r', 'run': 'u', 'ticket': 't', 'gate': 'code', 'scope': 'ticket', 'round': 1, 'outcome': '/o'}
        round_fields = {'decision': 'd', 'binding': SHA, 'mode': 'full'}
        dispatch = {**pinned, **round_fields, 'role': 'author', 'writer': 'w1', 'assignment': 'a1', 'attempt': 1,
                    'prerequisite': 'p', 'approved_tests': {'path': '/t'}}
        identity = model.dispatch_identity(dispatch, item, pinned, round_fields)
        self.assertEqual(identity['approved_tests'], {'path': '/t'})
        self.assertNotIn('approved_inputs', identity)
        self.assertEqual(set(identity) - {'approved_tests'}, set(model.OUTCOME_IDENTITY))
        for changed, message in (({'prerequisite': 'q'}, 'prerequisite'), ({'writer': 'w2'}, 'round assignment'),
                                 ({'mode': 'light'}, 'round record')):
            with self.subTest(changed=changed), self.refused('dispatch_identity', message):
                model.dispatch_identity({**dispatch, **changed}, item, pinned, round_fields)

    def test_merge_identity(self):
        identity = {'writer': 'w1', 'run': 'u'}
        self.assertEqual(model.merge_identity({'writer': 'w1', 'x': 1}, identity, False), {'writer': 'w1', 'x': 1, 'run': 'u'})
        self.assertEqual(model.merge_identity({}, identity, True), identity)
        with self.refused('writer_mismatch'):
            model.merge_identity({'writer': 'w2'}, identity, False)
        with self.refused('writer_mismatch'):
            model.merge_identity([], identity, True)
        with self.refused('identity_conflict'):
            model.merge_identity({'writer': 'w1', 'run': 'v'}, identity, False)

    def test_reviewers_submit_verdicts_and_producers_outcomes(self):
        model.require_reviewer('independent')
        model.require_producer('verifier')
        with self.refused('invalid_dispatch', 'reviewer dispatch'):
            model.require_reviewer('author')
        with self.refused('invalid_dispatch', 'artifact verdict'):
            model.require_producer('fresh-b')

    def test_verdict_evidence(self):
        model.require_evidence_or_exception([{'path': 'p'}], None, True)
        model.require_evidence_or_exception([], 'plan only', False)
        for evidence, exception, supplied in (({}, None, False), ([{'path': 'p'}], 'why', False), ([], 'why', True)):
            with self.refused('invalid_evidence'):
                model.require_evidence_or_exception(evidence, exception, supplied)
        self.assertTrue(model.checks_bound_references('fresh-b', ['p']))
        self.assertFalse(model.checks_bound_references('fresh-b', []))
        self.assertFalse(model.checks_bound_references('contextual-a', ['p']))
        model.require_bound_references(['p'], {'p', 'q'})
        with self.refused('invalid_evidence'):
            model.require_bound_references(['r'], {'p'})

    def test_verdict_fields(self):
        dispatch = {key: key for key in model.OUTCOME_IDENTITY}
        approved = model.verdict_fields(dispatch, 'APPROVED', [], None)
        self.assertEqual((approved['status'], approved['approved_binding'], approved['approved_decision']),
                         ('COMPLETE', 'binding', 'decision'))
        blocked = model.verdict_fields(dispatch, 'BLOCKED', [], 'n/a')
        self.assertEqual((blocked['status'], blocked['evidence_not_applicable']), ('BLOCKED', 'n/a'))
        self.assertNotIn('approved_binding', blocked)
        self.assertEqual(model.verdict_fields(dispatch, 'REQUEST_CHANGES', [], None)['status'], 'COMPLETE')

    def test_complete_work_needs_evidence(self):
        model.require_complete_evidence('BLOCKED', [])
        model.require_complete_evidence('COMPLETE', [{'path': 'p'}])
        with self.refused('invalid_evidence'):
            model.require_complete_evidence('COMPLETE', [])

    def test_proof_exclusions(self):
        progress = {'changed_paths': {'a': {'sha256': 'b' * 64}, 'gone': None}}
        evidence = [{'sha256': 'c' * 64}, {'sha256': 'd' * 64}]
        dispatch = {'fresh_after_repair': [SHA]}
        self.assertEqual(model.proof_exclusions(dispatch, progress, evidence, ['src/a', None], True),
                         {SHA, 'b' * 64, 'c' * 64})
        self.assertEqual(model.proof_exclusions(dispatch, progress, evidence, [None, None], False), {'b' * 64})

    def test_receipts(self):
        self.assertEqual(model.receipt_operation('contextual-a'), 'verdict')
        self.assertEqual(model.receipt_operation('verifier'), 'outcome')
        self.assertEqual(model.publication_writes(False, False, None, b'r'), (True, True))
        self.assertEqual(model.publication_writes(True, False, b'r', b'r'), (False, False))
        self.assertEqual(model.publication_writes(False, False, b'r', b'r'), (False, True))
        with self.refused('missing_receipt'):
            model.publication_writes(True, True, None, b'r')
        with self.refused('outcome_missing'):
            model.publication_writes(False, True, None, b'r')
        with self.refused('invalid_receipt'):
            model.publication_writes(True, False, b'other', b'r')

    def test_worker_environment(self):
        fields = {'run': 'u', 'writer': 'w1', 'assignment': 'a1', 'ticket': 't', 'attempt': 1}
        model.require_worker(fields, '/d', {'SOFTWARE_FACTORY_DISPATCH': '/d', 'SOFTWARE_FACTORY_ATTEMPT': '1'})
        model.require_worker(fields, '/d', {})
        with self.refused('worker_mismatch', 'dispatch'):
            model.require_worker(fields, '/d', {'SOFTWARE_FACTORY_DISPATCH': '/e'})
        with self.refused('worker_mismatch', 'attempt'):
            model.require_worker(fields, '/d', {'SOFTWARE_FACTORY_ATTEMPT': '2'})

    def test_remaining_checks(self):
        self.assertEqual(model.remaining_checks({}), [])
        self.assertEqual(model.remaining_checks({'milestone': {'check': 'm'}}), ['m'])
        self.assertEqual(model.remaining_checks({'step': 's2', 'steps': [{'id': 's1', 'check': 'a'},
                                                                          {'id': 's2', 'check': 'b'}]}), ['b'])

    def test_source_purpose(self):
        roles = {'logs/run.log': 'Candidate x: behavior'}
        self.assertEqual(model.source_purpose('current_evidence', 'logs/run.log', roles, False, 'code', {}),
                         'Candidate x: behavior')
        self.assertEqual(model.source_purpose('current_evidence', 'logs/other.log', roles, False, 'code', {}),
                         'Supporting evidence (no designated proof role)')
        self.assertEqual(model.source_purpose('current_artifact', 'src/a', roles, True, 'final', {'revision': 'r'}),
                         'Candidate r: snapshot file')
        self.assertIsNone(model.source_purpose('current_artifact', 'src/a', roles, True, 'tests', {}))
        self.assertIsNone(model.source_purpose('dispatch', None, roles, False, 'code', {}))


VERDICT = {'role': 'independent', 'mode': 'light', 'decision': 'Ship it', 'binding': SHA, 'verdict': 'APPROVED',
           'status': 'COMPLETE', 'approved_decision': 'Ship it', 'approved_binding': SHA, 'gate': 'code',
           'scope': 'ticket'}


class HandoffTest(ModelTest):
    def test_producer_snapshot_and_approval_evidence(self):
        model.require_producer_snapshot({'accepted_producers': []}, {})
        with self.refused('unaccepted_handoff'):
            model.require_producer_snapshot({}, {'producers': []})
        bound = [{'path': 'p', 'sha256': SHA}]
        model.check_approval_evidence({'evidence': [{'path': 'p', 'sha256': SHA, 'producer': 'x'}]}, bound)
        with self.refused('invalid_evidence'):
            model.check_approval_evidence({'evidence': [{'path': 'q', 'sha256': SHA}]}, bound)

    def test_evidence_references(self):
        model.check_evidence_list([])
        with self.refused('invalid_evidence', 'list'):
            model.check_evidence_list({})
        model.check_evidence_reference({'path': 'p', 'sha256': SHA})
        for entry in ({'path': 'p'}, {'path': 1, 'sha256': SHA}, {'path': 'p', 'sha256': SHA.upper()}, 'p'):
            with self.subTest(entry=entry), self.refused('invalid_evidence', 'Malformed'):
                model.check_evidence_reference(entry)

    def test_seats_and_verdicts(self):
        self.assertTrue(model.plan_review({'gate': 'tests', 'scope': 'plan'}))
        self.assertFalse(model.plan_review({'gate': 'tests', 'scope': 'ticket'}))
        model.require_seat('fresh-b', 'full')
        for role, mode in (('fresh-b', 'light'), ('independent', 'other')):
            with self.refused('review_seats'):
                model.require_seat(role, mode)
        verdicts = gate.VERDICTS
        model.check_verdict(VERDICT, 'Findings', verdicts)
        for changed, code in (({'mode': 'full'}, 'review_seats'), ({'binding': 'x'}, 'invalid_verdict'),
                              ({'status': 'BLOCKED'}, 'invalid_verdict'), ({'approved_binding': 'b' * 64}, 'invalid_verdict')):
            with self.subTest(changed=changed), self.refused(code):
                model.check_verdict({**VERDICT, **changed}, 'Findings', verdicts)
        with self.refused('invalid_verdict', 'Only an approval'):
            model.check_verdict({**VERDICT, 'verdict': 'REQUEST_CHANGES'}, 'Findings', verdicts)
        with self.refused('invalid_verdict'):
            model.check_verdict(VERDICT, ' ', verdicts)

    def test_verdict_evidence_exceptions(self):
        model.check_verdict_evidence(VERDICT, [{'path': 'p'}])
        model.check_verdict_evidence({**VERDICT, 'status': 'BLOCKED'}, [])
        with self.refused('invalid_evidence', 'plan-review exception'):
            model.check_verdict_evidence(VERDICT, [])
        plan = {**VERDICT, 'gate': 'tests', 'scope': 'plan', 'evidence': [], 'evidence_not_applicable': 'no code yet'}
        model.check_verdict_evidence(plan, [])
        with self.refused('invalid_evidence', 'Only a plan review'):
            model.check_verdict_evidence({**plan, 'scope': 'ticket'}, [])

    def test_outcome_checks(self):
        self.assertTrue(model.orchestrated([{'owner': 'w0'}, {'owner': 'lead'}], 'lead'))
        self.assertFalse(model.orchestrated([{'owner': 'lead'}], 'w1'))
        model.require_independent([{'owner': 'lead'}], 'w1')
        with self.refused('review_independence'):
            model.require_independent([{'owner': 'lead'}], 'lead')
        model.require_outcome_identity({'run': 'u', 'x': 1}, {'run': 'u'})
        with self.refused('outcome_identity'):
            model.require_outcome_identity({'run': 'v'}, {'run': 'u'})
        model.require_accepted_digest(None, SHA)
        model.require_accepted_digest(SHA, SHA)
        with self.refused('outcome_digest', 'Accepted outcome digest changed'):
            model.require_accepted_digest('b' * 64, SHA)
        model.require_outcome_status('BLOCKED')
        with self.refused('invalid_outcome'):
            model.require_outcome_status('PARTIAL')

    def test_contribution_and_writer_history(self):
        self.assertTrue(model.contributes({'gate': 'tests', 'scope': 'slice-01'}, {'gate': 'tests', 'scope': 'slice-01'}))
        self.assertTrue(model.contributes({'gate': 'final', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'cumulative'}))
        self.assertFalse(model.contributes({'gate': 'tests', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'}))
        ledger = {'record': 'r', 'round': 1, 'assignments': [{}], 'gate': 'code', 'scope': 'ticket'}
        model.check_writer_ledger(ledger, 'r')
        # ADR-013: the dispatch surface once accepted a ledger with only its record and list.
        for changed in ({'record': 's'}, {'assignments': ['x']}, {'round': '1'}, {'gate': None}, {'scope': None}):
            with self.subTest(changed=changed), self.refused('invalid_round', 'Malformed writer history'):
                model.check_writer_ledger({**ledger, **changed}, 'r')
        with self.refused('invalid_round'):
            model.check_writer_ledger({'record': 'r', 'assignments': []}, 'r')

    def test_slice_predecessors(self):
        self.assertIsNone(model.slice_predecessor(['slice-01', 'slice-02'], 'slice-01'))
        self.assertEqual(model.slice_predecessor(['slice-01', 'slice-02'], 'slice-02'), 'slice-01')
        with self.refused('invalid_gate', 'not in approved plan'):
            model.slice_predecessor(['slice-01'], 'slice-02')
        with self.refused('invalid_gate', 'predecessor'):
            model.slice_predecessor([1, 'slice-02'], 'slice-02')

    def test_production_history(self):
        self.assertTrue(model.requires_production_history({'gate': 'documentation', 'role': 'fixer'}))
        self.assertFalse(model.requires_production_history({'gate': 'final', 'role': 'fixer'}))
        self.assertFalse(model.requires_production_history({'gate': 'tests', 'role': 'verifier'}))
        expected = {'/t': {'binding': SHA, 'verdicts': ['1', '2']}}
        def always(ref, current):
            return True

        model.require_production_history({'gate': 'code', 'approved_tests': {'path': '/t', 'verdicts': ['1', '2']}},
                                         expected, always)
        with self.refused('invalid_gate', 'prior approved test'):
            model.require_production_history({'gate': 'code', 'approved_tests': {'path': '/u'}}, expected, always)
        with self.refused('invalid_gate', 'Missing prior approvals'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': {}}, expected, always)
        with self.refused('invalid_gate', 'historical'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': {'/t': {'verdicts': ['1']}}},
                                              expected, always)
        with self.refused('invalid_gate', 'historical'):
            model.require_production_history({'gate': 'tests', 'approved_inputs': expected}, expected,
                                              lambda ref, current: False)

    def test_writer_independence(self):
        code = {'gate': 'code', 'scope': 'ticket'}
        self.assertIsNone(model.writer_conflict(code, 'author', 'code', 'ticket', 'fixer'))
        conflict = model.writer_conflict(code, 'contextual-a', 'code', 'ticket', 'author')
        self.assertEqual((conflict.code, str(conflict)),
                         ('review_independence', 'Keep reviewers distinct from producers and the other review seat'))
        self.assertIsNotNone(model.writer_conflict(code, 'fresh-b', 'code', 'cumulative', 'contextual-a'))
        self.assertIsNone(model.writer_conflict(code, 'fresh-b', 'tests', 'plan', 'author'))
        tests = {'gate': 'tests', 'scope': 'slice-01'}
        self.assertEqual(str(model.writer_conflict(tests, 'fixer', 'code', 'slice-01', 'author')),
                         'An implementer cannot correct tests')
        final = {'gate': 'final', 'scope': 'ticket'}
        self.assertIsNone(model.writer_conflict(final, 'fixer', 'code', 'ticket', 'author'))
        self.assertIsNotNone(model.writer_conflict(final, 'fixer', 'code', 'ticket', 'author', True))

    def test_mutable_rounds(self):
        model.require_mutable_round('/a', ['/a'], set(), 'author', {})
        model.require_mutable_round('/a', ['/a'], set(), 'fresh-b', {'manifest': 'm'})
        for args, code in ((('/b', ['/a'], set(), 'author', {}), 'invalid_brief'),
                           (('/a', ['/a'], {'/a'}, 'author', {}), 'invalid_route'),
                           (('/a', ['/a'], set(), 'author', {'manifest': 'm'}), 'invalid_round'),
                           (('/a', ['/a'], set(), 'independent', {}), 'invalid_round')):
            with self.subTest(args=args), self.refused(code):
                model.require_mutable_round(*args)
        model.require_unfrozen_producer({'gate': 'tests', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'})
        with self.refused('invalid_route'):
            model.require_unfrozen_producer({'gate': 'code', 'scope': 'ticket'}, {'gate': 'code', 'scope': 'ticket'})
        renewals = [{'test_correction': True, 'after_rounds': 1, 'n': 1}, {'test_correction': False, 'after_rounds': 2},
                    {'test_correction': True, 'after_rounds': 5, 'n': 2}]
        self.assertEqual(model.test_correction(renewals, 3)['n'], 1)
        self.assertEqual(model.test_correction(renewals, 5)['n'], 2)
        self.assertIsNone(model.test_correction(renewals, 0))
        model.require_latest_round({'round': 1}, {'round': 2})
        with self.refused('dispatch_stale'):
            model.require_latest_round({'round': 2}, {'round': 2})

    def test_acceptance_attestation(self):
        model.require_sha256(SHA)
        with self.refused('invalid_digest', 'lowercase SHA-256'):
            model.require_sha256(SHA.upper())
        model.require_attestation('w1', None, 'w1', SHA)
        model.require_attestation('w1', SHA, 'w1', SHA)
        with self.refused('attestation_mismatch'):
            model.require_attestation('w2', None, 'w1', SHA)
        with self.refused('attestation_mismatch'):
            model.require_attestation('w1', 'b' * 64, 'w1', SHA)


SETTLED = ('idle', 'done')


def never():
    raise AssertionError('observed although the decision did not need it')


class ContinuityTest(ModelTest):
    def test_published_worker(self):
        self.assertEqual(model.published_worker('accepted', True, 'COMPLETE', 'released', 'idle', SETTLED),
                         ('settled', 'accepted', None, False))
        with self.refused('continuity_original', 'Accepted handoff'):
            model.published_worker('submitted', True, 'COMPLETE', 'released', 'idle', SETTLED)
        self.assertEqual(model.published_worker('submitted', False, 'COMPLETE', 'active', 'idle', SETTLED),
                         ('waiting', 'ready', 'await_release', False))
        self.assertEqual(model.published_worker('submitted', False, 'COMPLETE', 'legacy', 'idle', SETTLED),
                         ('settled', 'ready', 'validate_handoff', True))
        self.assertFalse(model.published_worker('submitted', False, 'BLOCKED', 'released', 'idle', SETTLED)[3])
        self.assertFalse(model.published_worker('submitted', False, 'APPROVED', 'retired', 'working', SETTLED)[3])

    def unpublished(self, *, accepted=False, claimed=True, launch='launched', runtime='idle', execution='active',
                    session=None, partial=False, premature=never, continued=never):
        return model.unpublished_worker(accepted, claimed, launch, runtime, execution, session, SETTLED,
                                        partial=lambda: partial, premature_exit=premature, continued=continued)

    def test_unpublished_worker(self):
        with self.refused('continuity_original', 'Accepted outcome is missing'):
            self.unpublished(accepted=True, partial=None)
        with self.refused('continuity_original', 'No matching launch claim'):
            self.unpublished(claimed=False)
        self.assertEqual(self.unpublished(claimed=False, launch='not_started', runtime='unclaimed'),
                         ('unclaimed', 'missing', None))
        self.assertEqual(self.unpublished(runtime='missing', session={'id': 's'}),
                         ('missing', 'missing', 'reconcile_absence'))
        self.assertEqual(self.unpublished(premature=lambda: True), ('interrupted', 'missing', 'reconcile_retirement'))
        self.assertEqual(self.unpublished(premature=lambda: False, continued=lambda: True),
                         ('interrupted', 'missing', 'reconcile_continuation'))
        self.assertEqual(self.unpublished(premature=lambda: False, continued=lambda: False),
                         ('interrupted', 'missing', 'reconcile_publication'))
        self.assertEqual(self.unpublished(partial=True), ('interrupted', 'partial', 'reconcile_publication'))
        self.assertEqual(self.unpublished(runtime='working'), ('working', 'missing', None))

    def test_continuation_stop(self):
        worker = dict(execution_state='active', session={'id': 's', 'path': '/f'})
        unpublished = lambda: False  # noqa: E731
        with self.refused('continuity_held', 'resumed the assignment'):
            model.continuation_stop(None, SHA, None, worker, never)
        self.assertEqual(model.continuation_stop(None, None, None, worker, never), (None, 'continue_current_assignment'))
        self.assertEqual(model.continuation_stop(('s', '/f'), None, SHA, worker, never), (None, 'reconcile_continuation'))
        self.assertEqual(model.continuation_stop(('s', '/f'), None, None, worker, unpublished),
                         ('continue', 'continue_current_assignment'))
        self.assertEqual(model.continuation_stop(('s', '/f'), SHA, SHA, worker, unpublished), ('exit', 'reconcile_retirement'))
        with self.refused('continuity_held', 'Cannot identify'):
            model.continuation_stop(('s', '/f'), 'b' * 64, SHA, worker, unpublished)
        for stop, changed, published in ((('t', '/f'), {}, False), (('s', '/g'), {}, False),
                                         (('s', '/f'), {'execution_state': 'reserved'}, False), (('s', '/f'), {}, True)):
            with self.subTest(stop=stop, changed=changed, published=published), \
                    self.refused('continuity_held', 'exact session'):
                model.continuation_stop(stop, None, None, {**worker, **changed}, lambda: published)

    def test_continuation_requirements(self):
        model.require_continuable({'role': 'author', 'gate': 'code'}, False)
        model.require_continuable({'role': 'fresh-b', 'gate': 'code'}, True)
        with self.refused('continuity_held', 'Only implementation'):
            model.require_continuable({'role': 'author', 'gate': 'tests'}, False)
        model.require_reconciled_owner({'coordinator': 'idle', 'delivery': {}}, SETTLED)
        for ticket in ({'coordinator': 'missing', 'delivery': {}}, {'coordinator': 'working'}):
            with self.subTest(ticket=ticket), self.refused('continuity_held', 'ticket owner'):
                model.require_reconciled_owner(ticket, SETTLED)
        worker = dict(state='interrupted', publication='missing', action='reconcile_publication')
        delivery = dict(state='attention', violations=[{'code': 'outcome_missing'}])
        model.require_interrupted(delivery, worker)
        for changed, held in (({'state': 'idle'}, {}), ({}, {'publication': 'partial'}),
                              ({'violations': []}, {}), ({}, {'action': 'reconcile_absence'})):
            with self.subTest(changed=changed, held=held), self.refused('continuity_held'):
                model.require_interrupted({**delivery, **changed}, {**worker, **held})
        with self.refused('continuity_held'):
            model.require_interrupted(delivery, None)
        model.require_delivery_authority(None, None, never)
        model.require_delivery_authority('/j', {'path': '/t.md'}, lambda: 'In Progress')
        for factory_run, planning in (('/j', None), (None, {'path': '/t.md'})):
            with self.subTest(factory_run=factory_run), self.refused('continuity_held', 'delivery authority'):
                model.require_delivery_authority(factory_run, planning, lambda: 'Blocked')
        model.require_original_approvals({'gate': 'tests'}, never)
        model.require_original_approvals({'gate': 'code', 'approved_tests': [1]}, lambda: [1])
        with self.refused('continuity_held', 'test approvals'):
            model.require_original_approvals({'gate': 'code', 'approved_tests': [1]}, lambda: [2])
        model.require_assigned_model({'model': 'm'}, 'm')
        with self.refused('continuity_held', 'assigned model'):
            model.require_assigned_model({'model': 'm'}, 'n')

    def test_continuation_peers(self):
        worker = dict(dispatch='/a', pane='w1:p1')
        accepted = dict(dispatch='/c', publication='accepted')
        peer = dict(dispatch='/b', publication='missing', state='interrupted', pane='w1:p2', runtime='idle',
                    execution_state='active')
        rows = [dict(dispatch='/a', role='fresh-b'), dict(dispatch='/b', role='contextual-a')]
        closed, active = model.continuation_peers(worker, [worker, accepted, peer], rows, 'fresh-b', True)
        self.assertEqual((closed, active), ([accepted], peer))
        closed, active = model.continuation_peers(worker, [worker, accepted, dict(peer, state='settled')], rows,
                                                  'fresh-b', True)
        self.assertIsNone(active)
        with self.refused('continuity_held', 'unresolved work'):
            model.continuation_peers(worker, [worker, peer], rows, 'author', False)
        with self.refused('continuity_held', 'unresolved work'):
            model.continuation_peers(worker, [worker, dict(peer, pane='w1:p1')], rows, 'fresh-b', True)
        with self.refused('continuity_held', 'contextual review'):
            model.continuation_peers(worker, [worker, dict(peer, execution_state='reserved', runtime='working')], rows,
                                     'fresh-b', True)
        live = dict(accepted, runtime='working', instance='live', pane='w1:p2', session={'id': 's'})
        working = dict(peer, runtime='working', session={'id': 's'})
        idle = dict(accepted, runtime='idle')
        self.assertEqual(list(model.unattributed([live, idle], working, {'/c'})), [idle])
        self.assertEqual(list(model.unattributed([live], working, set())), [live])
        self.assertEqual(model.unattributed([live], dict(working, runtime='idle'), {'/c'}), [live])


class EvidenceAndFeedbackTest(ModelTest):
    def test_evidence_digests(self):
        # ADR-013: evidence and attested digests share one check and one message.
        model.require_sha256(SHA)
        with self.refused('invalid_digest', 'Digest must be a lowercase SHA-256'):
            model.require_sha256('a' * 63)

    def test_sanitized_text(self):
        self.assertTrue(model.sanitized('Gate output was truncated'))
        for value in ('', ' ', 'two\nlines', 'cut...', 'token: abc', 'Bearer xyz', None):
            with self.subTest(value=value):
                self.assertFalse(model.sanitized(value))

    def test_entry_ids(self):
        self.assertEqual(model.entry_ids('a1:1, a2:3'), {'a1:1', 'a2:3'})
        for value in ('a1:1,a1:1', 'a1:0', 'a1'):
            with self.subTest(value=value), self.refused('invalid_feedback'):
                model.entry_ids(value)

    def test_authorized_assignments(self):
        row = {'assignment': 'a1', 'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author'}
        self.assertEqual(model.authorized_assignments({'assignments': [row]}),
                         {'a1': {'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author'}})
        for data, message in (({}, 'assignments list'), ({'assignments': [{**row, 'run': ''}]}, 'incomplete'),
                              ({'assignments': [{**row, 'assignment': 'a/1'}]}, 'identifier'),
                              ({'assignments': [row, row]}, 'Duplicate')):
            with self.subTest(message=message), self.refused('invalid_assignments', message):
                model.authorized_assignments(data)

    def test_feedback_entries(self):
        entry = {'id': 'a1:1', 'actor_role': 'w1/author', 'run': 'u', 'ticket': 't', 'observation': 'Slow gate',
                 'impact': 'Waited', 'affected_tool': 'factory'}
        fields = {'assignment': 'a1', 'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author',
                  'entries': [entry, {**entry, 'suggestion': 'Cache'}, {**entry, 'id': 'a1:2', 'suggestion': 'Cache'},
                              {**entry, 'id': 'a1:3', 'impact': 'secret=1'}, {**entry, 'id': 'a1:4', 'extra': 1}]}
        ids = set()
        entries, violations = model.feedback_entries(fields, 'a1', None, ids)
        self.assertEqual([e['id'] for e in entries], ['a1:1', 'a1:2'])
        self.assertEqual(entries[1]['suggestion'], 'Cache')
        self.assertEqual(ids, {'a1:1', 'a1:2'})
        self.assertEqual([v['code'] for v in violations], ['duplicate_feedback_id', 'invalid_feedback', 'invalid_feedback'])
        other = {'a1': {'writer': 'w2', 'run': 'u', 'ticket': 't', 'role': 'author'}}
        for stem, authorized, code, message in (('a2', None, 'invalid_feedback', 'Invalid assignment identity'),
                                                ('a1', other, 'unauthorized_feedback',
                                                 'Feedback assignment is not authorized')):
            with self.subTest(stem=stem):
                self.assertEqual(model.feedback_entries(fields, stem, authorized, set()),
                                 ([], [{'code': code, 'message': message}]))
        self.assertEqual(model.feedback_entries({**fields, 'entries': []}, 'a1', None, set())[1][0]['message'],
                         'Feedback entries are missing')


class RoundAndReportRulesTest(ModelTest):
    """The round record and report rules the assignment commands ask GateRound and TicketDelivery."""

    def test_round_records(self):
        fields = {'gate': 'code', 'scope': 'ticket', 'round': 1, 'run': 'u', 'ticket': 't', 'assignments': [],
                  'mode': 'full', 'decision': 'd', 'binding': SHA, 'record': 'r'}
        self.assertTrue(gate.round_shape_valid(fields))
        self.assertFalse(gate.round_shape_valid({**fields, 'round': 0}))
        opened = {'run': 'u', 'ticket': 't'}
        self.assertTrue(gate.round_pinned(fields, '/r.md', {'round': '/r.md'}, opened))
        self.assertFalse(gate.round_pinned(fields, '/s.md', {'round': '/r.md'}, opened))
        self.assertFalse(gate.round_pinned({**fields, 'binding': SHA.upper()}, '/r.md', {'round': '/r.md'}, opened))
        self.assertTrue(gate.accepted_digests_valid([{}, {'outcome_sha256': SHA}]))
        self.assertFalse(gate.accepted_digests_valid([{'outcome_sha256': 'x'}]))
        self.assertFalse(gate.accepted_digests_valid(['x']))
        self.assertTrue(gate.round_matches(fields, 'r', 'u', 't', 'code', None, 1))
        self.assertTrue(gate.round_matches({**fields, 'scope': 'plan'}, 'r', 'u', 't', 'code', 'plan', 1))
        self.assertFalse(gate.round_matches({**fields, 'scope': 'plan'}, 'r', 'u', 't', 'code', None, 1))
        self.assertFalse(gate.round_matches(fields, 'r', 'u', 't', 'code', None, 2))

    def test_reports(self):
        history = [{'owner': 'lead', 'after_reports': 0}, {'owner': 'next', 'after_reports': 1}]
        self.assertEqual(ticket.report_owner(history, 1), 'lead')
        self.assertEqual(ticket.report_owner(history, 2), 'next')
        self.assertEqual(ticket.ticket_owner({'owner': 'lead'}), 'lead')
        self.assertEqual(ticket.ticket_owner({'owner': 'lead', 'ownership': [{'owner': 'next'}]}), 'next')
        opened = {'record': 'r', 'run': 'u', 'ticket': 't'}
        self.assertTrue(ticket.report_index_valid({**opened}, opened))
        self.assertFalse(ticket.report_index_valid({**opened, 'reports': {}}, opened))
        self.assertTrue(ticket.report_link_valid({'path': 'final.md', 'sha256': SHA}, 'final.md'))
        self.assertFalse(ticket.report_link_valid({'path': 'other.md', 'sha256': SHA}, 'final.md'))
        report = {**opened, 'writer': 'lead', 'status': 'COMPLETE'}
        self.assertTrue(ticket.report_valid(report, 'Body', opened, 'lead'))
        self.assertFalse(ticket.report_valid(report, ' ', opened, 'lead'))
        self.assertFalse(ticket.report_valid(report, 'Body', opened, 'next'))
        self.assertTrue(ticket.report_final({'status': 'BLOCKED'}, 'Body'))
        self.assertFalse(ticket.report_final({'status': 'PARTIAL'}, 'Body'))
        complete = {'status': 'COMPLETE', 'closure_sha256': SHA, 'checks': ['c'], 'revision': 'r'}
        self.assertTrue(ticket.report_closes(complete))
        self.assertTrue(ticket.report_closes({'status': 'BLOCKED'}))
        self.assertFalse(ticket.report_closes({**complete, 'closure_sha256': 'x'}))
        self.assertFalse(ticket.report_closes({**complete, 'checks': []}))
        brief = {'ownership': [{'attempt': 2}]}
        self.assertTrue(ticket.report_attempt_valid({'status': 'COMPLETE', 'attempt': 2}, brief))
        self.assertTrue(ticket.report_attempt_valid({'status': 'BLOCKED', 'attempt': 1}, brief))
        self.assertFalse(ticket.report_attempt_valid({'status': 'COMPLETE', 'attempt': 1}, brief))
        self.assertTrue(ticket.report_omits_handoff({'status': 'COMPLETE'}))
        self.assertFalse(ticket.report_omits_handoff({'status': 'COMPLETE', 'dispatch': '/d'}))
        self.assertTrue(ticket.report_omits_handoff({'status': 'BLOCKED', 'dispatch': '/d'}))


if __name__ == '__main__':
    unittest.main()


class WorkspaceCheckTest(unittest.TestCase):
    """The rules behind factory git preflight, planning-check, checkpoint-check and delivery-check."""

    def test_scope_paths_refuses_what_a_posix_path_reading_refused(self):
        import itertools
        from pathlib import PurePosixPath

        def before(value):
            path = PurePosixPath(value)
            return not value or path.is_absolute() or '..' in path.parts or value.startswith(':') or str(path) == '.'

        for size in range(1, 6):
            for chars in itertools.product('a./:', repeat=size):
                value = ''.join(chars)
                try:
                    model.scope_paths([value])
                    refused = False
                except Failure:
                    refused = True
                self.assertEqual(refused, before(value), value)

    def test_in_scope_matches_an_entry_or_below_it(self):
        self.assertTrue(model.in_scope('src/a.py', ['src/']))
        self.assertTrue(model.in_scope('src', ['src']))
        self.assertFalse(model.in_scope('srcx/a.py', ['src']))

    def test_preflight_violations_in_order(self):
        codes = [p['code'] for p in model.preflight_violations(None, 'main', False, ['x'])]
        self.assertEqual(codes, ['base_not_ancestor', 'detached_head', 'outside_scope'])
        self.assertEqual([p['code'] for p in model.preflight_violations('main', 'main', True, [])], ['base_branch'])
        self.assertEqual(len(model.preflight_judgment(None, [])), 3)

    def test_planning_needs_a_merged_pr_or_evidence(self):
        problems, judgment = model.planning_violations(False, None, None)
        self.assertEqual([p['code'] for p in problems], ['planning_pr_proof_missing'])
        problems, _ = model.planning_violations(True, {'state': 'OPEN'}, None)
        self.assertEqual([p['code'] for p in problems], ['planning_content_mismatch', 'planning_pr_not_merged'])
        self.assertEqual(model.planning_violations(False, {'state': 'MERGED', 'mergedAt': 't'}, None)[0], [])
        self.assertEqual(model.planning_violations(False, None, 'proof.md')[0], [])

    def test_run_evidence_is_never_committed_or_published(self):
        self.assertTrue(model.is_run_evidence('.sdlc/orchestrations/run/x.md'))
        self.assertFalse(model.is_run_evidence('.sdlc/orchestrations-old'))
        problems, _ = model.checkpoint_violations([], ['.sdlc/orchestrations'], True, True, ['src'])
        self.assertEqual([p['code'] for p in problems], ['run_evidence_staged', 'red_checkpoint'])
        problems, judgment = model.delivery_violations(['x'], ['.sdlc/orchestrations/a'], [])
        self.assertEqual([p['code'] for p in problems], ['outside_scope', 'run_evidence_outgoing'])
        self.assertEqual(len(judgment), 3)
