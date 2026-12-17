"""TicketDelivery's decisions, asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule of delivery/ticket/model.py (and the settlement and review rules it composes) on its own.
"""
import sys
from types import SimpleNamespace
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import ticket as model
from factorylib.delivery.gate import contextual_recommendation
from factorylib.delivery.retry import attempt_settlement, check_objective_settlement, partial_consumed

DIGEST = 'a' * 64
SETTLED = ('idle', 'done')


def refuses(test, code, call, *args, **kwargs):
    with test.assertRaises(Failure) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.code, code)
    return caught.exception


def never():
    raise AssertionError('observed although the decision did not need it')


STEPS = [dict(id='storage', writes=['src/a.py'], check='a'), dict(id='integrate', writes=['src/b.py'], check='b')]


def attempt(n, disposition, **fields):
    return dict(assignment='writer', attempt=n, dispatch=f'd{n}', disposition=disposition, gate='code',
                prerequisite='compile', outcome_sha256=f'o{n}', **fields)


def progress(**changed):
    return dict(changed_paths=changed, outside_scope=[], protected_inputs=dict(changed_paths=[], retained_intact=True))


def state(**fields):
    return dict(dict(records=[], pending=None, unknown=False, exhausted=False, haltEquivalent=False,
                     actions=['repair', 'narrow', 'continue', 'replace', 'ask']), **fields)


