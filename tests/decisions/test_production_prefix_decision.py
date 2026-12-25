"""Which decisions must be approved before a producer of this decision may dispatch?

GateRound's production_prefix answers it (#185). Dispatch admission verifies the active gate sequence up to its last
decision (verify with producer, from cli/dispatch.py), and awaited_review waits on the same decisions. Both reviews of
#186 found the waiting rule had re-sliced the order on its own. production_inputs names the approvals the round
consumes; these pin them to the prefix on every producer decision of a whole-ticket and a staged route, so the
decisions admission verifies cover what the producer consumes.

When the staged plan cannot order the slices yet (its latest round is a producer round), the losing input was a
plan producer that waited on nothing, so the ticket could not stop. Architecture and the plan, the decisions known to
come first, are the prefix then for waiting (known), never for admission.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli.handoff import production_inputs
from factorylib.core import Failure
from factorylib.delivery.gate import gate_sequence, production_prefix, unsatisfied_predecessor

SLICES = ['slice-01', 'slice-02']
ARCHITECTURE, PLAN = ('architecture', 'ticket'), ('tests', 'plan')
WHOLE = [ARCHITECTURE, ('tests', 'ticket'), ('code', 'ticket'), ('documentation', 'ticket')]
STAGED = [ARCHITECTURE, PLAN, *((gate, scope) for scope in SLICES for gate in ('tests', 'code')),
          ('code', 'cumulative'), ('documentation', 'ticket')]


def _plan(key):
    return {'inspection': {'inputs': {'slices': SLICES}}}


def _unreadable(key):
    raise Failure('invalid_gate', 'The staged plan has no review round yet')


class ProductionPrefixDecisionTest(unittest.TestCase):
    def consumed(self, keys, target, staged):
        """The gate sequence up to the last decision a producer of target consumes (production_inputs)."""
        rounds = {key: (f'{key[0]}-{key[1]}.md', dict(manifest='m', binding='b', assignments=[])) for key in keys}
        if target[0] == 'code':
            last = ('tests', target[1])
        else:
            refs = production_inputs(rounds, dict(gate=target[0], scope=target[1]), None,
                                     lambda link, ledger, root: {'inputs': {'slices': SLICES}})
            last = next(key for key, (link, _) in rounds.items() if link == list(refs)[-1])
        ordered = gate_sequence(rounds, 'full', last, staged, True, _plan)
        return ordered[:ordered.index(last) + 1]

    def test_admission_and_the_waiting_prefix_agree_on_every_producer(self):
        for keys, staged in ((WHOLE, False), (STAGED, True)):
            for target in keys[1:]:
                if target == ('code', 'cumulative'):
                    # Reviewed only: assignment admission refuses its producer (Astra review of #186). Waiting still
                    # reads the decisions before its review.
                    self.assertEqual(production_prefix(dict.fromkeys(keys), 'full', target, staged, True, _plan),
                                     keys[:keys.index(target)])
                    continue
                with self.subTest(target=target):
                    self.assertEqual(production_prefix(dict.fromkeys(keys), 'full', target, staged, True, _plan),
                                     self.consumed(keys, target, staged))
            self.assertEqual(production_prefix(dict.fromkeys(keys), 'full', ARCHITECTURE, staged, True, _plan), [])

    def test_an_unordered_staged_plan_leaves_the_decisions_known_to_come_first(self):
        latest = dict.fromkeys(STAGED)
        self.assertEqual(production_prefix(latest, 'full', PLAN, True, True, _unreadable), [ARCHITECTURE])
        for target in STAGED[2:]:
            with self.subTest(target=target):
                self.assertEqual(production_prefix(latest, 'full', target, True, True, _unreadable, known=True),
                                 [ARCHITECTURE, PLAN])
                # Admission takes no partial prefix: the plan must order the slices.
                with self.assertRaises(Failure):
                    production_prefix(latest, 'full', target, True, True, _unreadable)
        # Not a decision the staged route does not have, nor documentation it does not require.
        for target, docs in ((('tests', 'ticket'), True), (('documentation', 'ticket'), False)):
            with self.subTest(target=target), self.assertRaises(Failure):
                production_prefix(latest, 'full', target, True, docs, _unreadable, known=True)

    def test_the_first_predecessor_admission_refuses_on_and_whether_a_review_can_satisfy_it(self):
        prefix = WHOLE[:3]
        current = {key: dict(index=n, review=True, superseded=False) for n, key in enumerate(prefix)}
        self.assertIsNone(unsatisfied_predecessor(prefix, current, set()))
        # The first pending review in order decides, and approving it can satisfy admission.
        self.assertEqual(unsatisfied_predecessor(prefix, current, {prefix[1], prefix[0]}), (prefix[0], True))
        # No review now satisfies a producer round, a superseded review round, a missing round, or a latest round
        # that predates the one before it (verify_sequence), even while a later review is pending.
        for name, rounds in (('producer', {**current, prefix[1]: dict(current[prefix[1]], review=False)}),
                             ('superseded', {**current, prefix[1]: dict(current[prefix[1]], superseded=True)}),
                             ('missing', {key: value for key, value in current.items() if key != prefix[1]}),
                             ('predates', {**current, prefix[1]: dict(current[prefix[1]], index=0)})):
            with self.subTest(name):
                self.assertEqual(unsatisfied_predecessor(prefix, rounds, {prefix[1], prefix[2]}), (prefix[1], False))

    def test_a_decision_off_the_route_has_no_prefix(self):
        self.assertEqual(production_prefix({}, 'light', ('final', 'ticket')), [])
        for mode, target in (('light', ('tests', 'ticket')), ('full', ('final', 'ticket'))):
            with self.subTest(mode=mode), self.assertRaises(Failure):
                production_prefix(dict.fromkeys(WHOLE), mode, target, False, True, _plan)
        # Unless told otherwise, the route is the whole ticket's, without documentation.
        self.assertEqual(production_prefix({}, 'full', ('tests', 'ticket')), [ARCHITECTURE])

        def stale(key):
            raise Failure('stale_binding', 'The plan changed')
        for code, target, options in (
                ('invalid_gate', PLAN, {}), ('invalid_gate', ('documentation', 'ticket'), {}),
                # Nor does it guess the order of slices without their plan.
                ('invalid_gate', ('tests', 'slice-01'), dict(staged=True)),
                ('stale_binding', ('tests', 'slice-01'), dict(staged=True, plan=stale, known=True))):
            with self.subTest(target=target, options=options), self.assertRaises(Failure) as caught:
                production_prefix({PLAN: 1} if options.get('known') else {}, 'full', target, **options)
            self.assertEqual(caught.exception.code, code)


if __name__ == '__main__':
    unittest.main()
