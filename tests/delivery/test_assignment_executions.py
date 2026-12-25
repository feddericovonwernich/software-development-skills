"""Writer executions.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, UUID, ModelTest
from factorylib.delivery import assignment as model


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
        for changed in ({'generation': 2}, {'generation': True}, {'name': 'w2'}, {'execution_id': UUID.upper()},
                        {'execution_id': 1}):
            with self.subTest(changed=changed), self.refused('execution_invalid'):
                model.execution_binding('/d.md', DISPATCH_FIELDS, SHA, {**CLAIM, **changed}, 'b' * 64, '/w')

    def test_launch_protocol(self):
        self.assertTrue(model.legacy_launch({}, {'dispatch': '/d.md'}))
        self.assertFalse(model.legacy_launch({'reserved': '/r'}, CLAIM))
        for events, claim in (({}, {'generation': 1}), ({'reserved': '/r'}, {'generation': 1}), ({'active': '/a'}, CLAIM)):
            with self.subTest(events=events), self.refused('execution_invalid'):
                model.legacy_launch(events, claim)

    def test_closing_events(self):
        model.check_closing_event('released', 'active', {'outcome_sha256': SHA})
        model.check_closing_event('retired', 'active', {'reason': 'lost'})
        for name, state, event, message in (('released', 'reserved', {'outcome_sha256': SHA}, 'Release'),
                                            ('released', 'active', {}, 'Release'),
                                            ('retired', 'released', {'reason': 'lost'}, 'retirement'),
                                            ('retired', 'active', {'reason': ' '}, 'retirement'),
                                            ('retired', 'active', {'reason': None}, 'retirement')):
            with self.subTest(name=name, state=state, event=event), self.refused('execution_invalid', message):
                model.check_closing_event(name, state, event)
        self.assertTrue(all(model.execution_closed(s) for s in ('legacy', 'released', 'retired')))
        self.assertFalse(any(model.execution_closed(s) for s in ('reserved', 'active', 'uncertain')))

    def test_writer_authority(self):
        info = {'dispatch': '/d.md', 'execution_id': UUID, 'generation': 1, 'state': 'active', **DISPATCH_FIELDS}
        model.require_execution(info, '/d.md', UUID, '1')
        for args in (('/e.md', UUID, '1'), ('/d.md', 'x', '1'), ('/d.md', UUID, '2')):
            with self.subTest(args=args), self.refused('execution_stale'):
                model.require_execution(info, *args)
        with self.refused('execution_stale'):
            model.require_execution({'dispatch': '/d.md', 'state': 'legacy'}, '/d.md', None, 'None')
        model.require_execution_environment(info, {'SOFTWARE_FACTORY_RUN_ID': 'u', 'SOFTWARE_FACTORY_ATTEMPT': ''})
        with self.refused('execution_stale', 'writer'):
            model.require_execution_environment(info, {'SOFTWARE_FACTORY_WORKER_NAME': 'w2'})
        model.require_slot([{'a': 1, 'b': 2}], {'a': 1})
        for entries in ([], [{'a': 1}, {'a': 1}], [{'a': 2}], ['a']):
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


if __name__ == '__main__':
    unittest.main()