class ObjectiveTest(unittest.TestCase):
    def test_checkpoints_advance_in_order_and_restart(self):
        done = attempt(1, 'COMPLETE', steps=STEPS, step='storage')
        self.assertEqual(model.next_step([], STEPS, None), STEPS[0])
        self.assertEqual(model.next_step([done], STEPS, None), STEPS[1])
        self.assertIsNone(model.next_step([done, attempt(2, 'COMPLETE', steps=STEPS, step='integrate')], STEPS, None))
        self.assertEqual(model.next_step([done, dict(attempt(2, 'PARTIAL', steps=STEPS, step='storage'),
                                                     restart_step='storage')], STEPS, None), STEPS[0])
        self.assertEqual(model.next_step([done], STEPS, 'other-tests'), STEPS[0])

    def test_milestones_advance_until_a_dependency_repair(self):
        children = [dict(id='m1'), dict(id='m2')]
        first = attempt(1, 'COMPLETE', step='storage', milestone=children[0])
        self.assertEqual(model.next_milestone([first], 'storage', children, None), (children[1], first))
        repaired = attempt(2, 'COMPLETE', step='other', restart_step='other')
        self.assertEqual(model.next_milestone([first, repaired], 'storage', children, None), (children[0], None))

    def test_progress_survives_only_with_its_bytes(self):
        item = attempt(1, 'COMPLETE', steps=STEPS, step='storage', evidence=[{'sha256': 'e'}],
                       progress=progress(**{'src/a.py': 'h1'}))
        self.assertTrue(model.evidenced(item))
        self.assertFalse(model.evidenced(dict(item, evidence=[])))
        self.assertTrue(model.survives([item], STEPS, {'src/a.py'}, {'src/a.py': 'h1'}.get))
        self.assertFalse(model.survives([item], STEPS, {'src/a.py'}, {'src/a.py': 'h2'}.get))
        self.assertFalse(model.survives([item], STEPS, set(), never))
        latest = dict(item, milestones=[dict(id='m1')], milestone=None)
        child = dict(item, milestone=dict(id='m1'))
        self.assertTrue(model.current_children([child], latest, {'src/a.py': 'h1'}.get))

    def test_recheck_reuses_a_current_partial_only(self):
        partial = attempt(1, 'PARTIAL', steps=STEPS, step='storage', evidence=[{'sha256': 'e'}],
                          progress=progress(**{'src/a.py': 'h1'}))
        metadata = dict(steps=STEPS, step='storage')
        bytes_ = {'src/a.py': 'h1'}.get
        self.assertEqual(model.recheck_after([partial], metadata, bytes_, lambda item: True), 'o1')
        self.assertIsNone(model.recheck_after([partial], metadata, bytes_, lambda item: False))
        self.assertIsNone(model.recheck_after([], metadata, never, never))

    def test_steps_need_ordered_distinct_writes_ending_in_integration(self):
        writable, within = (lambda p: not p.startswith('/')), (lambda p, scope: p in scope)
        self.assertEqual(model.validate_steps(STEPS, writable=writable, within=within), STEPS)
        self.assertEqual(str(refuses(self, 'invalid_steps', model.validate_steps, STEPS[:1], writable=writable,
                                     within=within)), 'Define 2–12 ordered obligations')
        refuses(self, 'invalid_steps', model.validate_steps, list(reversed(STEPS)), writable=writable, within=within)
        refuses(self, 'invalid_steps', model.validate_steps, [dict(STEPS[0], writes=['/abs']), STEPS[1]],
                writable=writable, within=within)
        parent = dict(writes=['src/a.py'])
        children = [dict(id='m1', writes=['src/a.py'], check='x'), dict(id='m2', writes=['src/a.py'], check='y')]
        self.assertEqual(model.validate_steps(children, parent=parent, writable=writable, within=within), children)
        refuses(self, 'invalid_steps', model.validate_steps, [children[0], dict(children[1], check=' x ')],
                parent=parent, writable=writable, within=within)
        refuses(self, 'invalid_steps', model.validate_steps, children, parent=parent, reserved={'m1'},
                writable=writable, within=within)

    def test_only_implementation_dispatches_name_writes(self):
        none = dict(steps=None, milestones=None, write_scope=None, restart_step=None)
        self.assertTrue(model.implementation_objective(dict(gate='code', role='author'), **none))
        self.assertFalse(model.implementation_objective(dict(gate='tests', role='author'), **none))
        refuses(self, 'invalid_steps', model.implementation_objective, dict(gate='code', role='verifier'),
                **dict(none, write_scope=['x']))

    def test_more_work_waits_for_every_producer(self):
        launched = attempt(1, 'COMPLETE', launch='accepted')
        self.assertEqual(model.launched_history([launched, dict(launched, launch='never_launched')], None), [launched])
        refuses(self, 'objective_pending', model.launched_history, [dict(launched, disposition='PENDING')], None)
        refuses(self, 'objective_pending', model.launched_history, [dict(launched, launch='unclaimed')], 'steps.json')
        model.require_same_prerequisite(attempt(1, 'COMPLETE'), 'other')
        refuses(self, 'objective_changed', model.require_same_prerequisite, attempt(1, 'PARTIAL'), 'other')

    def test_recovery_admission(self):
        latest = attempt(1, 'PARTIAL', approved_tests='t')
        decision = dict(actions=['continue'], canBlock=False, progress_from='o1')
        admit = model.admit_recovery
        self.assertEqual(admit(latest, [latest], state(), decision, {}, restart_step=None, role='author'),
                         {'progress_from': 'o1'})
        refuses(self, 'objective_held', admit, latest, [latest], state(), dict(decision, actions=['reconcile']), {},
                restart_step=None, role='author')
        refuses(self, 'recovery_required', admit, latest, [latest], state(), dict(decision, actions=['settle']), {},
                restart_step=None, role='author')
        refuses(self, 'objective_held', admit, latest, [latest], state(), dict(decision, canBlock=True), {},
                restart_step=None, role='author')
        self.assertEqual(admit(latest, [latest], state(), dict(decision, canBlock=True), {'approved_tests': 'u'},
                               restart_step=None, role='author'), {'progress_from': 'o1'})
        rejected = dict(decision, rejected_by='r')
        refuses(self, 'invalid_steps', admit, latest, [latest], state(), rejected, {}, restart_step=None, role='fixer')
        self.assertEqual(admit(latest, [latest], state(), rejected, {}, restart_step='storage', role='fixer'),
                         {'rejected_by': 'r', 'progress_from': 'o1'})
        refuses(self, 'objective_held', admit, latest, [latest], state(pending=dict(verified_progress=True)),
                dict(decision, progress_from=None), {}, restart_step=None, role='author')
        restarted = dict(latest, restart_step='storage')
        refuses(self, 'invalid_steps', admit, latest, [restarted], state(haltEquivalent=True), decision,
                {'approved_tests': 't'}, restart_step='storage', role='fixer')

    def test_plans_are_continued_not_replaced(self):
        planned = attempt(1, 'COMPLETE', steps=STEPS, step='storage')
        self.assertIs(model.registered_plan([attempt(0, 'COMPLETE'), planned], 'compile'), planned)
        refuses(self, 'objective_changed', model.registered_plan, [planned], 'other')
        model.require_unplanned(None)
        refuses(self, 'invalid_steps', model.require_unplanned, STEPS)
        refuses(self, 'invalid_steps', model.check_plan_request, None, new_steps=None, milestones='m.json',
                restart_step=None, role='author')
        refuses(self, 'invalid_steps', model.check_plan_request, STEPS, new_steps=None, milestones=None,
                restart_step='storage', role='author')
        model.check_plan_request(STEPS, new_steps=None, milestones=None, restart_step='storage', role='fixer')

    def test_checkpoint_selection(self):
        self.assertEqual(model.select_checkpoint(STEPS, STEPS[1], None, None), STEPS[1])
        self.assertEqual(model.select_checkpoint(STEPS, None, None, None), STEPS[1])
        self.assertEqual(model.select_checkpoint(STEPS, STEPS[1], 'storage', None), STEPS[0])
        refuses(self, 'invalid_steps', model.select_checkpoint, STEPS, STEPS[0], 'storage', None)
        refuses(self, 'invalid_steps', model.select_checkpoint, STEPS, STEPS[0], None, ['src'])
        history = [attempt(1, 'PARTIAL', evidence=[{'sha256': 'e'}], progress=dict(fingerprints={'x': {'k': 'f'}}))]
        self.assertEqual(model.checkpoint_fields(STEPS, STEPS[0], history),
                         dict(steps=STEPS, step='storage', persistence=True, fresh_after_repair=['e'],
                              milestone_exclude={'x': ['f']}))
        plans = model.milestone_plans([dict(step='storage', milestones=[dict(id='m1')])])
        self.assertEqual(plans, {'storage': [dict(id='m1')]})
        self.assertEqual(model.decomposition_reserved(STEPS, None, STEPS[0], plans), {'storage', 'integrate', 'm1'})
        refuses(self, 'invalid_steps', model.decomposition_reserved, STEPS, plans['storage'], STEPS[0], plans)

    def test_review_requires_integrated_fresh_evidence(self):
        model.require_integration([], {})
        refuses(self, 'unaccepted_handoff', model.require_integration, [attempt(1, 'PARTIAL')], {})
        first = attempt(1, 'COMPLETE', steps=STEPS, step='storage', evidence=[{'sha256': 'e1'}])
        last = attempt(2, 'COMPLETE', steps=STEPS, step='integrate', evidence=[{'sha256': 'e2'}])
        model.require_integration([first, last], dict(evidence=[{'sha256': 'e2'}]))
        refuses(self, 'integration_required', model.require_integration, [first, last], dict(evidence=[{'sha256': 'e1'}]))
        refuses(self, 'integration_required', model.require_integration, [first], dict(evidence=[]))

    def test_exhaustion_counts_only_real_originals(self):
        stalled = dict(disposition='stalled', assignment='writer', attempt=1)
        self.assertTrue(model.exhaustion_demonstrated([stalled], [attempt(1, 'PARTIAL')]))
        self.assertFalse(model.exhaustion_demonstrated([stalled], [attempt(1, 'COMPLETE')]))
        self.assertFalse(model.exhaustion_demonstrated([stalled], []))
        strategy = dict(stalled, disposition='strategy')
        self.assertFalse(model.exhaustion_demonstrated([strategy], [attempt(1, 'PARTIAL')]))
        self.assertTrue(model.exhaustion_demonstrated(
            [strategy, dict(stalled, disposition='prepared', dispatch='d1')], [attempt(1, 'PARTIAL')]))

    def test_continuation_follows_the_accepted_original(self):
        check = model.check_continuation
        observers = dict(recheck_after=never, current_children=never, rejections=never, current_partial=never)
        refuses(self, 'objective_held', check, {}, [{'state': 'unknown'}], never, **observers)
        check({}, [], never, **observers)
        previous = attempt(1, 'COMPLETE')
        check(dict(progress_from='o1'), [], lambda: [previous], **observers)
        refuses(self, 'dispatch_stale', check, dict(progress_from='o0'), [], lambda: [previous], **observers)
        refuses(self, 'dispatch_stale', check, dict(progress_from='o1', rejected_by='r'), [], lambda: [previous],
                **dict(observers, rejections=lambda item: []))
        refuses(self, 'dispatch_stale', check, dict(progress_from='o1'), [], lambda: [attempt(1, 'PARTIAL')],
                **dict(observers, current_partial=lambda item: False))
        refuses(self, 'dispatch_stale', check, dict(recheck={'after': 'o1'}, persistence=True), [], lambda: [],
                **dict(observers, recheck_after=lambda attempts: None))

    def test_objective_decision(self):
        decide = model.objective_decision
        observers = dict(holds=lambda: [], current_children=never, current_partial=never, rejection=never)
        self.assertEqual(decide([attempt(1, 'PENDING')], state(), **observers)['actions'], ['reconcile'])
        held = decide([attempt(1, 'COMPLETE')], state(), **dict(observers, holds=lambda: [{'state': 'unknown'}]))
        self.assertEqual((held['actions'], held['canBlock']), (['reconcile'], True))
        self.assertEqual(decide([attempt(1, 'COMPLETE')], state(), **observers)['actions'], ['review'])
        self.assertEqual(decide([attempt(1, 'PARTIAL')], state(), **observers)['actions'], ['settle'])
        stop = attempt(1, 'IMPEDIMENT', impediment=dict(category='authorization'))
        self.assertEqual(decide([stop], state(), **observers)['actions'], ['ask'])
        resolved = dict(disposition='resolved', assignment='writer', attempt=1, reason='r', expected='e')
        partial = attempt(1, 'PARTIAL', steps=STEPS, step='storage')
        cont = decide([partial], state(records=[resolved]), **dict(observers, current_partial=lambda: True))
        self.assertEqual((cont['actions'], cont['progress_from']), (['continue'], 'o1'))
        exhausted = state(records=[dict(resolved, disposition='stalled')], exhausted=True, haltEquivalent=True,
                          actions=['ask', 'exhausted'])
        blocked = decide([attempt(1, 'NO_PROGRESS')], exhausted, **observers)
        self.assertEqual((blocked['actions'], blocked['canBlock'], blocked['resetAvailable'], blocked['resetAction']),
                         (['exhausted'], True, True, 'request_reset'))
        recovered = attempt(1, 'IMPEDIMENT', impediment=dict(category='defect'))
        refuses(self, 'objective_inconsistent', decide, [recovered],
                state(records=[resolved], haltEquivalent=True, actions=[]), **observers)

    def test_rejected_integration_reopens_once(self):
        latest = attempt(1, 'COMPLETE', steps=STEPS, step='integrate')
        done = [attempt(0, 'COMPLETE', steps=STEPS, step='storage'), latest]
        observers = dict(holds=lambda: [], current_children=never, current_partial=never, rejection=lambda: 'r')
        repair = model.objective_decision(done, state(haltEquivalent=True), **observers)
        self.assertEqual((repair['actions'], repair['rejected_by'], repair['restartSteps']),
                         (['repair'], 'r', ['storage', 'integrate']))

    def test_blockability(self):
        block = model.check_blockable
        block([], [{'state': 'unknown'}], never)
        refuses(self, 'review_recovery', block, [], [], lambda: [dict(canBlock=False, round='r', action='a', reason='x')])
        refuses(self, 'decision_required', block, [], [], lambda: [dict(canBlock=True)])
        block([], [], lambda: [dict(canBlock=True)], 'owner decides')
        refuses(self, 'decision_required', block, [dict(canBlock=True, actions=['exhausted'])], [], lambda: [], ' ')
        refuses(self, 'recovery_required', block, [dict(canBlock=False, actions=['repair'])], [], lambda: [])
        block([dict(canBlock=False, actions=['review'])], [], lambda: [])
        self.assertEqual(model.close_objectives([dict(actions=['review'], canBlock=True, gate='code')]),
                         [dict(actions=[], canBlock=False, gate='code')])


