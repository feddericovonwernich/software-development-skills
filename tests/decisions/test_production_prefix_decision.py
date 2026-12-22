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
from factorylib.delivery.gate import gate_sequence, production_prefix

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
                    continue  # Reviewed only: no producer round dispatches on it.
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

    def test_a_decision_off_the_route_has_no_prefix(self):
        self.assertEqual(production_prefix({}, 'light', ('final', 'ticket')), [])
        for mode, target in (('light', ('tests', 'ticket')), ('full', ('final', 'ticket'))):
            with self.subTest(mode=mode), self.assertRaises(Failure):
                production_prefix(dict.fromkeys(WHOLE), mode, target, False, True, _plan)


if __name__ == '__main__':
    unittest.main()
