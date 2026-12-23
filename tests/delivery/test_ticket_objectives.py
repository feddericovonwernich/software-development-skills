"""TicketDelivery's objective rules (delivery/ticket/model/objectives.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own, and the settlement and review rules the objectives compose.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model
from factorylib.delivery.gate import contextual_recommendation
from factorylib.delivery.retry import attempt_settlement, check_objective_settlement, partial_consumed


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
        author = dict(role='author', gate='code')
        refuses(self, 'objective_held', check, author, [{'state': 'unknown'}], never, **observers)
        check(author, [], never, **observers)
        previous = attempt(1, 'COMPLETE')
        check(dict(author, progress_from='o1'), [], lambda: [previous], **observers)
        refuses(self, 'dispatch_stale', check, dict(author, progress_from='o0'), [], lambda: [previous], **observers)
        refuses(self, 'dispatch_stale', check, dict(author, progress_from='o1', rejected_by='r'), [],
                lambda: [previous], **dict(observers, rejections=lambda item: []))
        refuses(self, 'dispatch_stale', check, dict(author, progress_from='o1'), [], lambda: [attempt(1, 'PARTIAL')],
                **dict(observers, current_partial=lambda item: False))
        refuses(self, 'dispatch_stale', check, dict(author, recheck={'after': 'o1'}, persistence=True), [],
                lambda: [], **dict(observers, recheck_after=lambda attempts: None))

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
        # #185: a prerequisite shared with a review lane before ADR-035 cannot be renewed alone: no reset is offered.
        shared = decide([attempt(1, 'NO_PROGRESS')], exhausted, **observers, renewable=lambda: False)
        self.assertEqual((shared['actions'], shared['canBlock'], shared['resetAvailable']), (['exhausted'], True, False))
        self.assertNotIn('resetAction', shared)
        # ADR-048: every producer that can stop the ticket on its budget can be renewed, one cut off by an outage too.
        for gate, latest in (('architecture', 'NO_PROGRESS'), ('tests', 'NO_PROGRESS'), ('documentation', 'NO_PROGRESS'),
                             ('tests', 'INTERRUPTED')):
            stopped = decide([dict(attempt(1, latest), gate=gate)], exhausted, **observers)
            self.assertEqual((stopped['actions'], stopped['canBlock'], stopped['resetAction']),
                             (['exhausted'], True, 'request_reset'))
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

    def test_a_reset_of_another_producer_on_the_budget_names_no_attempt_here(self):
        # ADR-048: tests and code share a budget; the reset renewed the test author.
        latest = attempt(1, 'COMPLETE', steps=STEPS, step='integrate')
        done = [attempt(0, 'COMPLETE', steps=STEPS, step='storage'), latest]
        observers = dict(holds=lambda: [], current_children=never, current_partial=never, rejection=lambda: 'r')
        reset = dict(disposition='reset', assignment='test-author', attempt=4)
        repair = model.objective_decision(done, state(records=[reset], haltEquivalent=True), **observers)
        self.assertEqual((repair['actions'], repair['rejected_by']), (['repair'], 'r'))

    def test_blockability(self):
        block = model.check_blockable

        def review(can_block, rejected=('fresh-b',), **status):
            step = dict(action='a', actor='coordinator', canBlock=can_block, reason='x', command=None)
            return dict(gate='code', scope='ticket', round='r', rejected=list(rejected), next=step, **status)

        block([], [{'state': 'unknown'}], never)
        refuses(self, 'review_recovery', block, [], [], lambda: [review(False)])
        refuses(self, 'decision_required', block, [], [], lambda: [review(True)])
        block([], [], lambda: [review(True)], 'owner decides')
        # A review waiting for its seats is not a blocker; an untriaged rejection is, except for a closure report.
        block([], [], lambda: [review(False, rejected=())])
        block([], [], lambda: [review(False, disposition=None)], closure=True)
        # A dispute bound reached on the decision, or an attempt held from an earlier round, decides blockage even
        # without a current rejection (astra round 9): the owner's decision, and recovery first.
        refuses(self, 'decision_required', block, [], [], lambda: [review(True, rejected=(), disputeBound=True)])
        refuses(self, 'decision_required', block, [], [], lambda: [review(True, rejected=(), disputeBound=True)],
                closure=True)
        stale = dict(budgets={'fresh-b': dict(prerequisite='b', retry=dict(staleAttempt=dict(dispatch='d')))})
        refuses(self, 'review_recovery', block, [], [], lambda: [review(False, rejected=(), **stale)], 'owner decides')
        # The closure exception covers an ordinary untriaged rejection only, not one under the bound or a hold.
        refuses(self, 'decision_required', block, [], [], lambda: [review(True, disposition=None, disputeBound=True)],
                closure=True)
        refuses(self, 'review_recovery', block, [], [], lambda: [review(False, disposition=None, **stale)], closure=True)
        # The refusal names every row that does not permit blocking, with its action.
        try:
            block([dict(canBlock=False, actions=['repair'], prerequisite='p')], [], lambda: [review(False)], 'x')
        except Exception as exc:
            self.assertEqual((exc.code, [(r['kind'], r['action']) for r in exc.details['rows']]),
                             ('review_recovery', [('review', 'a'), ('objective', 'repair')]))
        else:
            self.fail('Expected a refusal')
        refuses(self, 'decision_required', block, [dict(canBlock=True, actions=['exhausted'], prerequisite='p')], [], lambda: [], ' ')
        refuses(self, 'recovery_required', block, [dict(canBlock=False, actions=['repair'], prerequisite='p')], [], lambda: [])
        block([dict(canBlock=False, actions=['review'])], [], lambda: [])
        self.assertEqual(model.close_objectives([dict(actions=['review'], canBlock=True, gate='code')]),
                         [dict(actions=[], canBlock=False, dispatches=False, gate='code')])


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
        reopened = contextual_recommendation('round', dict(round=1, binding='x'), dict(attempt=1),
                                             dict(route, action='continue', previous_round=1, predecessor='b',
                                                  previous_assignment='first'))
        self.assertEqual((reopened['action'], reopened['nextRound'], reopened['writer'], reopened['excludeAssignments']),
                         ('open_round', 2, 'b', ['first']))
        asked = contextual_recommendation('round', dict(round=1), None, dict(route, action='request_decision'))
        self.assertTrue(asked['canBlock'])


if __name__ == '__main__':
    unittest.main()