class SettlementTest(unittest.TestCase):
    def test_settlement_by_disposition(self):
        stalled = dict(disposition='stalled', assignment='writer', attempt=1)
        resolved = dict(stalled, disposition='resolved')
        self.assertIs(attempt_settlement([stalled], attempt(1, 'NO_PROGRESS')), stalled)
        self.assertIsNone(attempt_settlement([resolved], attempt(1, 'NO_PROGRESS')))
        self.assertIsNone(attempt_settlement([resolved], attempt(1, 'IMPEDIMENT')))
        self.assertIs(attempt_settlement([dict(resolved, reason='r', expected='e')], attempt(1, 'IMPEDIMENT'))['reason'], 'r')
        self.assertIsNone(attempt_settlement([dict(stalled, disposition='reset')], attempt(1, 'PARTIAL')))

    def test_a_partial_funds_one_continuation(self):
        first = attempt(1, 'PARTIAL', step='storage')
        self.assertFalse(partial_consumed([first, attempt(2, 'PARTIAL', step='storage')]))
        self.assertTrue(partial_consumed([first, attempt(2, 'PARTIAL', step='storage', progress_from='o1')]))

    def test_terminal_entries_must_match_the_original(self):
        check = check_objective_settlement
        fields = dict(disposition='resolved', prerequisite='compile', assignment='writer', attempt=1)
        check(dict(fields, disposition='prepared'), never, never, never)
        refuses(self, 'objective_pending', check, fields, lambda: [attempt(1, 'PENDING')], never, never)
        refuses(self, 'recovery_required', check, fields, lambda: [attempt(1, 'NO_PROGRESS')], never, never)
        refuses(self, 'recovery_required', check, dict(fields, disposition='stalled'),
                lambda: [attempt(1, 'COMPLETE')], never, never)
        refuses(self, 'recovery_required', check, fields, lambda: [attempt(1, 'IMPEDIMENT')], never, never)
        refuses(self, 'objective_held', check, dict(fields, reason='r', expected='e'),
                lambda: [attempt(1, 'IMPEDIMENT')], never, lambda: True)
        repeated = [attempt(1, 'PARTIAL', step='s'), attempt(2, 'PARTIAL', step='s', progress_from='o1')]
        refuses(self, 'recovery_required', check, dict(fields, attempt=2), lambda: repeated, lambda: False, never)
        check(dict(fields, attempt=2), lambda: repeated, lambda: True, never)


class ReviewRecommendationTest(unittest.TestCase):
    def test_contextual_recommendation(self):
        route = dict(action='start', reason='Missing', used_writers=['a'], predecessor=None, previous_round=0)
        prepared = contextual_recommendation('round', dict(round=1), None, route)
        self.assertEqual((prepared['action'], prepared['attempt'], prepared['excludeWriters']), ('prepare', 1, ['a']))
        held = contextual_recommendation('round', dict(round=1), dict(attempt=1),
                                         dict(route, action='continue', previous_round=1, predecessor='b'))
        self.assertEqual(held['action'], 'hold')
        asked = contextual_recommendation('round', dict(round=1), None, dict(route, action='request_decision'))
        self.assertTrue(asked['canBlock'])


class HoldTest(unittest.TestCase):
    RECORD = dict(sequence=1, action='record', attempt='replay-1', effects=['push'])
    RESOLVE = dict(sequence=2, action='resolve', attempt='replay-1', replaces=None, authorized=True,
                   evidence='evidence/x.log', sha256=DIGEST)

    def test_effects_are_unique_single_lines(self):
        self.assertEqual(model.hold_effects([' push ']), ['push'])
        refuses(self, 'invalid_effect', model.hold_effects, ['a\nb'])
        refuses(self, 'duplicate_effect', model.hold_effects, ['a', 'a '])

    def test_ledger_and_projection(self):
        model.validate_hold_events([self.RECORD, self.RESOLVE])
        refuses(self, 'hold_invalid', model.validate_hold_events, [self.RECORD, dict(self.RECORD, sequence=2)])
        refuses(self, 'hold_invalid', model.validate_hold_events, [dict(self.RESOLVE, sequence=1)])
        self.assertEqual(model.project_holds([self.RECORD, self.RESOLVE], lambda event: True),
                         [dict(attempt='replay-1', effects=['push'], state='resolved')])
        self.assertEqual(model.project_holds([self.RECORD, self.RESOLVE], lambda event: False)[0]['state'], 'unknown')
        self.assertTrue(model.effects_unknown([dict(state='unknown')]))

    def test_resolution_cites_independent_evidence(self):
        self.assertEqual(model.hold_evidence_path('round/evidence/x.log', DIGEST), 'round/evidence/x.log')
        refuses(self, 'invalid_digest', model.hold_evidence_path, 'evidence/x.log', 'A' * 64)
        for path in ('/evidence/x', 'evidence//x', 'holds/evidence/x', 'x.log', './evidence/x', 'evidence/../x', '.'):
            with self.subTest(path=path):
                refuses(self, 'invalid_path', model.hold_evidence_path, path, DIGEST)

    def test_records_and_resolutions(self):
        refuses(self, 'attempt_used', model.require_new_hold, [self.RECORD], 'replay-1')
        model.require_new_hold([self.RECORD], 'replay-2')
        refuses(self, 'authorization_required', model.require_hold_authorization, False)
        holds = {'replay-1': dict(state='unknown', effects=['push'])}
        self.assertEqual(model.hold_resolution(holds, [self.RECORD, self.RESOLVE], 'replay-1')[1], 2)
        refuses(self, 'hold_not_open', model.hold_resolution, {}, [], 'replay-1')


class JournalTest(unittest.TestCase):
    PIN = dict(ticket='T-1', attempt=1, dispatch_sha256=DIGEST)

    def test_managed_journal_histories(self):
        self.assertTrue(model.legacy_journal(b'# Factory run\nrest'))
        self.assertFalse(model.legacy_journal(b'---\n'))
        fields = dict(journal='factory-v1', run='r', factory_run='/j', attempts=[self.PIN])
        self.assertEqual(model.journal_histories(fields, 'body', 'r', '/j'), {'T-1': [self.PIN]})
        refuses(self, 'invalid_journal', model.journal_histories, fields, 'body', 'other', '/j')
        refuses(self, 'invalid_journal', model.journal_histories, dict(fields, attempts=[self.PIN, dict(self.PIN, attempt=2)]),
                'body', 'r', '/j')

    def test_saved_inputs_and_attempts(self):
        self.assertEqual(model.saved_attempt(dict(ok=True, violations=[], data=dict(attempt=1))), dict(attempt=1))
        refuses(self, 'invalid_journal_input', model.saved_attempt, dict(ok=False))
        self.assertEqual(model.attempt_number('3'), 3)
        refuses(self, 'invalid_attempt', model.attempt_number, 'x')
        refuses(self, 'invalid_attempt', model.attempt_number, 0)
        self.assertEqual(model.journal_attempt([self.PIN], None), 1)
        refuses(self, 'journal_conflict', model.journal_attempt, [], None)

    def test_pins(self):
        model.require_next_attempt(2, [self.PIN])
        refuses(self, 'journal_conflict', model.require_next_attempt, 3, [self.PIN])
        self.assertTrue(model.pin_appends([], 1, self.PIN))
        self.assertFalse(model.pin_appends([self.PIN], 1, self.PIN))
        refuses(self, 'journal_conflict', model.pin_appends, [self.PIN], 1, dict(self.PIN, ticket='T-2'))
        model.check_pin(dict(ticket='T-1', attempt=1, sha256=DIGEST), dict(self.PIN, handoff={}))
        refuses(self, 'dispatch_digest', model.check_pin, dict(ticket='T-1', attempt=1, sha256='b' * 64), self.PIN)
        model.require_current_pin([self.PIN], 1)
        refuses(self, 'journal_conflict', model.require_current_pin, [dict(self.PIN, handoff={})], 1)

    def test_replacement_resumes_the_blocked_original(self):
        previous = dict(orchestrator='a', handoff=dict(outcome_status='BLOCKED', outcome_sha256=DIGEST))
        self.assertEqual(model.require_replacement_resume(previous, dict(orchestrator='b'), lambda: DIGEST),
                         previous['handoff'])
        refuses(self, 'invalid_resume', model.require_replacement_resume, previous, dict(orchestrator='a'), never)

    def test_handoffs(self):
        accepted = dict(self.PIN, handoff=dict(outcome_sha256='o'))
        self.assertEqual(model.handoff_digest('reconcile', [accepted], 1, {}), (accepted, 'o'))
        self.assertEqual(model.handoff_digest('accept', [self.PIN], 1, dict(outcome_sha256='n')), (self.PIN, 'n'))
        refuses(self, 'invalid_journal_input', model.handoff_digest, 'accept', [self.PIN], 1, {})
        refuses(self, 'journal_conflict', model.handoff_digest, 'reconcile', [self.PIN], 1, {})
        refuses(self, 'journal_conflict', model.handoff_digest, 'inspect', [self.PIN], 2, {})
        entry = dict(orchestrator='o', record='r', assignment='a', dispatch='d', outcome='out')
        data = dict(status='matched_outcome', launch_claim_present=True, writer='o', delivery_record='r',
                    assignment='a', dispatch='d', outcome='out')
        model.require_claimed_handoff(data, entry, 'x')
        refuses(self, 'journal_conflict', model.require_claimed_handoff, dict(data, writer='w'), entry, 'x')
        model.require_same_handoff(dict(handoff=dict(a=1)), dict(a=1))
        refuses(self, 'journal_conflict', model.require_same_handoff, dict(handoff=dict(a=1)), dict(a=2))

    def test_owner_report(self):
        owner = dict(attempt=1, sha256=DIGEST, after_reports=0)
        brief = dict(reports=[dict(after_rounds=1)], rounds=['r'])
        report = dict(status='BLOCKED')
        model.require_owner_report(report, owner, 1, dict(dispatch_sha256=DIGEST), brief, 'BLOCKED', 'why')
        refuses(self, 'invalid_report', model.require_owner_report, report, owner, 1, dict(dispatch_sha256=DIGEST),
                brief, 'BLOCKED', ' ')


