"""Which commit may a closure bind when a retained verification left the approved tests uncommitted? (ADR-026)

In the VF-126 run the cumulative review had to approve the last GREEN revision exactly, which a retained
verification (ADR-022) makes without the slice's approved test, and closure had to bind that same revision
as HEAD. Committing the approved test refused closure; reviewing the commit refused the cumulative gate.
In the VF-127 run closure passed with the approved test untracked, so the closed revision lacked it. The
gate rule stays; TicketDelivery's `final_commit` decides the closure side: the reviewed revision, or a test
checkpoint over it, holding every approved test byte-identical. Holding the inputs fixed and varying one
fact changes only that answer.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.ticket import approved_test_decisions, approved_tests, final_commit

GREEN, CHECKPOINT = '1' * 40, '2' * 40
TEST, LIST = ('100644', 'a' * 64), ('100644', 'b' * 64)
APPROVED = {'test_counts.py': TEST, 'test_lists.py': LIST}


def decide(head=CHECKPOINT, revision=None, clean=True, descends=True, changed=None, committed=None):
    tree = dict(APPROVED) if committed is None else committed
    return final_commit(reviewed=GREEN, revision=head if revision is None else revision, head=head,
                        approved=APPROVED, clean=lambda: clean, descends=lambda: descends,
                        changed=lambda: {'test_counts.py': TEST} if changed is None else changed,
                        committed=lambda names: {name: tree.get(name) for name in names})


class FinalCommitDecisionTest(unittest.TestCase):
    def refused(self, message, **facts):
        with self.assertRaises(Failure) as caught:
            decide(**facts)
        self.assertEqual(caught.exception.code, 'invalid_closure')
        self.assertIn(message, str(caught.exception))

    def test_the_reviewed_revision_or_a_test_checkpoint_over_it(self):
        self.assertEqual(decide(), {'checkpoint': True})
        self.assertEqual(decide(head=GREEN, changed={}), {'checkpoint': False})

    def test_each_fact_refuses_alone(self):
        self.refused('does not match review and checkout HEAD', revision=GREEN)
        self.refused('uncommitted changes', clean=False)
        self.refused('neither the reviewed revision', descends=False)
        self.refused('not an approved test: counts.py', changed={'test_counts.py': TEST, 'counts.py': LIST})
        self.refused('differs from the approved tests: test_counts.py', changed={'test_counts.py': LIST})
        self.refused('not committed in the final commit: test_counts.py', head=GREEN, changed={},
                     committed={'test_lists.py': LIST})
        self.refused('Final commit differs from the approved tests: test_lists.py',
                     committed={**APPROVED, 'test_lists.py': TEST})

    def test_later_slices_replace_earlier_approved_bytes(self):
        current = {('tests', 'plan'): {'inspection': {'inputs': {'slices': ['slice-01', 'slice-02']}}},
                   ('tests', 'slice-02'): {'inspection': {'inputs': {'n': 2}}},
                   ('tests', 'slice-01'): {'inspection': {'inputs': {'n': 1}}}}
        self.assertEqual([scope for scope, _ in approved_test_decisions(current)], ['slice-01', 'slice-02'])
        self.assertEqual(approved_test_decisions({('tests', 'ticket'): {'inspection': {'inputs': {}}}}),
                         [('ticket', {})])
        self.assertEqual(approved_tests([{'t.py': TEST}, {'t.py': LIST}]), {'t.py': LIST})


if __name__ == '__main__':
    unittest.main()
