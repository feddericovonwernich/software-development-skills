"""Continuity of interrupted workers.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest, never
from factorylib.delivery import assignment as model


SETTLED = ('idle', 'done')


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
        with self.refused('continuity_original', 'No matching launch claim'):
            self.unpublished(claimed=False, launch='not_started', partial=True)
        self.assertEqual(self.unpublished(claimed=False, launch='not_started', runtime='unclaimed'),
                         ('unclaimed', 'missing', None))
        absent = dict(runtime='missing', session={'id': 's'}, premature=lambda: False)
        for changed, publication, action in (({}, 'missing', 'reconcile_absence'),
                                             ({'partial': True}, 'partial', 'reconcile_publication'),
                                             ({'execution': 'reserved'}, 'missing', 'reconcile_publication'),
                                             ({'session': None}, 'missing', 'reconcile_publication')):
            with self.subTest(changed=changed):
                self.assertEqual(self.unpublished(**{**absent, **changed}), ('missing', publication, action))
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
        for changed, held in (({'state': 'idle'}, {}), ({}, {'publication': 'partial'}), ({}, {'state': 'working'}),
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
        closed, active = model.continuation_peers(worker, [worker, dict(peer, execution_state='released')], rows,
                                                  'fresh-b', True)
        self.assertIsNone(active)
        with self.refused('continuity_held', 'unresolved work'):
            model.continuation_peers(worker, [worker, peer], rows, 'author', False)
        for changed, role in (({'pane': 'w1:p1'}, 'contextual-a'), ({'publication': 'partial'}, 'contextual-a'),
                              ({'state': 'missing'}, 'contextual-a'), ({}, 'author'), ({}, 'fresh-b')):
            with self.subTest(changed=changed, role=role), self.refused('continuity_held', 'unresolved work'):
                model.continuation_peers(worker, [worker, {**peer, **changed}],
                                         [rows[0], dict(dispatch='/b', role=role)], 'fresh-b', True)
        for peers in ([dict(peer, execution_state='reserved', runtime='working')], [peer, dict(peer)]):
            with self.subTest(peers=peers), self.refused('continuity_held', 'contextual review'):
                model.continuation_peers(worker, [worker, *peers], rows, 'fresh-b', True)

    def test_a_retained_sessions_activity_belongs_to_its_successor(self):
        live = dict(dispatch='/c', publication='accepted', runtime='working', instance='live', pane='w1:p2',
                    session={'id': 's'})
        working = dict(runtime='working', pane='w1:p2', session={'id': 's'})
        self.assertEqual(list(model.unattributed([live], working, {'/c'})), [])
        for changed in ({'dispatch': '/z'}, {'publication': 'retired'}, {'runtime': 'idle'}, {'instance': 'ended'},
                        {'pane': 'w1:p3'}, {'session': {'id': 't'}}):
            with self.subTest(changed=changed):
                self.assertEqual(list(model.unattributed([{**live, **changed}], working, {'/c'})), [{**live, **changed}])
        self.assertEqual(model.unattributed([live], dict(working, runtime='idle'), {'/c'}), [live])


if __name__ == '__main__':
    unittest.main()