TICKET = dict(record='/rec', run='r', ticket='T-1', dispatch='/d', assignment='o-01', attempt=1, outcome='/out',
              orchestrator='o', sha256=DIGEST, feedback='/f')


class OwnershipTest(unittest.TestCase):
    def test_dispatch_identity(self):
        self.assertEqual(model.orchestrator(dict(writer='w', orchestrator='o')), 'o')
        refuses(self, 'dispatch_identity', model.orchestrator, dict(writer='o', orchestrator='o'))
        self.assertEqual(model.ticket_dispatch_attempt('ticket-dispatch.md'), 1)
        self.assertEqual(model.ticket_dispatch_attempt('ticket-dispatch-03.md'), 3)
        self.assertIsNone(model.ticket_dispatch_attempt('ticket-dispatch-3.md'))
        refuses(self, 'dispatch_identity', model.require_dispatch_pin, dict(run='r', ticket='T', attempt=2), 'r', 'T', 1)
        model.require_orchestrator_name('ticket-1')
        refuses(self, 'dispatch_identity', model.require_orchestrator_name, 'Ticket')
        model.check_dispatch_refs(dict(branch='b', base='main'))
        refuses(self, 'dispatch_identity', model.check_dispatch_refs, dict(branch=' b', base='main'))
        identity = dict(run='r', attempt=1)
        model.require_dispatch_identity(dict(identity, dispatch='/d'), identity, '/d')
        refuses(self, 'dispatch_identity', model.require_dispatch_identity, dict(identity, dispatch='/x'), identity, '/d')
        refuses(self, 'dispatch_identity', model.require_preserved_refs, dict(repository='a', branch='b', base='c'),
                dict(repository='a', branch='b', base='d'))
        refuses(self, 'dispatch_identity', model.require_no_answer_binding, dict(answer_binding={}))

    def test_launch_claims(self):
        expected = dict(dispatch='/d', name='o', attempt=1)
        self.assertTrue(model.launch_claim(None))
        self.assertTrue(model.launch_claim(dict(state='unknown')))
        self.assertFalse(model.launch_claim(dict(expected)))
        self.assertFalse(model.launch_claim(dict(expected), expected))
        self.assertTrue(model.launch_claim(dict(expected, name='x'), expected))
        self.assertTrue(model.launch_claim(dict(expected, extra=1), expected))

    def test_bodies(self):
        self.assertEqual(model.require_markdown('# Handoff\n', 'm'), '# Handoff\n')
        for body in ('', '---\nx', 'a\x01'):
            with self.subTest(body=body):
                self.assertEqual(str(refuses(self, 'invalid_body', model.require_markdown, body, 'm')), 'm')
        refuses(self, 'invalid_report', model.require_markdown, ' ', 'm', 'invalid_report')

    def test_replacements(self):
        prior = dict(status='matched_outcome', outcome_status='BLOCKED', launch_claim_present=True, attempt=1,
                     dispatch_sha256='d', outcome_sha256='o', run='r', ticket='T', delivery_record='/rec')
        saved = dict(ok=True, violations=[], data=prior)
        self.assertIs(model.blocked_reconciliation(saved), prior)
        refuses(self, 'invalid_resume', model.blocked_reconciliation, dict(saved, ok=False))
        model.require_reconciled_ticket(prior, 'r', 'T', '/rec')
        refuses(self, 'invalid_resume', model.require_reconciled_ticket, prior, 'r', 'U', '/rec')
        rows = [(1, None, None, 'a-01'), (2, None, None, 'b-02')]
        model.require_distinct_replacement('c', dict(orchestrator='b'), 'c-03', 3, lambda: rows)
        refuses(self, 'dispatch_identity', model.require_distinct_replacement, 'b', dict(orchestrator='b'), 'b-03', 3, never)
        refuses(self, 'dispatch_identity', model.require_distinct_replacement, 'a', dict(orchestrator='b'), 'a-01', 3,
                lambda: rows)

    def test_ownership_history(self):
        self.assertEqual(model.recorded_ownership(dict(owner='o')), ([dict(owner='o', after_reports=0)], True))
        refuses(self, 'invalid_brief', model.recorded_ownership, dict(owner='o', ownership={}))
        self.assertEqual(model.ownership_step(dict(attempt=2, after_reports=1), 1, 0, ['r'], '/j'), (2, 1))
        refuses(self, 'invalid_brief', model.ownership_step, dict(attempt=1, after_reports=0), 1, 0, [], '/j')
        refuses(self, 'invalid_brief', model.ownership_step, dict(attempt=2, after_reports=2), 1, 0, ['r'], '/j')
        opened = dict(run='r', ticket='T', factory_run='/j', record='/rec')
        fields = dict(opened, writer='w', orchestrator='o', attempt=2, outcome='/out')
        model.require_owner_dispatch(dict(owner='o'), fields, 2, opened, '/out')
        refuses(self, 'dispatch_identity', model.require_owner_dispatch, dict(owner='x'), fields, 2, opened, '/out')
        refuses(self, 'dispatch_identity', model.require_owner_dispatch, dict(owner='o'),
                dict(fields, attempt=1, answer_binding={}), 1, opened, '/out')
        refuses(self, 'invalid_brief', model.require_original_owner, [dict(owner='x', after_reports=0)], dict(owner='o'))

    def test_ticket_reconciliation(self):
        fields = dict(run='r', ticket='T', attempt=1, factory_run='/j', record='/rec', outcome='/out')
        model.require_pinned_ticket_dispatch(fields, 'r', 'T', 1, '/j', '/rec', '/out')
        refuses(self, 'dispatch_identity', model.require_pinned_ticket_dispatch, fields, 'r', 'T', 2, '/j', '/rec', '/out')
        outcome = dict(writer='o', attempt=1, status='BLOCKED', run='r')
        self.assertTrue(model.ticket_outcome_matches(outcome, dict(run='r'), '/rec', 'o'))
        self.assertFalse(model.ticket_outcome_matches(dict(outcome, status='DONE'), dict(run='r'), '/rec', 'o'))
        self.assertFalse(model.ticket_outcome_matches(dict(outcome, record='/x'), dict(run='r'), '/rec', 'o'))

    def test_current_scope(self):
        class Name(str):
            name = property(lambda self: str(self))
        rows = [(1, Name('ticket-dispatch.md'), None, 'o-01', None, dict(outcome='/x/outcome-01.md'))]
        owner = dict(attempt=1, owner='o')
        model.require_current_scope(rows, owner, None, ['ticket-dispatch.md.launch.json'], ['outcome-01.md'])
        refuses(self, 'invalid_resume', model.require_current_scope, rows, owner, None, ['other.launch.json'], [])
        refuses(self, 'invalid_resume', model.require_current_scope, rows, owner, dict(attempt=2, orchestrator='o'), [], [])
        model.require_active_ticket(TICKET, dict(sha256=DIGEST, owner='o'), False)
        refuses(self, 'dispatch_identity', model.require_active_ticket, TICKET, dict(sha256=DIGEST, owner='o'), True)

    def test_blocked_resume(self):
        owner = dict(owner='o', attempt=1, after_reports=0)
        data = dict(ownership=[owner], report=dict(status='BLOCKED', writer='o'), planning={'path': 'p'},
                    rounds=[dict(assignments=[dict(launchState='accepted')])])
        brief = dict(reports=[dict(after_rounds=1)])
        self.assertEqual(model.require_blocked_run(True, data, brief), (owner, data['report']))
        refuses(self, 'invalid_resume', model.require_blocked_run, False, data, brief)
        model.require_resumable_status('Blocked', None, {}, 'x', never)
        model.require_resumable_status('Ready', None, dict(preflight_ticket_sha256='x', outcome='o'), 'x', lambda: True)
        refuses(self, 'invalid_resume', model.require_resumable_status, 'Ready', None,
                dict(preflight_ticket_sha256='x', outcome='o'), 'x', lambda: False)
        refuses(self, 'invalid_resume', model.require_resumable_status, 'Blocked', 'Ready', {}, 'x', never)
        refuses(self, 'invalid_resume', model.require_resumable_status, 'Blocked', None,
                dict(preflight_ticket_sha256='x'), 'x', never)
        matched = dict(ok=True, data=dict(launch_claim_present=True, outcome_status='BLOCKED'))
        model.require_matched_blocked(matched, None, {})
        refuses(self, 'invalid_resume', model.require_matched_blocked, matched, matched['data'], {})

    def test_submission(self):
        owner = dict(owner='o', attempt=1, after_reports=0, sha256=DIGEST)
        report = dict(status='COMPLETE', writer='o', closure_sha256=DIGEST)
        rounds = [dict(assignments=[dict(launchState='settled')])]
        model.require_completed_report(report, owner, [dict(after_rounds=1)], rounds)
        refuses(self, 'invalid_report', model.require_completed_report, dict(report, closure_sha256='x'), owner,
                [dict(after_rounds=1)], rounds)
        model.require_done_ticket(dict(status='Done', verificationReportSha256='s'), dict(sha256='s'))
        refuses(self, 'invalid_ticket', model.require_done_ticket, dict(status='Blocked'), dict(sha256='s'))
        refuses(self, 'invalid_report', model.require_done_ticket, dict(status='Done'), dict(sha256='s'))
        refuses(self, 'invalid_report', model.require_assigned_closure, dict(record='/x', report_sha256='s'), '/rec',
                dict(sha256='s'))
        env = dict(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_WORKER_NAME='o',
                   SOFTWARE_FACTORY_ASSIGNMENT_ID='o-01')
        model.require_ticket_owner(TICKET, owner, env)
        refuses(self, 'dispatch_identity', model.require_ticket_owner, TICKET, owner,
                dict(env, SOFTWARE_FACTORY_DISPATCH='/other'))
        model.require_report_fields(dict(status='COMPLETE'), dict(status='COMPLETE', extra=1))
        refuses(self, 'invalid_report', model.require_report_fields, dict(attempt='1'), dict(attempt=1))


