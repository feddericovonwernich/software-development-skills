"""What a ticket's restart ledger holds, and what its base may contain (ADR-047)."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.ticket import (
    base_problem, held_restart, kept_start, names_restart, require_bound_start, require_preserved_refs, restart_basis, standing_restart,
)

PLACE = ('run', '/planning')
STATEMENTS = dict(writers_inactive=True, effects_cleared=True)


def state(kind, **fields):
    return dict(dict(kind=kind, digest='d', restart='r', run='run', planning_root='/planning', branch='plan',
                     decided=dict(recovery=None)), **fields)


class RestartModelTest(unittest.TestCase):
    def test_what_holds_a_ticket_and_what_lets_it_start(self):
        for kind, place, recovered, held in (
                (None, PLACE, False, False), ('left', PLACE, False, True), ('left', PLACE, True, True),
                ('restart', PLACE, False, True), ('restored', PLACE, False, False), ('restored', ('other', '/planning'), False, False),
                ('started', PLACE, False, False), ('started', ('other', '/planning'), False, True), ('started', ('run', '/else'), False, True),
                ('started', ('other', '/planning'), True, False)):  # An orphan again: recovery answers.
            with self.subTest(kind=kind, place=place, recovered=recovered):
                self.assertEqual(bool(held_restart(kind and state(kind), *place, recovered=recovered)), held)

    def test_a_start_that_nothing_is_left_of_and_a_restart_elsewhere(self):
        def standing(kind, place=PLACE, contains=True, dispatched=True, traces=()):
            return standing_restart(state(kind, decided=dict(head='c' * 40, branch='plan')), *place, contains=lambda commit: contains,
                                    dispatched=lambda: dispatched, traces=lambda: list(traces))
        later, elsewhere = ('later', '/planning'), ('later', '/else')
        self.assertEqual(standing('started')['kind'], 'started')
        self.assertEqual(standing('started', later, traces=['run x'])['kind'], 'started')
        self.assertEqual(standing('started', later)['kind'], 'restored')
        self.assertEqual(standing('started', dispatched=False, traces=['run x'])['kind'], 'restored')
        self.assertTrue(held_restart(standing('started', contains=False, dispatched=False), *PLACE, recovered=True))
        self.assertIsNone(standing_restart(None, *PLACE, contains=None, dispatched=None, traces=None))
        for place in (PLACE, elsewhere):
            with self.subTest(place=place):
                self.assertFalse(held_restart(standing('restored', place), *place, recovered=False))
                for kind in ('restart', 'restored'):
                    self.assertIn('lacks its commit', held_restart(standing(kind, place, contains=False), *place, recovered=False))

    def test_a_dispatch_names_the_restart_and_its_commit(self):
        fields = dict(run='run', restart='r', base_revision='a' * 40)
        self.assertEqual(names_restart(state('started'), *PLACE), 'r')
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
        self.assertEqual(basis(state('left'), None)['left'], 'd')
        adopted = dict(state='adopted', digest='n', successor='s')
        self.assertEqual(basis(state('restored', elsewhere=True), adopted, successor=True), dict(recovery='n', left=None))
        for current, recovery, options in (
                (None, dict(state='preserved', digest='n'), {}), (None, adopted, {}),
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
