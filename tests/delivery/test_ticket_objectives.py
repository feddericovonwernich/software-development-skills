"""TicketDelivery's objective rules (delivery/ticket/model/objectives.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


STEPS = [dict(id='storage', writes=['src/a.py'], check='a'), dict(id='integrate', writes=['src/b.py'], check='b')]


def attempt(n, disposition, **fields):
    return dict(dict(assignment='writer', attempt=n, dispatch=f'd{n}', disposition=disposition, gate='code', role='author',
                     prerequisite='compile', outcome_sha256=f'o{n}'), **fields)


def progress(**changed):
    return dict(changed_paths=changed, outside_scope=[], protected_inputs=dict(changed_paths=[], retained_intact=True))


def state(**fields):
    return dict(dict(records=[], pending=None, unknown=False, exhausted=False, haltEquivalent=False,
                     held=bool(fields.get('pending')), actions=['repair', 'narrow', 'continue', 'replace', 'ask']), **fields)


class ObjectiveTest(unittest.TestCase):
    def test_checkpoints_advance_in_order_and_restart(self):
        storage, integrate = (attempt(1, 'COMPLETE', steps=STEPS, step=step) for step in ('storage', 'integrate'))
        reopened = dict(attempt(3, 'PARTIAL', steps=STEPS, step='storage'), restart_step='storage')
        for history, tests, step in (
                ([], None, 0), ([storage], None, 1), ([storage], 'other-tests', 0), ([storage, integrate], None, None),
                ([storage, integrate, integrate], None, None), ([integrate], None, 0), ([storage, reopened], None, 0),
                ([dict(storage, milestone=dict(id='m1'))], None, 0), ([dict(storage, disposition='PARTIAL')], None, 0),
                ([dict(storage, steps=STEPS[:1])], None, 0), ([dict(storage, steps=STEPS[:1]), storage], None, 1)):
            with self.subTest(history=[(a['step'], a['disposition']) for a in history], tests=tests, step=step):
                self.assertEqual(model.next_step(history, STEPS, tests), None if step is None else STEPS[step])

    def test_milestones_advance_until_a_dependency_repair(self):
        children = one, two = [dict(id='m1'), dict(id='m2')]
        first, second = (attempt(n, 'COMPLETE', step='storage', milestone=child) for n, child in enumerate(children, 1))
        repaired = attempt(3, 'COMPLETE', step='other', restart_step='other')
        reopened = attempt(3, 'PARTIAL', step='storage', restart_step='storage')
        for name, history, expected in (
                ('in order', [first], (two, first)), ('all', [first, second], (None, second)),
                ('again after all', [first, second, first], (None, second)), ('out of order', [second], (one, None)),
                ('unfinished', [dict(first, disposition='PARTIAL')], (one, None)),
                ('of another checkpoint', [dict(first, step='other')], (one, None)),
                ('on other tests', [dict(first, approved_tests='t')], (one, None)),
                ('after work on other tests', [dict(first, approved_tests='t'), first], (two, first)),
                ('a dependency repaired', [first, repaired], (one, None)),
                ('a decomposed dependency repaired', [first, dict(repaired, milestones=children)], (one, None)),
                # Reopening the completed parent corrects its own contract, not its children.
                ('the parent reopened', [first, second, dict(reopened, milestones=children)], (None, None)),
                ('the parent reopened before its decomposition', [first, reopened], (one, None))):
            with self.subTest(name):
                self.assertEqual(model.next_milestone(history, 'storage', children, None), expected)

    def test_progress_survives_only_with_its_bytes(self):
        item = attempt(1, 'COMPLETE', steps=STEPS, step='storage', evidence=[{'sha256': 'e'}],
                       progress=progress(**{'src/a.py': 'h1'}))
        self.assertTrue(model.evidenced(item))
        outside = dict(progress(**{'src/a.py': 'h1'}), outside_scope=['b.py'])
        unusable = [dict(item, **change) for change in (dict(evidence=[]), dict(progress=None), dict(progress=progress()),
                                                        dict(progress=outside))]
        for other in unusable:
            self.assertFalse(model.evidenced(other))
        now = {'src/a.py': 'h1', 'src/b.py': 'h2'}
        later = dict(item, step='integrate', progress=progress(**{'src/a.py': 'h0'}))
        for history, paths, survives in (
                ([item], {'src/a.py'}, True), ([item], set(), False), ([item], {'src/a.py', 'src/b.py'}, False),
                ([later], {'src/a.py'}, False), ([item, later], {'src/a.py'}, False), ([later, item], {'src/a.py'}, True),
                # Only an evidenced checkpoint of this plan speaks for the bytes.
                *(([item, ignored], {'src/a.py'}, True) for ignored in (
                    dict(later, steps=STEPS[:1]), dict(later, disposition='NO_PROGRESS'), dict(later, evidence=[])))):
            with self.subTest(history=history, paths=paths):
                self.assertEqual(bool(model.survives(history, STEPS, set(paths), now.get)), survives)

    def test_a_decomposed_checkpoint_stands_on_its_verified_children(self):
        def done(n, milestone, path, **fields):
            return dict(attempt(n, 'COMPLETE', steps=STEPS, step='storage', evidence=[{'sha256': 'e'}],
                                progress=progress(**{path: 'h'}), milestone=milestone, approved_tests='t'), **fields)
        children = one, two = [dict(id='m1'), dict(id='m2')]
        latest = dict(steps=STEPS, step='storage', milestones=children, approved_tests='t')
        first, second = done(1, one, 'a.py'), done(2, two, 'b.py')
        parent = done(3, None, 'c.py')
        for name, attempts, changed, current in (
                ('verified', [first], None, True), ('verified bytes changed', [first], 'a.py', False),
                ('none verified', [dict(first, disposition='NO_PROGRESS')], None, False),
                # A pending sibling, and the checkpoint before its decomposition, may still need repairs.
                ('pending sibling', [first, dict(second, disposition='PARTIAL')], 'b.py', True),
                ('before the decomposition', [dict(parent, disposition='PARTIAL'), first], 'c.py', True),
                ('both verified', [first, second], 'b.py', False), ('the parent after them', [first, second, parent], 'c.py', False),
                ('another checkpoint', [first, done(4, one, 'd.py', step='integrate')], 'd.py', True),
                ('another plan', [first, done(4, one, 'd.py', steps=STEPS[:1])], 'd.py', True),
                ('no progress', [first, done(4, one, 'd.py', disposition='NO_PROGRESS')], 'd.py', True),
                ('no evidence', [first, done(4, one, 'd.py', evidence=[])], 'd.py', True)):
            with self.subTest(name):
                self.assertEqual(bool(model.current_children(attempts, latest, lambda path: 'x' if path == changed else 'h')), current)
        # A recheck of the whole checkpoint reuses its last child, once every child is verified and in place.
        for attempts, changed, reused in (([first], None, None), ([first, second], None, 'o2'), ([first, second], 'b.py', None)):
            with self.subTest(attempts=len(attempts), changed=changed):
                self.assertEqual(model.recheck_after(attempts, latest, lambda path: 'x' if path == changed else 'h', never), reused)

    def test_what_a_recheck_reuses(self):
        def work(n, step='api', disposition='COMPLETE', path='api.py', **fields):
            return dict(attempt(n, disposition, steps=STEPS, step=step, evidence=[{'sha256': 'e'}],
                                progress=progress(**{path: 'h'}), approved_tests='t'), **fields)
        metadata = dict(steps=STEPS, step='api', approved_tests='t')
        partial, done = work(1, disposition='PARTIAL'), work(1)
        repair = work(2, 'storage', path='storage.py', restart_step='storage')
        started = dict(repair, disposition='PARTIAL')
        for name, history, reused in (
                ('nothing', [], None), ('a partial', [partial], 'o1'), ('a finished one', [done], None),
                ('one the approved tests left behind', [dict(done, approved_tests='u')], 'o1'),
                # A dependency reopened and completed on these tests requires the proof again.
                ('a repaired dependency', [done, repair], 'o2'), ('a partial after the repair', [repair, partial], 'o2'),
                ('a dependency reopened only', [done, started], None),
                ('a repair on other tests', [done, dict(repair, approved_tests='u')], None),
                ('a repair completed on other tests', [done, started, work(3, 'storage', approved_tests='u')], None),
                ('one child of the repair', [done, dict(repair, milestone=dict(id='m1'))], None),
                ('another checkpoint after it reopened', [done, started, work(3, 'integrate')], None),
                ('work before the plan', [attempt(0, 'COMPLETE', approved_tests='t'), done], None),
                # Reopening this very checkpoint discards what it had, and needs a correction of its own.
                ('it reopened', [done, work(2, restart_step='api')], None),
                ('it reopened on other tests', [partial, attempt(2, 'NO_PROGRESS', steps=STEPS, step='api', approved_tests='u',
                                                                 restart_step='api')], 'o1'),
                ('it reopened without work', [partial, attempt(2, 'NO_PROGRESS', steps=STEPS, step='api', approved_tests='t',
                                                               restart_step='api')], None),
                ('its correction', [work(1, path='old.py'), work(2, disposition='PARTIAL', restart_step='api')], 'o2'),
                # Only evidenced work of this unit is its source.
                *((f'an attempt with {change}', [partial, work(2, **change)], 'o1') for change in (
                    dict(steps=STEPS[:1]), dict(step='integrate'), dict(milestone=dict(id='m1')),
                    dict(disposition='NO_PROGRESS'), dict(evidence=[])))):
            with self.subTest(name):
                self.assertEqual(model.recheck_after(history, metadata, lambda path: 'h' if path != 'old.py' else 'x',
                                                     lambda item: True), reused)
        self.assertIsNone(model.recheck_after([partial], metadata, never, lambda item: False))
        one = dict(id='m1')
        self.assertEqual(model.recheck_after([dict(partial, milestone=one)], dict(metadata, milestones=[one], milestone=one),
                                             lambda path: 'h', lambda item: True), 'o1')

    def test_steps_need_ordered_distinct_writes_ending_in_integration(self):
        options = dict(writable=lambda path: not path.startswith('/'), within=lambda path, scope: path in scope)
        parent = dict(writes=['src/a.py'])

        def plan(count, **fields):
            return [dict(id=f's{n}', writes=['src/a.py'], check=f'c{n}', **fields) for n in range(1, count)] + [STEPS[1]]

        def children(count):
            return [dict(id=f'm{n}', writes=['src/a.py'], check=f'c{n}') for n in range(count)]
        for steps in (STEPS, plan(12)):
            self.assertEqual(model.validate_steps(steps, **options), steps)
        for steps in (children(2), children(6)):
            self.assertEqual(model.validate_steps(steps, parent=parent, **options), steps)
        for steps, limits in ((STEPS[:1], {}), (plan(13), {}), (tuple(STEPS), {}), (children(7), dict(parent=parent))):
            with self.subTest(count=len(steps)):
                refusal = refuses(self, 'invalid_steps', model.validate_steps, steps, **limits, **options)
                self.assertIn(f'2–{6 if limits else 12} ordered obligations', str(refusal))
        first = STEPS[0]
        for broken in (list(first), dict(first, note='x'), dict(first, id='integrate'), dict(first, check=5), dict(first, check=' '),
                       dict(first, writes='src'), dict(first, writes=[]), dict(first, writes=[5]), dict(first, writes=['/abs']),
                       dict(first, writes=['a\0b'])):
            with self.subTest(step=broken):
                refuses(self, 'invalid_steps', model.validate_steps, [broken, STEPS[1]], **options)
        refuses(self, 'invalid_steps', model.validate_steps, list(reversed(STEPS)), **options)
        one, two = children(2)
        for change in (dict(check=' c0 '), dict(writes=['src/b.py'])):
            with self.subTest(milestone=change):
                refuses(self, 'invalid_steps', model.validate_steps, [one, dict(two, **change)], parent=parent, **options)
        refuses(self, 'invalid_steps', model.validate_steps, [one, two], parent=parent, reserved={'m1'}, **options)

    def test_only_implementation_dispatches_name_writes(self):
        none = dict(steps=None, milestones=None, write_scope=None, restart_step=None)
        self.assertTrue(model.implementation_objective(dict(gate='code', role='author'), **none))
        self.assertFalse(model.implementation_objective(dict(gate='tests', role='author'), **none))
        for name in none:
            with self.subTest(name=name):
                refuses(self, 'invalid_steps', model.implementation_objective, dict(gate='code', role='verifier'),
                        **dict(none, **{name: ['x']}))

    def test_more_work_waits_for_every_producer(self):
        launched, planned = attempt(1, 'COMPLETE', launch='accepted'), attempt(1, 'COMPLETE', launch='accepted', steps=STEPS)
        for registered, steps in (([launched, dict(launched, launch='never_launched')], None), ([planned], 'steps.json'),
                                  ([launched, dict(launched, launch='unclaimed'), dict(launched, launch='not_started')], None)):
            self.assertEqual(model.launched_history(registered, steps), registered[:1])
        for waiting, steps in ((dict(launched, disposition='PENDING'), None), (dict(launched, launch='unclaimed'), 'steps.json'),
                               (dict(planned, launch='not_started'), None)):
            with self.subTest(waiting=waiting):
                refuses(self, 'objective_pending', model.launched_history, [waiting], steps)
        model.require_same_prerequisite(launched, 'other')
        for unfinished in (attempt(1, 'PARTIAL'), planned):
            model.require_same_prerequisite(unfinished, 'compile')
            refuses(self, 'objective_changed', model.require_same_prerequisite, unfinished, 'other')

    def test_recovery_admission(self):
        latest = attempt(1, 'PARTIAL', approved_tests='t')
        ready = dict(actions=['continue'], canBlock=False)
        corrected = dict(metadata=dict(approved_tests='u'))
        resolved = dict(disposition='resolved', assignment='writer', attempt=1, reason='r', expected='e')
        stopped = dict(actions=['exhausted'], canBlock=True)
        rejected = dict(ready, rejected_by='r')
        reopen = dict(restart_step='storage', role='fixer')
        impeded = dict(latest=dict(latest, disposition='IMPEDIMENT'))

        def admit(**change):
            facts = dict(dict(latest=latest, state=state(), decision=ready, metadata=dict(approved_tests='t'), restart_step=None,
                              role='author'), **change)
            return model.admit_recovery(attempts=facts.pop('attempts', [facts['latest']]), **facts)
        for change, updates in (
                ({}, {}), (dict(decision=dict(ready, progress_from='o1')), dict(progress_from='o1')),
                (dict(impeded, state=state(records=[resolved])), {}),
                # Corrected approved tests admit the objective again, whatever stopped or rejected it.
                (corrected, dict(progress_from='o1')), (dict(corrected, decision=stopped), dict(progress_from='o1')),
                (dict(corrected, decision=rejected), dict(progress_from='o1')),
                (dict(reopen, decision=rejected), dict(rejected_by='r')),
                (dict(state=state(pending=dict(resolution='s', verified_progress=True))), {})):
            with self.subTest(change=change):
                self.assertEqual(admit(**change), updates)
        for change, code in ((dict(decision=dict(ready, actions=['reconcile'])), 'objective_held'),
                             (dict(decision=dict(ready, actions=['settle'])), 'recovery_required'), (impeded, 'recovery_required'),
                             (dict(decision=stopped), 'objective_held'),
                             (dict(corrected, decision=stopped, latest=dict(latest, outcome_sha256=None)), 'objective_held'),
                             (dict(decision=rejected, role='fixer'), 'invalid_steps'),
                             (dict(reopen, decision=rejected, role='author'), 'invalid_steps'),
                             (dict(state=state(pending=dict(verified_progress=True))), 'objective_held')):
            with self.subTest(change=change):
                refuses(self, code, admit, **change)
        # A halted budget lets each verified checkpoint be reopened once on the same approved tests.
        again = dict(reopen, state=state(haltEquivalent=True), attempts=[dict(latest, restart_step='storage')])
        refuses(self, 'invalid_steps', admit, **again)
        for change in (dict(restart_step=None, attempts=[latest]), dict(restart_step='api'), dict(state=state()),
                       dict(state=state(haltEquivalent=True, pending=dict(disposition='prepared'))),
                       dict(metadata=dict(approved_tests='t', rejected_by='r')),
                       dict(attempts=[dict(latest, restart_step='storage', approved_tests='s')])):
            with self.subTest(allowed=change):
                admit(**dict(again, **change))

    def test_plans_are_continued_not_replaced(self):
        planned = attempt(1, 'COMPLETE', steps=STEPS, step='storage')
        self.assertIs(model.registered_plan([attempt(0, 'COMPLETE'), planned], 'compile'), planned)
        self.assertIsNone(model.registered_plan([attempt(0, 'COMPLETE')], 'other'))
        refuses(self, 'objective_changed', model.registered_plan, [planned], 'other')
        model.require_unplanned(None)
        refuses(self, 'invalid_steps', model.require_unplanned, STEPS)
        reopen = dict(steps=STEPS, new_steps=None, milestones=None, restart_step='storage', role='fixer')
        decompose = dict(reopen, milestones='m.json', restart_step=None, role='author')
        for request, changes in ((reopen, (dict(steps=None), dict(new_steps='s.json'), dict(role='author'))),
                                 (decompose, (dict(steps=None), dict(restart_step='storage', role='fixer')))):
            model.check_plan_request(**request)
            for change in changes:
                with self.subTest(change=change):
                    refuses(self, 'invalid_steps', model.check_plan_request, **dict(request, **change))

    def test_checkpoint_selection(self):
        for pending, reopened, selected in ((STEPS[1], None, 1), (None, None, 1), (STEPS[1], 'storage', 0), (None, 'storage', 0)):
            with self.subTest(pending=pending, reopened=reopened):
                self.assertEqual(model.select_checkpoint(STEPS, pending, reopened, None), STEPS[selected])
        for pending, reopened, scope in ((STEPS[0], 'storage', None), (None, 'unknown', None), (STEPS[0], None, ['src'])):
            with self.subTest(pending=pending, reopened=reopened, scope=scope):
                refuses(self, 'invalid_steps', model.select_checkpoint, STEPS, pending, reopened, scope)
        history = [attempt(1, 'PARTIAL', evidence=[{'sha256': 'e'}], progress=dict(fingerprints={'x': {'k': 'f'}}))]
        self.assertEqual(model.checkpoint_fields(STEPS, STEPS[0], history),
                         dict(steps=STEPS, step='storage', persistence=True, fresh_after_repair=['e'],
                              milestone_exclude={'x': ['f']}))
        plans = model.milestone_plans([dict(step='storage', milestones=[dict(id='m1')])])
        self.assertEqual(plans, {'storage': [dict(id='m1')]})
        self.assertEqual(model.decomposition_reserved(STEPS, None, STEPS[0], plans), {'storage', 'integrate', 'm1'})
        for milestones, pending in ((plans['storage'], STEPS[0]), (None, None)):
            refuses(self, 'invalid_steps', model.decomposition_reserved, STEPS, milestones, pending, plans)

    def test_review_requires_integrated_fresh_evidence(self):
        def done(step, digest, **fields):
            return attempt(1, 'COMPLETE', steps=STEPS, step=step, approved_tests='t', evidence=[{'sha256': digest}], **fields)
        first, last = done('storage', 'e1'), done('integrate', 'e2')
        executed = done('integrate', 'e2', progress=dict(execution_proof=['e4']))
        for history, bound, code in (
                ([], None, None), ([attempt(1, 'PARTIAL')], None, 'unaccepted_handoff'), ([first, last], 'e2', None),
                ([first, last], 'e1', 'integration_required'), ([first, done('integrate', 'e1')], 'e1', 'integration_required'),
                ([first], 'e1', 'integration_required'), ([last], 'e2', 'integration_required'),
                ([first, executed], 'e4', None), ([first, executed], 'e2', 'integration_required'),
                ([first, last, done('storage', 'e3')], 'e3', 'integration_required'),
                ([first, last, done('integrate', 'e3', milestone=dict(id='m1'))], 'e3', 'integration_required')):
            with self.subTest(history=[a.get('step') for a in history], bound=bound):
                if code:
                    refuses(self, code, model.require_integration, history, dict(evidence=[{'sha256': bound}]))
                else:
                    model.require_integration(history, dict(evidence=[{'sha256': bound}]))

    def test_continuation_follows_the_accepted_original(self):
        author = dict(role='author', gate='code', approved_tests='t')
        follows = dict(author, progress_from='o1')
        recheck = dict(author, recheck=dict(after='o1'))
        complete, partial = attempt(1, 'COMPLETE', approved_tests='t'), attempt(1, 'PARTIAL', approved_tests='t')
        parent = dict(complete, milestones=[dict(id='m1')])

        def check(fields, attempts=None, holds=(), **observed):
            observers = {name: (lambda *_, name=name: observed[name]) if name in observed else never
                         for name in ('recheck_after', 'current_children', 'rejections', 'current_partial')}
            model.check_continuation(fields, holds, never if attempts is None else lambda: attempts, **observers)
        check(author)
        check(follows, [complete])
        check(dict(follows, persistence=True), [complete])  # No recheck: the product backs no reused proof.
        check(recheck, [])  # A recheck from before checkpoints names no surviving product.
        check(dict(recheck, persistence=True), [], recheck_after='o1')
        check(follows, [parent], current_children=True)
        check(follows, [dict(parent, approved_tests='u')])
        check(dict(follows, rejected_by='r'), [complete], rejections=['r'])
        check(follows, [partial], current_partial=True)
        check(follows, [dict(partial, milestones=parent['milestones'])], current_partial=True)
        check(follows, [dict(partial, approved_tests='u')])
        refuses(self, 'objective_held', check, author, holds=[{'state': 'unknown'}])
        for fields, attempts, observed in (
                (dict(recheck, persistence=True), [], dict(recheck_after=None)), (follows, [], {}),
                (dict(follows, progress_from='o0'), [complete], {}), (follows, [parent], dict(current_children=False)),
                (dict(follows, rejected_by='r'), [complete], dict(rejections=['s'])),
                (follows, [partial], dict(current_partial=False))):
            with self.subTest(fields=fields, observed=observed):
                refuses(self, 'dispatch_stale', check, fields, attempts, **observed)

    def test_objective_decision(self):
        settled = {kind: dict(disposition=kind, assignment='writer', attempt=1, reason='r', expected='e')
                   for kind in ('resolved', 'stalled', 'reset')}
        records = {kind: state(records=[record]) for kind, record in settled.items()}
        exhausted = state(records=[settled['stalled']], exhausted=True, haltEquivalent=True, actions=['ask', 'exhausted'])
        renewed = state(records=[settled['stalled'], settled['reset']])
        stalled = attempt(1, 'NO_PROGRESS')
        storage, integrate = (attempt(1, 'COMPLETE', steps=STEPS, step=step, approved_tests='t') for step in ('storage', 'integrate'))
        children = one, two = [dict(id='m1'), dict(id='m2')]
        child = dict(storage, milestones=children, milestone=one)
        sibling = attempt(2, 'PARTIAL', steps=STEPS, step='storage', milestones=children, milestone=two)
        partial = dict(storage, disposition='PARTIAL')
        consumed = [dict(partial, attempt=0, outcome_sha256='o0'), dict(partial, progress_from='o0')]
        usual = state()['actions']
        waits = dict(actions=['review'], canBlock=False, dispatches=False, resetAvailable=False)
        stops = dict(actions=['exhausted'], canBlock=True, dispatches=False, resetAvailable=True, resetAction='request_reset')

        def impeded(category):
            return attempt(1, 'IMPEDIMENT', impediment=dict(category=category))
        for name, attempts, budget, observed, expected in (
                ('running', [attempt(1, 'PENDING')], state(), {}, dict(actions=['reconcile'], canBlock=False, dispatches=False)),
                ('unknown ledger', [stalled], dict(renewed, unknown=True), {},
                 dict(actions=['reconcile'], canBlock=False, resetAction=None)),
                ('unknown effect', [storage], state(), dict(holds=[{'state': 'unknown'}]), dict(actions=['reconcile'], canBlock=True)),
                ('unsettled', [stalled], state(), {}, dict(actions=['settle'], canBlock=False, dispatches=False)),
                ('unsettled after a reset', [attempt(1, 'PARTIAL')], records['reset'], {}, dict(actions=['settle'], resetAction=None)),
                ('its reservation open', [attempt(1, 'COMPLETE')], state(pending=dict(assignment='writer', attempt=1)), {},
                 dict(actions=['settle'])),
                ('the next reservation open', [attempt(1, 'COMPLETE')], state(pending=dict(assignment='writer', attempt=2)), {}, waits),
                ('safe stop', [impeded('authorization')], state(), {}, dict(actions=['ask'], canBlock=True, dispatches=True)),
                ('uncertain effects', [impeded('uncertain_effects')], state(), {}, dict(actions=['reconcile'], canBlock=True)),
                ('to repair', [impeded('dependency')], state(), {}, dict(actions=['repair', 'ask'], canBlock=False, dispatches=False)),
                ('repaired', [impeded('dependency')], records['resolved'], {}, dict(actions=['continue'], dispatches=True)),
                ('verification repaired', [dict(impeded('dependency'), verify_retained={})], records['resolved'], {},
                 dict(actions=['continue'], cause=None)),
                ('repaired on a halted budget', [impeded('dependency')], dict(records['resolved'], haltEquivalent=True), {},
                 dict(actions=usual)),
                ('stalled', [stalled], records['stalled'], {}, dict(actions=usual, canBlock=False, dispatches=True, resetAction=None)),
                ('renewed', [stalled], renewed, {}, dict(actions=usual, resetAction='resume_authorized')),
                ('stalled after an earlier reset', [stalled], state(records=[dict(settled['reset'], attempt=0), settled['stalled']]), {},
                 dict(actions=usual, resetAction=None)),
                ('completed', [attempt(1, 'COMPLETE')], state(), {}, waits),
                ('completed on a halted budget', [stalled, attempt(2, 'COMPLETE')], exhausted, dict(earned=()), waits),
                ('completed, its decision reopened', [stalled, attempt(2, 'COMPLETE')], exhausted, dict(earned=(), reopened=True),
                 dict(waits, resetAvailable=True, resetAction=None)),
                ('checkpoint completed', [storage], exhausted, {},
                 dict(actions=['continue'], nextStep=STEPS[1], progress_from='o1', canDecompose=True, verifiedMilestones=0)),
                ('milestone completed', [child], state(), dict(current_children=True),
                 dict(actions=['continue'], canDecompose=False, nextMilestone=two, progress_from='o1', verifiedMilestones=1)),
                ('milestone undone', [child], state(), dict(current_children=False), dict(actions=usual, progress_from=None)),
                ('milestone unfinished', [child, sibling], state(), {}, dict(actions=['settle'], verifiedMilestones=1)),
                ('decomposed checkpoint completed', [dict(storage, milestones=children)], state(), dict(current_children=True),
                 dict(actions=['continue'], nextStep=STEPS[1], canDecompose=True, nextMilestone=None)),
                ('decomposed integration completed', [storage, dict(integrate, milestones=children)], state(), {}, waits),
                ('partial', [partial], records['resolved'], dict(current_partial=True), dict(actions=['continue'], progress_from='o1')),
                ('partial after a checkpoint', [storage, dict(partial, step='integrate')], records['resolved'],
                 dict(current_partial=True), dict(actions=['continue', 'repair'], progress_from='o1')),
                ('partial undone', [partial], records['resolved'], dict(current_partial=False), dict(actions=usual, progress_from=None)),
                ('partial stalled', [partial], records['stalled'], {}, dict(actions=usual, progress_from=None)),
                ('partial already continued', consumed, records['resolved'], {}, dict(actions=usual, progress_from=None)),
                # ADR-048: every producer that can stop the ticket on its budget can be renewed, one an outage cut off too.
                *((f'{gate} {last} exhausted', [dict(attempt(1, last), gate=gate)], exhausted, {}, stops) for gate, last in (
                    ('code', 'NO_PROGRESS'), ('architecture', 'NO_PROGRESS'), ('tests', 'NO_PROGRESS'),
                    ('documentation', 'NO_PROGRESS'), ('tests', 'INTERRUPTED'))),
                # #185: a prerequisite shared with a review lane before ADR-035 cannot be renewed alone: no reset is offered.
                ('exhausted, shared', [stalled], exhausted, dict(renewable=False), dict(stops, resetAvailable=False, resetAction=None)),
                ('exhausted without its originals', [stalled], dict(exhausted, records=[
                    dict(settled['stalled'], attempt=9), settled['stalled']]), {}, dict(actions=['reconcile'], canBlock=False))):
            with self.subTest(name):
                decision = self.decide(attempts, budget, **observed)
                self.assertEqual({key: decision.get(key) for key in expected}, expected)
        # A decision its records contradict is refused, never offered.
        resolving = state(haltEquivalent=True, exhausted=True, actions=['continue'],
                          pending=dict(assignment='writer', attempt=2, resolution='s'))
        for attempts, budget, observed in (
                ([stalled], dict(records['stalled'], actions=[]), {}), ([stalled], dict(records['stalled'], actions=['exhausted']), {}),
                ([stalled], dict(records['stalled'], actions=['ask', 'exhausted']), {}),
                ([attempt(1, 'COMPLETE')], resolving, dict(earned={('writer', 1, 'd1')}))):
            with self.subTest(contradiction=budget['actions']):
                refuses(self, 'objective_inconsistent', self.decide, attempts, budget, **observed)
        # ADR-008: a closed ticket's objectives have nothing left to do.
        done = dict(actions=['review'], canBlock=True, gate='code')
        closed = dict(actions=[], canBlock=False, dispatches=False, gate='code')
        self.assertEqual(model.close_objectives([done, dict(done, resetAvailable=True, verifyRetained={})]),
                         [closed, dict(closed, resetAvailable=False, verifyRetained=None)])

    def decide(self, attempts, budget, **observed):
        """The decision, with only these observations; any other one fails the test."""
        observed = dict(dict(holds=[]), **observed)
        observers = {name: (lambda name=name: observed[name]) if name in observed else never
                     for name in ('holds', 'current_children', 'current_partial', 'rejection', 'earned')}
        observers.update({name: lambda name=name: observed[name] for name in ('renewable', 'reopened') if name in observed})
        return model.objective_decision(attempts, budget, **observers)

    def test_a_rejected_integration_reopens_once_on_each_authorized_round(self):
        storage, latest = (attempt(n, 'COMPLETE', steps=STEPS, step=step, approved_tests='t') for n, step in enumerate(('storage', 'integrate')))
        used = dict(latest, attempt=2, rejected_by='r0')
        halted, stall = state(haltEquivalent=True), dict(disposition='stalled', assignment='writer', attempt=0)
        failed = dict(storage, disposition='NO_PROGRESS')

        def reset(number, assignment='writer'):
            return state(records=[dict(disposition='reset', assignment=assignment, attempt=number)], haltEquivalent=True)
        repairs = dict(actions=['repair'], rejected_by='r', restartSteps=['storage', 'integrate'])
        for name, attempts, budget, observed, expected in (
                ('halted', [storage, latest], halted, dict(rejection='r'), dict(repairs, progress_from='o1')),
                ('not rejected', [storage, latest], halted, dict(rejection=None), dict(actions=['review'])),
                ('not halted', [storage, latest], state(), {}, dict(actions=['review'], rejected_by=None)),
                ('renewed', [storage, latest], dict(reset(1), haltEquivalent=False), dict(rejection='r'),
                 dict(repairs, resetAction='resume_authorized')),
                ('used', [storage, latest, used], halted, dict(rejection='r'), dict(actions=halted['actions'], rejected_by=None)),
                ('used on other tests', [storage, dict(used, approved_tests='u'), storage, latest], halted, dict(rejection='r'), repairs),
                ('used before the reset', [storage, used, latest], reset(2), dict(rejection='r'), repairs),
                ('used after the reset', [storage, latest, used], reset(1), dict(rejection='r'), dict(actions=halted['actions'])),
                # ADR-048: tests and code share a budget, and the reset renewed the test author.
                ('reset of another producer', [storage, latest], reset(4, 'test-author'), dict(rejection='r'), repairs),
                ('used, exhausted', [failed, storage, latest, used], dict(halted, exhausted=True, records=[dict(stall, attempt=9)]),
                 dict(rejection='r'), dict(actions=['reconcile'], canBlock=False)),
                ('used, exhausted on real stalls', [dict(failed, attempt=7), storage, latest, used],
                 dict(halted, exhausted=True, records=[dict(stall, attempt=7)]), dict(rejection='r'),
                 dict(actions=['exhausted'], canBlock=True))):
            with self.subTest(name):
                decision = self.decide(attempts, budget, **observed)
                self.assertEqual({key: decision.get(key) for key in expected}, expected)


if __name__ == '__main__':
    unittest.main()