class BlockedTest(unittest.TestCase):
    def test_blocked_report_and_link(self):
        fields = model.blocked_fields(TICKET, [], 'c')
        self.assertEqual((fields['writer'], fields['claim_sha256'], fields['status']), ('o', 'c', 'BLOCKED'))
        model.require_current_blocked(1, ['l'], 2, ['a', 'b'])
        refuses(self, 'invalid_report', model.require_current_blocked, 1, ['l', 'm'], 2, ['a', 'b'])
        refuses(self, 'dispatch_identity', model.require_owner_attempt, dict(attempt=1), 2)
        refuses(self, 'dispatch_digest', model.require_owner_ticket, TICKET, dict(sha256='b' * 64, owner='o'))
        link = dict(expected=lambda: fields, path='/report', link_sha256='s', report_body=lambda: 'why')
        model.check_blocked_link({}, {}, 'why', **dict(link, expected=never, report_body=never))
        outcome = dict(fields, report='/report', report_sha256='s')
        model.check_blocked_link(dict(fields, outcome='/out'), outcome, 'why', **link)
        refuses(self, 'invalid_resume', model.check_blocked_link, dict(fields, outcome='/out'), outcome, 'other', **link)


class RunTest(unittest.TestCase):
    DATA = dict(planning_root='/p', worktree='/w')

    def test_access(self):
        self.assertEqual(model.assigned_attempt('ticket_orchestrator', '2', None), '2')
        self.assertEqual(model.assigned_attempt(None, '2', '3'), '3')
        refuses(self, 'dispatch_identity', model.assigned_attempt, 'ticket_orchestrator', '2', '3')
        standalone = model.delivery_access(self.DATA, None)
        self.assertNotIn('dispatch', standalone)
        self.assertNotIn('assignment block-ticket', standalone['delivery']['operations'])
        factory = model.delivery_access(self.DATA, dict(path='/t.md'), dict(dispatch='/d', feedback='/f', outcome='/o'))
        self.assertEqual(factory['planning']['writes'], dict(ticket='/t.md', outcome='/o', question='question create',
                                                             feedback=None))
        self.assertIn('assignment block-ticket', factory['delivery']['operations'])

    def test_init_and_handover_identity(self):
        refuses(self, 'dispatch_identity', model.require_assigned_record, 'ticket_orchestrator', '/a', None)
        model.require_assigned_record(None, None, None)
        refuses(self, 'invalid_layout', model.require_pinned_run, dict(run='r', ticket='T', factory_run='/j'), 'r', 'U', None)
        refuses(self, 'invalid_layout', model.require_pinned_run, dict(run='r', ticket='T', factory_run='/j'), 'r', 'T', '/k')
        refuses(self, 'dispatch_identity', model.require_assigned_owner, 'a', 'b')
        self.assertEqual(model.initial_ownership(1), [(1, False)])
        self.assertEqual(model.initial_ownership(3), [(1, True), (3, False)])
        refuses(self, 'invalid_recovery', model.require_successor_pin, dict(digest='d'), [])
        refuses(self, 'dispatch_identity', model.require_latest_assignment, 2, 3)
        refuses(self, 'dispatch_identity', model.require_advancing, 2, [dict(attempt=2)])
        refuses(self, 'dispatch_identity', model.require_replacement_owner, dict(owner='o', sha256='d'), 'o', 'e')
        refuses(self, 'review_independence', model.require_independent, 'o', 'o', lambda: False)
        model.require_independent('o', 'o', lambda: True)
        model.require_independent('w', 'o', never)

    def test_brief_writers(self):
        factory = dict(factory_run='/j')
        env = dict(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_WORKER_NAME='o',
                   SOFTWARE_FACTORY_ASSIGNMENT_ID='o-01')
        model.require_brief_writer(factory, 'o', dict(attempt=1), env, TICKET)
        model.require_brief_writer(factory, 'o', dict(attempt=1), dict(env, SOFTWARE_FACTORY_DISPATCH='/d'), TICKET)
        refuses(self, 'dispatch_identity', model.require_brief_writer, factory, 'o', dict(attempt=2), env, TICKET)
        # ADR-014: a process launched for another dispatch is not the owner, for the brief as for submission.
        other = dict(env, SOFTWARE_FACTORY_DISPATCH='/other')
        refuses(self, 'dispatch_identity', model.require_brief_writer, factory, 'o', dict(attempt=1), other, TICKET)
        refuses(self, 'dispatch_identity', model.require_ticket_owner, TICKET, dict(owner='o', attempt=1, sha256=DIGEST),
                other)
        standalone = dict(factory_run=None, record='/rec', run='r', ticket='T')
        model.require_brief_writer(standalone, 'o', {}, {})
        refuses(self, 'dispatch_identity', model.require_brief_writer, standalone, 'o', {},
                dict(SOFTWARE_FACTORY_RUN_ID='other'))
        pinned = dict(record='/rec', run='r', ticket='T')
        model.require_pinned_brief(pinned, pinned)
        refuses(self, 'invalid_brief', model.require_pinned_brief, pinned, pinned, ' ')
        refuses(self, 'brief_invalid', model.require_resumable_brief, dict(pinned, rounds=None), '/rec', pinned)

    def test_route_corrections(self):
        self.assertEqual(model.correction_scope(True, None, False), 'ticket')
        self.assertIsNone(model.correction_scope(True, None, True))
        self.assertEqual(model.correction_scope(True, 'slice-01', True), 'slice-01')
        refuses(self, 'invalid_route', model.correction_scope, False, 'ticket', False)

    def test_resume_findings(self):
        item = dict(assignment='a', attempt=1, writer='w', sha256=DIGEST, dispatch='/d', outcome='/o')
        self.assertTrue(model.assignment_identity(item, '/d', '/o'))
        self.assertFalse(model.assignment_identity(dict(item, attempt='1'), '/d', '/o'))
        refuses(self, 'review_independence', model.owner_assigned, 'o', [dict(owner='o')], lambda: False)
        self.assertTrue(model.accepts_outcome('x', 'x', 'COMPLETE', 'verifier'))
        self.assertFalse(model.accepts_outcome('x', 'x', 'COMPLETE', 'reviewer'))
        self.assertIn('REQUEST_CHANGES', model.RECOGNIZED_OUTCOMES)
        violation, judgment = model.retry_findings('compile', dict(unknown=True, haltEquivalent=True))
        self.assertEqual(violation['code'], 'retry_unknown')
        self.assertIn('compile', judgment)
        self.assertEqual(model.retry_findings('compile', dict(unknown=False, haltEquivalent=False)), (None, None))


