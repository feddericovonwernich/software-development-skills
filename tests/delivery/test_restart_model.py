"""What a ticket's restart ledger holds, and what its base may contain (ADR-047)."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.ticket import (
    base_problem, held_restart, kept_start, names_restart, next_restart_state, require_bound_start, require_preserved_refs, require_restarted,
    restart_basis, restart_event_valid, standing_restart,
)

PLACE = ('run', '/planning')
STATEMENTS = dict(writers_inactive=True, effects_cleared=True)


def state(kind, **fields):
    return dict(dict(kind=kind, digest='d', restart='r', run='run', planning_root='/planning', branch='plan',
                     decided=dict(recovery=None)), **fields)


class RestartModelTest(unittest.TestCase):
    def test_which_event_may_follow_another(self):
        def valid(event, current, name='000002-e.json'):
            return restart_event_valid(event, current, name, 'e', 2, 'T-1')

        def event(kind, **fields):
            return dict(dict(kind=kind, ticket='T-1', previous='d', restart='r', recovery=None), **fields)
        for before, kind, fields, legal in (
                (None, 'left', dict(previous=None), True), (None, 'restart', dict(previous=None), True), (None, 'restored', dict(previous=None), False),
                ('left', 'restart', {}, True), ('left', 'started', {}, False), ('restart', 'restored', {}, True), ('restored', 'started', {}, True),
                ('started', 'started', {}, True), ('started', 'left', {}, False),
                # A second restart needs a newer recovery, or replaces the one before it.
                ('started', 'restart', {}, False), ('started', 'restart', dict(recovery='n'), True), ('restored', 'restart', dict(replaces='r'), True),
                ('restored', 'restart', dict(replaces='q'), False),
                ('restart', 'restored', dict(restart='q'), False), ('restored', 'started', dict(restart='q'), False),
                ('left', 'restart', dict(previous='c'), False), ('left', 'restart', dict(ticket='T-2'), False)):
            with self.subTest(before=before, kind=kind, fields=fields):
                self.assertIs(valid(event(kind, **fields), before and state(before)), legal)
        for name in ('000001-e.json', '000002-f.json'):
            self.assertFalse(valid(event('restart'), state('left'), name))

    def test_the_state_keeps_what_was_decided_and_every_old_branch(self):
        left = next_restart_state(None, dict(kind='left', branches=[['b', '2']]), 'one')
        self.assertEqual((left['digest'], left['old'], left['decided'], left['restart']), ('one', [('b', '2')], None, None))
        decided = dict(kind='restart', head='c', branches=[['a', '1'], ['b', '2']])
        restart = next_restart_state(left, decided, 'two')
        self.assertEqual((restart['old'], restart['decided'], restart['restart']), ([('a', '1'), ('b', '2')], decided, 'two'))
        restored = next_restart_state(restart, dict(kind='restored', restart='two'), 'three')
        self.assertEqual((restored['digest'], restored['old'], restored['decided'], restored['restart']),
                         ('three', restart['old'], decided, 'two'))
        self.assertEqual(next_restart_state(restored, dict(decided, head='e'), 'four')['decided']['head'], 'e')

    def test_what_holds_a_ticket_and_what_lets_it_start(self):
        for kind, place, recovered, held in (
                (None, PLACE, False, False), ('left', PLACE, False, True), ('left', PLACE, True, True),
                ('restart', PLACE, False, True), ('restored', PLACE, False, False), ('restored', ('other', '/planning'), False, False),
                ('started', PLACE, False, False), ('started', ('other', '/planning'), False, True), ('started', ('run', '/else'), False, True),
                ('started', ('other', '/planning'), True, False)):  # An orphan again: recovery answers.
            with self.subTest(kind=kind, place=place, recovered=recovered):
                self.assertEqual(bool(held_restart(kind and state(kind), *place, recovered=recovered)), held)
        require_restarted(None, *PLACE, recovered=False, standalone=True)
        with self.assertRaisesRegex(Failure, 'starts from a coordinator'):
            require_restarted(state('restored'), *PLACE, recovered=False, standalone=True)

    def test_a_start_that_nothing_is_left_of_and_a_restart_elsewhere(self):
        def standing(kind, contains=True, used=True):
            return standing_restart(state(kind, decided=dict(head='c' * 40, branch='plan')), contains=lambda commit: contains, used=lambda: used)
        self.assertEqual(standing('started')['kind'], 'started')
        self.assertEqual(standing('started', used=False)['kind'], 'restored')
        self.assertTrue(held_restart(standing('started', contains=False, used=False), *PLACE, recovered=True))
        self.assertFalse(held_restart(standing('started', contains=False), *PLACE, recovered=False))  # Its own dispatch holds the commit.
        self.assertEqual(standing('restart', used=False)['kind'], 'restart')
        self.assertEqual(standing_restart(state('left', decided=None), contains=None, used=None)['kind'], 'left')
        self.assertIsNone(standing_restart(None, contains=None, used=None))
        for place in (PLACE, ('later', '/else')):
            with self.subTest(place=place):
                self.assertFalse(held_restart(standing('restored'), *place, recovered=False))
                for kind in ('restart', 'restored'):
                    self.assertIn('lacks its commit', held_restart(standing(kind, contains=False), *place, recovered=False))

    def test_a_dispatch_names_the_restart_and_its_commit(self):
        fields = dict(run='run', restart='r', base_revision='a' * 40)
        for kind, place, named in ((None, PLACE, None), ('left', PLACE, None), ('restart', PLACE, None), ('restored', ('other', '/else'), 'r'),
                                   ('started', PLACE, 'r'), ('started', ('other', '/planning'), None)):
            self.assertEqual(names_restart(kind and state(kind), *place), named)
        require_bound_start(fields, state('started'), '/planning')
        require_bound_start(dict(run='run'), None, '/planning')
        for wrong in (dict(fields, restart='x'), dict(run='run', restart='r'), dict(run='run'), dict(fields, base_revision='main')):
            with self.subTest(wrong=wrong), self.assertRaises(Failure):
                require_bound_start(wrong, state('started'), '/planning')
        with self.assertRaises(Failure):
            require_bound_start(fields, None, '/planning')

    def test_a_replacement_keeps_the_starting_commit(self):
        first = dict(repository='/r', branch='b', base='main', base_revision='a' * 40, restart='r')
        self.assertEqual(kept_start(first), dict(base_revision='a' * 40, restart='r'))
        require_preserved_refs(dict(first), first)
        require_preserved_refs(dict(repository='/r', branch='b', base='main'), dict(repository='/r', branch='b', base='main'))
        for changed in (dict(first, base_revision='b' * 40), {key: first[key] for key in ('repository', 'branch', 'base')}):
            with self.subTest(changed=changed), self.assertRaises(Failure):
                require_preserved_refs(changed, first)

    def test_a_recovery_must_be_retired_and_new(self):
        def basis(current, recovery, successor=False, statements=STATEMENTS, traces=()):
            return restart_basis(current, recovery, lambda: list(traces), successor=successor, authorized={}, statements=statements)
        self.assertEqual(basis(None, dict(state='retired', digest='n'), statements={}), dict(recovery='n', left=None))
        self.assertEqual(basis(None, None), dict(STATEMENTS, recovery=None, left=None))
        self.assertEqual(basis(state('left'), None)['left'], 'd')
        for kind, earlier in (('started', 'm'), ('restored', 'n')):  # A recovery counts once a start has used it up.
            self.assertEqual(basis(state(kind, decided=dict(recovery=earlier)), dict(state='retired', digest='n'))['recovery'], 'n')
        adopted = dict(state='adopted', digest='n', successor='s')
        self.assertEqual(basis(state('restored', elsewhere=True), adopted, successor=True), dict(recovery='n', left=None))
        for current, recovery, options in (
                (None, dict(state='preserved', digest='n'), {}), (None, adopted, {}), (None, adopted, dict(successor=True)),
                (state('restored', elsewhere=True), dict(state='preserved', digest='n'), dict(successor=True)),
                (state('restored'), adopted, dict(successor=True)), (state('restored', elsewhere=True), adopted, {}),
                (state('started'), None, {}), (state('started', decided=dict(recovery='n')), dict(state='retired', digest='n'), {}),
                (None, None, dict(traces=['run x'])), (state('left'), None, dict(traces=['run x'])),
                (None, None, dict(statements=dict(STATEMENTS, effects_cleared=False)))):
            with self.subTest(current=current, recovery=recovery, options=options), self.assertRaises(Failure):
                basis(current, recovery, **options)

    def test_the_old_delivery_excludes_only_what_is_its_own(self):
        self.assertEqual(base_problem([('old', 't', {'s', 't'})], set()), (None, []))
        self.assertEqual(base_problem([('old', 't', set())], {'t'}), (None, []))  # It never had a commit of its own.
        self.assertIn('last commit', base_problem([('old', 't', {'s', 't'})], {'s', 't'})[0])
        for old, base, asked in (([('old', 't', {'s', 't'})], {'s'}, 'holds 1 commits'), ([('old', 't', None)], set(), 'could not be read'),
                                 ([('old', 't', {'t'})], None, 'could not be read'), ([], set(), 'not known here')):
            with self.subTest(old=old, base=base):
                refusal, doubts = base_problem(old, base)
                self.assertIsNone(refusal)
                self.assertIn(asked, ' '.join(doubts))


if __name__ == '__main__':
    unittest.main()
