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
    HELD = dict(state='held', source=SOURCE, digest='h', sequence=0)
    PRESERVED = dict(HELD, state='preserved', archive='/a', snapshot='s')
    RETIRED = dict(PRESERVED, state='retired')
    ADOPTED = dict(PRESERVED, state='adopted', successor='new', planning_root='/p')

    def test_ledger_sequence(self):
        def event(state, **fields):
            return dict(dict(state=state, previous='h', source=SOURCE), **fields)
        refresh = event('held', refresh_of='h')
        renewal = event('adopted', reauthorizes='h', successor='new', snapshot='s')
        orphaned = event('held', source=dict(SOURCE, run='new'))
        other = dict(SOURCE, run='other')
        for before, following, valid in (
                (None, event('held'), True), (None, event('preserved'), False),
                (None, event('held', source=dict(SOURCE, ticket='U')), False),
                (self.HELD, event('preserved', snapshot='s'), True), (self.HELD, event('preserved', previous='x'), False),
                (self.HELD, event('preserved', source=other), False), (self.HELD, event('held'), False),
                (self.HELD, refresh, True), (self.PRESERVED, refresh, True), (self.ADOPTED, refresh, False),
                (self.HELD, dict(refresh, state='preserved'), False), (self.HELD, dict(refresh, refresh_of='x'), False),
                (self.HELD, dict(refresh, source=other), False),
                (self.PRESERVED, event('retired', snapshot='s'), True), (self.PRESERVED, event('retired', snapshot='t'), False),
                (self.RETIRED, event('adopted', snapshot='s'), True), (self.RETIRED, event('adopted', snapshot='t'), False),
                (self.ADOPTED, renewal, True), (self.RETIRED, renewal, False), (self.ADOPTED, dict(renewal, state='preserved'), False),
                (self.ADOPTED, dict(renewal, reauthorizes='x'), False), (self.ADOPTED, dict(renewal, successor='other'), False),
                # The successor's own delivery may be lost in turn, and only that one.
                (self.ADOPTED, orphaned, True), (self.ADOPTED, event('held', source=other), False)):
            with self.subTest(before=before and before['state'], event=following):
                self.assertIs(model.recovery_event_valid(following, before, 'h', f'000001-{DIGEST}.json', DIGEST, 1, 'T'), valid)
        for name in (f'000000-{DIGEST}.json', '000001-x.json'):
            self.assertFalse(model.recovery_event_valid(event('held'), None, 'h', name, DIGEST, 1, 'T'))

    def test_successors(self):
        self.assertTrue(model.successor_eligible(self.ADOPTED, '/p', 'new'))
        with_worktree = dict(standalone=False, reuses_worktree=lambda: False)
        model.require_successor(self.ADOPTED, '/p', 'new', **with_worktree)
        for state, root, run in ((dict(self.ADOPTED, state='retired'), '/p', 'new'), (self.ADOPTED, '/q', 'new'),
                                 (self.ADOPTED, '/p', 'old')):
            with self.subTest(state=state['state'], root=root, run=run):
                self.assertFalse(model.successor_eligible(state, root, run))
                refuses(self, 'recovery_hold', model.require_successor, state, root, run, **with_worktree)
        for change in (dict(standalone=True, reuses_worktree=never), dict(reuses_worktree=lambda: True)):
            refuses(self, 'recovery_hold', model.require_successor, self.ADOPTED, '/p', 'new', **dict(with_worktree, **change))
        for blank in (('owner', ' '), (' ', 'reason')):
            refuses(self, 'authorization_required', model.recovery_authorization, *blank)
        ready = dict(status='Ready', confirmed=True, planning_verified=True)
        model.require_ready_successor(ready)
        for change in (dict(status='Draft'), dict(confirmed=False), dict(planning_verified=False)):
            with self.subTest(change=change):
                refuses(self, 'invalid_recovery', model.require_ready_successor, dict(ready, **change))
        refuses(self, 'invalid_recovery', model.require_new_run, 'old', 'old')
        initial = dict(run='new', ticket='T', attempt=1)
        model.require_initial_successor(initial, 'new', 'T')
        for change in (dict(run='old'), dict(ticket='U'), dict(attempt=2)):
            with self.subTest(change=change):
                refuses(self, 'invalid_recovery', model.require_initial_successor, dict(initial, **change), 'new', 'T')
        refuses(self, 'invalid_recovery', model.require_bound_adoption, dict(recovery='x'), dict(digest='d'))
        model.require_bound_adoption(dict(recovery='a'), dict(digest='d', adoption='a'))
        model.require_bound_adoption({}, None)

    def test_an_adoption_stands_while_its_planning_does(self):
        now = dict(ticket='t1', intake='IN-1')
        for pinned, same in ((now, True), (dict(now, ticket='t0'), False), (dict(now, intake='IN-2'), False),
                             # Before ADR-046 the pin held the note's bytes, which no longer count, and no intake.
                             (dict(ticket='t1', source='bytes'), True), (dict(ticket='t0', source='bytes'), False)):
            with self.subTest(pinned=pinned):
                self.assertIs(model.same_planning(pinned, now), same)

    def test_orphan_evidence(self):
        live = [dict(attempt='a', effects=['e'])]
        self.assertTrue(model.holds_extend(['h1'], live, ['h1', 'h2'], SOURCE['holds']))
        for prior, found, hashes, holds in ((['h1'], [dict(attempt='a', effects=['f'])], ['h1'], SOURCE['holds']),
                                            (['h1'], live, ['h2'], SOURCE['holds']), (['h1'], live, ['h1'], [dict(effects=['e'])])):
            with self.subTest(hashes=hashes, holds=holds):
                self.assertFalse(model.holds_extend(prior, found, hashes, holds))
        model.require_resolved_holds(SOURCE)
        refuses(self, 'recovery_hold', model.require_resolved_holds, dict(holds=[*SOURCE['holds'], dict(state='unknown')]))
        pin = dict(delivery_root='/d', run='old', ticket='T')
        model.require_orphan_pin(pin, '/d', SOURCE)
        for change in (dict(delivery_root='/x'), dict(run='new'), dict(ticket='U')):
            with self.subTest(change=change):
                refuses(self, 'invalid_recovery', model.require_orphan_pin, dict(pin, **change), '/d', SOURCE)
        for parts in (('src', '.env.local'), ('keys', 'server.pem'), ('home', '.SSH', 'config')):
            self.assertTrue(model.excluded(parts))
        self.assertFalse(model.excluded(('src', 'main.py')))

    def step(self, action, state, source=SOURCE, **options):
        decided = dict(authorized_by='owner', reason='r') if action not in ('hold', 'preserve') else {}
        return model.recovery_step(action, state, source, **dict(
            dict(orphan='old', successor='new', root='/p', snapshot='s', extends=never), **decided, **options))

    def test_each_step_follows_the_retained_state_and_a_retry_repeats_it(self):
        basis = dict(authorized_by='owner', reason='r')
        confirmed = dict(writers_inactive=True, effects_cleared=True)
        named = dict(source=SOURCE, archive='/a', snapshot='s', **basis)
        retired = dict(named, state='retired', **confirmed)
        adopted = dict(named, state='adopted', successor='new', planning_root='/p')
        for action, state, options, fields in (
                ('hold', None, {}, dict(state='held', source=SOURCE)), ('hold', self.HELD, {}, dict(state='held', source=SOURCE)),
                ('preserve', self.HELD, {}, dict(state='preserved', source=SOURCE)),
                ('preserve', self.PRESERVED, {}, dict(state='preserved', source=SOURCE)),
                ('retire', self.PRESERVED, confirmed, retired), ('adopt', self.RETIRED, {}, adopted)):
            with self.subTest(action=action, state=state and state['state']):
                decided, retry = self.step(action, state, **options)
                self.assertEqual((decided, bool(retry)), (fields, bool(state and state['state'] == fields['state'])))
        # A later orphan is the adopted successor's own delivery.
        lost = dict(SOURCE, run='new')
        self.assertEqual(self.step('hold', self.ADOPTED, lost, orphan='new')[0], dict(state='held', source=lost))
        for action, state, options, code in (
                ('hold', None, dict(source=None), 'invalid_recovery'), ('hold', None, dict(orphan='other'), 'invalid_recovery'),
                ('hold', self.PRESERVED, {}, 'recovery_hold'), ('hold', self.ADOPTED, {}, 'recovery_hold'),
                ('hold', dict(self.PRESERVED, successor='old'), {}, 'recovery_hold'),
                ('hold', self.HELD, dict(source=dict(SOURCE, record='/x')), 'invalid_recovery'),
                ('preserve', None, {}, 'invalid_recovery'), ('preserve', self.RETIRED, {}, 'invalid_recovery'),
                ('preserve', self.HELD, dict(source=dict(SOURCE, record='/x')), 'invalid_recovery'),
                ('retire', self.HELD, confirmed, 'invalid_recovery'),
                ('retire', self.PRESERVED, dict(confirmed, snapshot='t'), 'invalid_recovery'),
                ('retire', self.PRESERVED, dict(writers_inactive=True), 'authorization_required'),
                ('retire', self.PRESERVED, dict(effects_cleared=True), 'authorization_required'),
                ('adopt', self.PRESERVED, {}, 'invalid_recovery')):
            with self.subTest(action=action, state=state and state['state'], options=options):
                refuses(self, code, self.step, action, state, **options)
        model.require_same_retry(dict(a=1, b=2), dict(a=1))
        refuses(self, 'invalid_recovery', model.require_same_retry, dict(a=1), dict(a=2))

    def test_a_refresh_keeps_the_orphan_and_its_effect_history(self):
        extended = dict(previous='h', extends=lambda: True)
        for state in (self.HELD, self.PRESERVED):
            fields, retry = self.step('refresh', state, dict(SOURCE, holds=[]), **extended)
            self.assertEqual((fields, bool(retry)), (dict(state='held', source=dict(SOURCE, holds=[]), authorized_by='owner',
                                                          reason='r', refresh_of='h'), False))
        self.assertTrue(self.step('refresh', dict(self.HELD, digest='h2', refresh_of='h'), previous='h')[1])
        for state, options in ((None, {}), (self.HELD, dict(previous='x')), (self.ADOPTED, {}),
                               (self.HELD, dict(extends=lambda: False)), (self.HELD, dict(source=dict(SOURCE, record='/x'))),
                               (self.HELD, dict(source=dict(SOURCE, worktree='/x')))):
            with self.subTest(state=state and state['state'], options=options):
                refuses(self, 'invalid_recovery', self.step, 'refresh', state, **dict(extended, **options))

    def test_only_the_same_successor_renews_its_planning_authority(self):
        fields, retry = self.step('reauthorize', self.ADOPTED, previous='h')
        self.assertEqual((fields['reauthorizes'], fields['adoption'], fields['successor'], retry), ('h', 'h', 'new', False))
        renewed = dict(self.ADOPTED, digest='h2', reauthorizes='h', adoption='h')
        self.assertTrue(self.step('reauthorize', renewed, previous='h')[1])
        self.assertEqual(self.step('reauthorize', renewed, previous='h2')[0]['adoption'], 'h')
        for state, options in ((self.RETIRED, {}), (self.ADOPTED, dict(successor='other')), (self.ADOPTED, dict(root='/q')),
                               (self.ADOPTED, dict(previous='x'))):
            with self.subTest(state=state['state'], options=options):
                refuses(self, 'invalid_recovery', self.step, 'reauthorize', state, **dict(dict(previous='h'), **options))


if __name__ == '__main__':
    unittest.main()