class TransferTest(unittest.TestCase):
    def test_writer_classification(self):
        classify = model.classify_writer
        self.assertTrue(model.obstructed('unknown', {'id': 's'}))
        self.assertEqual(classify('legacy', 'idle', None, SETTLED, never_launched=True), 'not_launched')
        self.assertEqual(classify('released', 'working', None, SETTLED), 'held')
        self.assertEqual(classify('retired', 'idle', None, SETTLED), 'retired')
        self.assertEqual(classify('legacy', 'idle', None, SETTLED), 'observed_inactive')
        self.assertEqual(classify('legacy', 'missing', None, SETTLED), 'legacy_unknown')
        self.assertEqual(classify('legacy', 'missing', None, SETTLED, instance='live'), 'held')
        self.assertEqual(classify('active', 'idle', None, SETTLED), 'held')
        self.assertTrue(model.writers_closed({'d': 'legacy_unknown'}, {'d'}))
        self.assertFalse(model.writers_closed({'d': 'legacy_unknown'}, set()))

    def test_transfer(self):
        refuses(self, 'execution_held', model.require_blocked_handoff, dict(handoff=dict(outcome_status='COMPLETE')), never)
        refuses(self, 'execution_held', model.require_blocked_handoff, dict(handoff=dict(outcome_status='BLOCKED')),
                lambda: [1])
        delivery = dict(report_status='BLOCKED', violations=[], pending_retries=[], workers=[dict(publication='accepted')])
        model.require_transferable_delivery(delivery)
        refuses(self, 'execution_held', model.require_transferable_delivery,
                dict(delivery, workers=[dict(publication='missing')]))
        self.assertEqual(model.transfer_action({'a': 'held', 'b': 'legacy_unknown'}), 'hold')
        self.assertEqual(model.transfer_action({'b': 'legacy_unknown'}), 'request_legacy')
        self.assertEqual(model.transfer_action({'b': 'retired'}), 'proceed')
        self.assertEqual(model.handoff_entry(['a', 'b'], 2), 'b')
        refuses(self, 'execution_held', model.handoff_entry, ['a'], 2)
        self.assertEqual(model.owner_entry(['a', 'b'], 1), 'a')
        refuses(self, 'execution_held', model.owner_entry, ['a', 'b', 'c'], 1)

    def test_legacy_attestation(self):
        model.require_historical_closure(dict(settlement='s'), {})
        model.require_historical_closure(dict(outcome='o'), dict(orchestrator='x'))
        model.require_historical_closure(dict(outcome='o', receipt='r'), {})
        refuses(self, 'legacy_invalid', model.require_historical_closure, dict(outcome='o'), {})
        decision = dict(action='request_legacy', writers={'a': 'legacy_unknown', 'b': 'retired'})
        self.assertEqual(model.legacy_writers(decision), ['a'])
        refuses(self, 'legacy_held', model.legacy_writers, dict(decision, action='hold'))
        refuses(self, 'legacy_invalid', model.require_scheduled_delivery, dict(factory_run='/j', planning_root='/p'),
                dict(factory_run='/k'), '/p')
        refuses(self, 'legacy_stale', model.require_unchanged_request, dict(a=1), dict(a=2))

    def test_owner_approval(self):
        form, field, label = '<form/>', 'legacy_inactive', 'Confirm'
        model.check_session_header(dict(type='session', cwd='/p', id='s'), '/p', 'id', 's')
        refuses(self, 'reset_held', model.check_session_header, dict(type='session', cwd='/p', id='s'), '/p', 'id', 't')
        call = dict(message=dict(role='assistant', content=[dict(type='toolCall', name='ask', id='c',
                                                                 arguments=dict(html=form))]))
        answer = dict(message=dict(role='toolResult', toolCallId='c', toolName='ask', isError=False,
                                   details=dict(answers=[dict(name=field, answer=label)]),
                                   content=[dict(type='text', text='User answers: {"legacy_inactive": "approve"}')]))
        approval = model.owner_approval([(b'1\n', call), (b'2\n', answer)], form, field=field, label=label, session='/s')
        self.assertEqual((approval['call'], approval['session']), ('c', '/s'))
        denied = dict(message=dict(answer['message'], details=dict(answers=[dict(name=field, answer='Keep')])))
        refuses(self, 'reset_denied', model.owner_approval, [(b'1', call), (b'2', denied)], form, field=field,
                label=label, session='/s')
        refuses(self, 'approval_required', model.owner_approval, [(b'1', call)], form, field=field, label=label,
                session='/s')
        refuses(self, 'reset_held', model.owner_approval, [(b'x', None)], form, field=field, label=label, session='/s')


class ContinuityTest(unittest.TestCase):
    def test_delivery_state(self):
        state = model.delivery_state
        self.assertEqual(state([1], set(), 'idle', [], SETTLED), 'blocked')
        self.assertEqual(state([], {'effect_unknown'}, 'idle', [], SETTLED), 'blocked')
        self.assertEqual(state([], {'other'}, 'idle', [], SETTLED), 'unknown')
        self.assertEqual(state([], {'outcome_missing'}, 'idle', [dict(state='x', action='a')], SETTLED), 'attention')
        self.assertEqual(state([], set(), 'idle', [dict(state='working')], SETTLED), 'waiting')
        self.assertEqual(state([], set(), 'working', [], SETTLED), 'working')
        self.assertEqual(state([], set(), 'idle', [], SETTLED), 'idle')
        self.assertEqual(state([], set(), 'missing', [], SETTLED), 'missing')
        self.assertTrue(model.offers_wakes('attention', 'idle', [dict(state='settled')], SETTLED))
        self.assertFalse(model.offers_wakes('attention', 'idle', [dict(state='missing')], SETTLED))
        self.assertFalse(model.offers_wakes('attention', 'working', [], SETTLED))

    def test_ticket_state(self):
        self.assertEqual(model.ticket_handoff_state(dict(outcome_sha256='o'), 'COMPLETE'), ('done', None))
        self.assertEqual(model.ticket_handoff_state(dict(outcome_sha256='o'), 'BLOCKED'), ('blocked', None))
        self.assertEqual(model.ticket_handoff_state(None, 'COMPLETE'), ('handoff_ready', 'inspect_ticket_handoff'))
        self.assertEqual(model.ticket_state('waiting', 'idle', SETTLED), ('waiting', None))
        self.assertEqual(model.ticket_state('idle', 'working', SETTLED), ('working', None))
        self.assertEqual(model.ticket_state('idle', 'missing', SETTLED), ('interrupted', 'reconcile_same_pin'))
        self.assertEqual(model.ticket_state('idle', 'idle', SETTLED), ('idle', 'reconcile_same_pin'))
        self.assertEqual(model.ticket_state('attention', 'other', SETTLED), ('unknown', None))


