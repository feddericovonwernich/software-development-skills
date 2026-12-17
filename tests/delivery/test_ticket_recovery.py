"""TicketDelivery's recovery rules (delivery/ticket/model/recovery.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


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


if __name__ == '__main__':
    unittest.main()
