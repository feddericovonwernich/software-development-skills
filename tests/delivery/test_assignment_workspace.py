"""Workspace checks: the write scope a worker declares and what its preflight refuses.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import assignment as model


class WorkspaceCheckTest(unittest.TestCase):
    """The rules behind factory git preflight, planning-check, checkpoint-check and delivery-check."""

    def test_scope_paths_refuses_what_a_posix_path_reading_refused(self):
        import itertools
        from pathlib import PurePosixPath

        def before(value):
            path = PurePosixPath(value)
            return not value or path.is_absolute() or '..' in path.parts or value.startswith(':') or str(path) == '.'

        for size in range(1, 6):
            for chars in itertools.product('a./:', repeat=size):
                value = ''.join(chars)
                try:
                    model.scope_paths([value])
                    refused = False
                except Failure:
                    refused = True
                self.assertEqual(refused, before(value), value)

    def test_in_scope_matches_an_entry_or_below_it(self):
        self.assertTrue(model.in_scope('src/a.py', ['src/']))
        self.assertTrue(model.in_scope('src', ['src']))
        self.assertFalse(model.in_scope('srcx/a.py', ['src']))

    def test_preflight_violations_in_order(self):
        codes = [p['code'] for p in model.preflight_violations(None, 'main', False, ['x'])]
        self.assertEqual(codes, ['base_not_ancestor', 'detached_head', 'outside_scope'])
        self.assertEqual([p['code'] for p in model.preflight_violations('main', 'main', True, [])], ['base_branch'])
        self.assertEqual(len(model.preflight_judgment(None, [])), 3)

    def test_planning_needs_a_merged_pr_or_evidence(self):
        problems, judgment = model.planning_violations(False, None, None)
        self.assertEqual([p['code'] for p in problems], ['planning_pr_proof_missing'])
        problems, _ = model.planning_violations(True, {'state': 'OPEN'}, None)
        self.assertEqual([p['code'] for p in problems], ['planning_content_mismatch', 'planning_pr_not_merged'])
        self.assertEqual(model.planning_violations(False, {'state': 'MERGED', 'mergedAt': 't'}, None)[0], [])
        self.assertEqual(model.planning_violations(False, None, 'proof.md')[0], [])

    def test_run_evidence_is_never_committed_or_published(self):
        self.assertTrue(model.is_run_evidence('.sdlc/orchestrations/run/x.md'))
        self.assertFalse(model.is_run_evidence('.sdlc/orchestrations-old'))
        problems, _ = model.checkpoint_violations([], ['.sdlc/orchestrations'], True, True, ['src'])
        self.assertEqual([p['code'] for p in problems], ['run_evidence_staged', 'red_checkpoint'])
        problems, judgment = model.delivery_violations(['x'], ['.sdlc/orchestrations/a'], [])
        self.assertEqual([p['code'] for p in problems], ['outside_scope', 'run_evidence_outgoing'])
        self.assertEqual(len(judgment), 3)


if __name__ == '__main__':
    unittest.main()