class CoordinationTest(unittest.TestCase):
    def test_history_events(self):
        name = f'00000001-{DIGEST}.json'
        self.assertEqual(model.check_coordination_names([name]), [name])
        refuses(self, 'invalid_archive', model.check_coordination_names, [f'00000002-{DIGEST}.json'])
        event = dict(schema=model.COORDINATION_SCHEMA, run='r', action='journal pin', planning_root='/p',
                     files=[dict(path='/f', sha256=DIGEST)])
        self.assertIs(model.check_coordination_event(event, 'r'), event)
        refuses(self, 'invalid_archive', model.check_coordination_event, dict(event, planning_root='p'), 'r')
        refuses(self, 'invalid_archive', model.check_coordination_event, event, 'other')

    def test_history_readers(self):
        model.require_coordinator({})
        model.require_coordinator(dict(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator'))
        refuses(self, 'dispatch_identity', model.require_coordinator, dict(SOFTWARE_FACTORY_WORKER_NAME='w'))


SOURCE = dict(run='old', ticket='T', record='/rec', worktree='/w', holds=[dict(attempt='a', effects=['e'], state='resolved')])


class RecoveryTest(unittest.TestCase):
    def held(self, **fields):
        return dict(dict(state='held', source=SOURCE, digest='h', sequence=0), **fields)

    def test_ledger_sequence(self):
        name = f'000000-{DIGEST}.json'
        held = dict(state='held', previous=None, source=SOURCE)
        self.assertTrue(model.recovery_event_valid(held, None, None, name, DIGEST, 0, 'T'))
        self.assertFalse(model.recovery_event_valid(dict(held, state='preserved'), None, None, name, DIGEST, 0, 'T'))
        self.assertFalse(model.recovery_event_valid(held, None, None, name, DIGEST, 1, 'T'))
        preserved = dict(held, state='preserved', previous='h', snapshot='s')
        self.assertTrue(model.recovery_event_valid(preserved, self.held(), 'h', f'000001-{DIGEST}.json', DIGEST, 1, 'T'))

    def test_successors(self):
        adopted = dict(state='adopted', successor='new', planning_root='/p', source=SOURCE)
        self.assertTrue(model.successor_eligible(adopted, '/p', 'new'))
        model.require_successor(adopted, '/p', 'new', standalone=False, reuses_worktree=lambda: False)
        refuses(self, 'recovery_hold', model.require_successor, adopted, '/p', 'new', standalone=True,
                reuses_worktree=never)
        refuses(self, 'recovery_hold', model.require_successor, adopted, '/p', 'new', standalone=False,
                reuses_worktree=lambda: True)
        refuses(self, 'authorization_required', model.recovery_authorization, 'owner', ' ')
        refuses(self, 'invalid_recovery', model.require_ready_successor, dict(status='Ready', confirmed=False,
                                                                                planning_verified=True))
        refuses(self, 'invalid_recovery', model.require_initial_successor, dict(run='new', ticket='T', attempt=2),
                'new', 'T')
        refuses(self, 'invalid_recovery', model.require_bound_adoption, dict(recovery='x'), dict(digest='d'))
        model.require_bound_adoption(dict(recovery='a'), dict(digest='d', adoption='a'))
        model.require_bound_adoption({}, None)

    def test_orphan_evidence(self):
        self.assertTrue(model.holds_extend(['h1'], [dict(attempt='a', effects=['e'])], ['h1', 'h2'], SOURCE['holds']))
        self.assertFalse(model.holds_extend(['h1'], [dict(attempt='a', effects=['f'])], ['h1'], SOURCE['holds']))
        self.assertFalse(model.holds_extend(['h1'], [], ['h2'], []))
        refuses(self, 'recovery_hold', model.require_resolved_holds, dict(holds=[dict(state='unknown')]))
        model.require_orphan_pin(dict(delivery_root='/d', run='old', ticket='T'), '/d', SOURCE)
        refuses(self, 'invalid_recovery', model.require_orphan_pin, dict(delivery_root='/x', run='old', ticket='T'),
                '/d', SOURCE)
        self.assertTrue(model.excluded(('src', '.env.local')))
        self.assertTrue(model.excluded(('keys', 'server.pem')))
        self.assertFalse(model.excluded(('src', 'main.py')))

    def test_recovery_steps(self):
        step = model.recovery_step
        refuses(self, 'invalid_recovery', model.require_new_run, 'old', 'old')
        self.assertEqual(step('hold', None, SOURCE, orphan='old', successor='new', root='/p', extends=never),
                         (dict(state='held', source=SOURCE), None))
        refuses(self, 'invalid_recovery', step, 'hold', None, dict(SOURCE, run='other'), orphan='old', successor='new',
                root='/p', extends=never)
        fields, retry = step('preserve', self.held(), SOURCE, orphan='old', successor='new', root='/p', extends=never)
        self.assertEqual((fields['state'], retry), ('preserved', False))
        refuses(self, 'invalid_recovery', step, 'retire', self.held(), SOURCE, orphan='old', successor='new', root='/p',
                extends=never)
        preserved = self.held(state='preserved', archive='/a', snapshot='s')
        retire = dict(orphan='old', successor='new', root='/p', authorized_by='owner', reason='inactive', snapshot='s',
                      extends=never)
        refuses(self, 'authorization_required', step, 'retire', preserved, SOURCE, **retire)
        fields, _ = step('retire', preserved, SOURCE, **dict(retire, writers_inactive=True, effects_cleared=True))
        self.assertEqual((fields['writers_inactive'], fields['archive']), (True, '/a'))
        retired = dict(preserved, state='retired')
        fields, _ = step('adopt', retired, SOURCE, **retire)
        self.assertEqual((fields['successor'], fields['planning_root']), ('new', '/p'))
        refuses(self, 'invalid_recovery', step, 'refresh', self.held(), SOURCE, orphan='old', successor='new', root='/p',
                previous='h', authorized_by='owner', reason='r', extends=lambda: False)
        model.require_same_retry(dict(a=1, b=2), dict(a=1))
        refuses(self, 'invalid_recovery', model.require_same_retry, dict(a=1), dict(a=2))


class ClosureTest(unittest.TestCase):
    ROUTE = dict(mode='light', checklist=False, staged=False, docs_required=False, replay_required=False)
    DATA = dict(mode='light', replay_required=False, staged=False, architecture_drift=False, test_correction=False,
                baseline='red')

    def test_route_and_requirements(self):
        self.assertEqual(model.closure_route_mode(dict(self.ROUTE, checklist=True)), 'checklist')
        self.assertEqual(model.final_decisions('full', True, False), (('code', 'cumulative'),) * 2)
        self.assertEqual(model.final_decisions('light', False, True), (('final', 'ticket'), ('documentation', 'ticket')))
        self.assertEqual(model.closure_requirements(self.DATA, [self.ROUTE]), 'light')
        refuses(self, 'invalid_closure', model.closure_requirements, dict(self.DATA, staged=True), [self.ROUTE])
        refuses(self, 'invalid_closure', model.closure_requirements, dict(self.DATA, mode='checklist'), [self.ROUTE])
        refuses(self, 'invalid_closure', model.closure_requirements, dict(self.DATA, replay_required=True), [self.ROUTE])
        self.assertEqual(model.required_checks(self.DATA), {'setup', 'behavior', 'baseline'})
        self.assertEqual(model.required_checks(dict(self.DATA, mode='checklist', replay_required=True)),
                         {'setup', 'behavior', 'replay'})
        model.require_baseline_classification(self.DATA)
        refuses(self, 'invalid_closure', model.require_baseline_classification, dict(self.DATA, baseline='not_applicable'))

    def current(self):
        inputs = dict(revision='r1', baseline_revision='b0', evidence=[dict(path='log', sha256='e')], proof={})
        return {('final', 'ticket'): dict(path='/round', manifest='m', binding='x', test_boundary=False,
                                          inspection=dict(inputs=inputs), green=['log'], candidate_evidence=['log'])}

    def test_rounds_and_checks(self):
        current = self.current()
        final = ('final', 'ticket')
        selected = {final: dict(path='/round', manifest='m', binding='x', revision='r1')}
        self.assertEqual(model.verified_rounds(selected, current, final)[0]['gate'], 'final')
        refuses(self, 'invalid_closure', model.verified_rounds, {final: dict(selected[final], revision='r2')}, current, final)
        self.assertIsNone(model.approved_matrix(self.DATA, current, final, 'b0'))
        refuses(self, 'invalid_closure', model.approved_matrix, self.DATA, current, final, 'b1')
        checks = [dict(name=name, status='passed', evidence='log', revision='b0' if name == 'baseline' else 'r1')
                  for name in ('setup', 'behavior', 'baseline')]
        options = dict(baseline='b0', revision='r1', evidence={'log': 'e'}, final=final, current=current, matrix=None,
                       required={'setup', 'behavior', 'baseline'}, matches_baseline=lambda digest: digest == 'e')
        model.check_closure_checks(checks, **options)
        refuses(self, 'invalid_closure', model.check_closure_checks, checks[:2], **options)
        refuses(self, 'invalid_closure', model.check_closure_checks, checks, **dict(options, matches_baseline=lambda d: False))
        refuses(self, 'invalid_closure', model.check_closure_checks, [dict(checks[0], status='failed')], **options)

    def test_slices_and_renewals(self):
        current = {('tests', 'plan'): dict(inspection=dict(inputs=dict(slices=['s1']))),
                   ('tests', 's1'): dict(inspection=dict(inputs=dict(revision='b0', proof=dict(red='x')))),
                   ('code', 's1'): dict(inspection=dict(inputs=dict(revision='c1', proof=dict(green='y'))))}
        proof = dict(red='x', green='y', baseline_revision='b0', revision='c1')
        model.check_slice_proofs(dict(slices=['s1'], slice_proofs={'s1': proof}), current, 'b0')
        refuses(self, 'invalid_closure', model.check_slice_proofs, dict(slices=['s1'], slice_proofs={'s1': {}}), current, 'b0')
        model.check_renewal_flags(dict(architecture_drift=True, test_correction=False),
                                  [dict(architecture_drift=True, test_correction=False)])
        refuses(self, 'invalid_closure', model.check_renewal_flags, dict(architecture_drift=False, test_correction=False),
                [dict(architecture_drift=True, test_correction=False)])

    def test_manifest_and_report(self):
        data = model.closure_manifest('/rec', 'T', self.ROUTE, [], self.current(), [('setup', 'log')], 'red')
        self.assertEqual((data['revision'], data['baseline'], data['baseline_revision']), ('r1', 'red', 'b0'))
        self.assertEqual(data['checks'], [dict(name='setup', evidence='log', status='passed', revision='r1')])
        self.assertEqual(data['rounds'], [dict(path='/round', manifest='m', binding='x', revision='r1')])
        report = dict(status='COMPLETE', revision='r1', checks=[], closure_sha256=DIGEST)
        model.require_closure_report(report, 'r1', [], DIGEST)
        refuses(self, 'invalid_closure', model.require_closure_report, report, 'r2', [], DIGEST)
        model.require_narrative('Verified.')
        refuses(self, 'invalid_closure', model.require_narrative, '---\nx')
        # ADR-014: the narrative follows the one note body rule, control characters included.
        model.require_narrative('Verified.')
        refuses(self, 'invalid_closure', model.require_narrative, 'Verified \x1b[31mred\x1b[0m')
        owner = dict(owner='o', after_reports=0)
        previous = dict(closure_sha256=DIGEST, writer='o', status='COMPLETE')
        self.assertTrue(model.reuses_report(previous, DIGEST, owner, [dict(after_rounds=2)], 2))
        self.assertFalse(model.reuses_report(previous, DIGEST, owner, [dict(after_rounds=1)], 2))
        self.assertFalse(model.reuses_report(None, DIGEST, owner, [], 0))



class UpgradeTest(unittest.TestCase):
    UUID = '12345678-abcd-4def-8123-567812345678'
    BINDING = dict(dispatch='/d', execution_id='e')
    RESERVATION = dict(BINDING, build='sha256:b', session=dict(id='s'), pane='w1:p2', previous=None)
    RECEIPT = dict(upgrade_sha256=DIGEST, pane='w1:p2', build='sha256:b', instance='i', session=dict(id='s', path='/f'))

    def current(self, **changed):
        fields = dict(reservation=self.RESERVATION, digest=DIGEST, receipt=None, receipt_sha=None, sent=False, index=1)
        return SimpleNamespace(**{**fields, **changed})

    def test_history_consistency(self):
        pane = lambda value: value.startswith('w')  # noqa: E731
        model.check_upgrade_reservation(self.RESERVATION, None, self.BINDING, pane)
        for changed in (dict(previous='x'), dict(execution_id='f'), dict(build='b'), dict(session={}), dict(pane='p')):
            with self.subTest(changed=changed):
                refuses(self, 'upgrade_held', model.check_upgrade_reservation, {**self.RESERVATION, **changed}, None,
                        self.BINDING, pane)
        model.check_upgrade_receipt(self.RECEIPT, DIGEST, self.RESERVATION)
        for changed in (dict(upgrade_sha256='b'), dict(pane='w1:p3'), dict(instance=''), dict(session=dict(id='t', path='/f'))):
            with self.subTest(changed=changed):
                refuses(self, 'upgrade_held', model.check_upgrade_receipt, {**self.RECEIPT, **changed}, DIGEST,
                        self.RESERVATION)
        model.check_upgrade_prompt(set(), self.RECEIPT, 'r', lambda: dict(started_sha256='r'))
        refuses(self, 'upgrade_held', model.check_upgrade_prompt, {'/later'}, self.RECEIPT, 'r', never)
        refuses(self, 'upgrade_held', model.check_upgrade_prompt, set(), None, None, never)
        refuses(self, 'upgrade_held', model.check_upgrade_prompt, set(), self.RECEIPT, 'r', lambda: dict(started_sha256='s'))
        model.require_current_build(self.RESERVATION, 'sha256:b')
        refuses(self, 'upgrade_held', model.require_current_build, self.RESERVATION, 'sha256:c')

    def test_stale_host(self):
        sent = self.current(sent=True, receipt=self.RECEIPT)
        model.require_upgrade_host(sent, DIGEST, 'i')
        for current, token, instance in ((None, DIGEST, 'i'), (self.current(), DIGEST, 'i'), (sent, 'b', 'i'),
                                         (sent, DIGEST, 'j')):
            with self.subTest(current=current, token=token, instance=instance):
                refuses(self, 'execution_stale', model.require_upgrade_host, current, token, instance)
        model.require_upgraded_session('w1:p2', 'w1:p2', 'working', SETTLED)
        refuses(self, 'execution_stale', model.require_upgraded_session, 'w1:p1', 'w1:p2', 'idle', SETTLED)
        refuses(self, 'execution_stale', model.require_upgraded_session, 'w1:p2', 'w1:p2', 'missing', SETTLED)

    def test_attach(self):
        session = dict(id='s', path='/f')
        args = ('ticket_orchestrator', DIGEST, 'i', '/w', '/w', session)
        model.require_attachable(self.current(), *args, caller=lambda: 'w1:p2', matches=lambda: True)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(receipt=self.RECEIPT), *args,
                caller=never, matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), 'worker', *args[1:],
                caller=never, matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args,
                caller=lambda: 'w1:p3', matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args[:3], '/v', '/w', session,
                caller=lambda: 'w1:p2', matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args,
                caller=lambda: 'w1:p2', matches=lambda: False)
        self.assertEqual(model.upgrade_receipt(self.current(), session, 'i'),
                         dict(upgrade_sha256=DIGEST, pane='w1:p2', session=session, instance='i', build='sha256:b'))

    def test_plan(self):
        model.require_native_owner(dict(session_id='s'))
        refuses(self, 'upgrade_held', model.require_native_owner, dict(pane='w1:p1'))
        model.require_upgrade_pin([dict(dispatch='/d')], '/d')
        for history in ([], [dict(dispatch='/e')], [dict(dispatch='/d', handoff={})]):
            with self.subTest(history=history):
                refuses(self, 'upgrade_held', model.require_upgrade_pin, history, '/d')
        model.require_original_host(dict(id=self.UUID), lambda: 'sha256:b', never)
        model.require_original_host(dict(id=self.UUID, path='/f'), lambda: 'sha256:b', lambda: True)
        refuses(self, 'upgrade_held', model.require_original_host, None, never, never)
        refuses(self, 'upgrade_held', model.require_original_host, dict(id=self.UUID), lambda: 'unknown', never)
        refuses(self, 'upgrade_held', model.require_original_host, dict(id='s'), lambda: 'sha256:b', never)
        refuses(self, 'upgrade_held', model.require_original_host, dict(id=self.UUID, path='/f'), lambda: 'sha256:b',
                lambda: False)
        model.require_upgradable_delivery(dict(violations=[dict(code='outcome_missing')]))
        for delivery in ({}, dict(violations=[], questions=[1]), dict(violations=[dict(code='effect_unknown')])):
            with self.subTest(delivery=delivery):
                refuses(self, 'upgrade_held', model.require_upgradable_delivery, delivery)

    def test_action_choice(self):
        received = self.current(receipt=self.RECEIPT)
        self.assertEqual(model.upgrade_hold(self.current(sent=True), 'idle')[0], 'reconcile_prompt')
        self.assertEqual(model.upgrade_hold(None, 'working')[0], 'wait')
        self.assertEqual(model.upgrade_hold(None, 'blocked')[0], 'wait')
        self.assertIsNone(model.upgrade_hold(received, 'idle'))
        self.assertEqual(model.upgrade_action(None, 'idle', SETTLED, {})[0], 'stop_required')
        self.assertEqual(model.upgrade_action(received, 'done', SETTLED, {}), ('prompt', None))
        self.assertEqual(model.upgrade_action(None, 'missing', SETTLED, {}), ('resume', None))
        self.assertEqual(model.upgrade_action(self.current(), 'missing', SETTLED, {'w1:p9': {}}), ('resume', None))
        refuses(self, 'upgrade_held', model.upgrade_action, self.current(), 'missing', SETTLED, {'w1:p2': {}})
        refuses(self, 'upgrade_held', model.upgrade_action, self.current(), 'idle', SETTLED, {})
        model.require_prompt_target(received, 'w1:p2', 'idle', lambda: ('idle', 'w1:p2'))
        refuses(self, 'upgrade_held', model.require_prompt_target, received, 'w1:p3', 'idle', never)
        refuses(self, 'upgrade_held', model.require_prompt_target, received, 'w1:p2', 'idle', lambda: ('done', 'w1:p2'))
        model.require_startup_pane('w1:p4', {'w1:p4': {}}, {}, lambda: True)
        refuses(self, 'upgrade_held', model.require_startup_pane, 'w1:p4', {}, {}, never)
        refuses(self, 'upgrade_held', model.require_startup_pane, 'w1:p4', {'w1:p4': {}}, {'w1:p4': {}}, never)
        refuses(self, 'upgrade_held', model.require_startup_pane, 'w1:p4', {'w1:p4': {}}, {}, lambda: False)
        self.assertEqual(model.upgrade_reservation(self.BINDING, 'sha256:c', dict(id='s'), 'w1:p4', None),
                         ('', dict(self.BINDING, build='sha256:c', session=dict(id='s'), pane='w1:p4', previous=None)))
        suffix, reservation = model.upgrade_reservation(self.BINDING, 'sha256:c', dict(id='s'), 'w1:p4', self.current())
        self.assertEqual((suffix, reservation['previous']), ('.2', DIGEST))

if __name__ == '__main__':
    unittest.main()
