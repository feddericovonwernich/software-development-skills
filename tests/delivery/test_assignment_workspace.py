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
        # Without a base, only the HEAD is judged; the coordinator identifies the base.
        self.assertEqual([p['code'] for p in model.preflight_violations(None, None, None, [])], ['detached_head'])
        self.assertEqual(len(model.preflight_judgment(None, [])), 3)

    def test_planning_needs_a_merged_pr_or_evidence(self):
        merged = {'state': 'MERGED', 'mergedAt': 't'}
        for mismatch, pr, evidence, codes, judged in (
                (False, None, None, ['planning_pr_proof_missing'], []),
                (True, merged, None, ['planning_content_mismatch'], ['Confirm the PR']),
                (False, {**merged, 'state': 'OPEN'}, None, ['planning_pr_not_merged'], ['Confirm the PR']),
                (False, {**merged, 'mergedAt': None}, None, ['planning_pr_not_merged'], ['Confirm the PR']),
                (False, merged, None, [], ['Confirm the PR']), (False, None, 'proof.md', [], ['Verify merged planning PR evidence'])):
            with self.subTest(mismatch=mismatch, pr=pr, evidence=evidence):
                problems, judgment = model.planning_violations(mismatch, pr, evidence)
                self.assertEqual([p['code'] for p in problems], codes)
                self.assertEqual([item for item, words in zip(judgment, judged) if words not in item], [])
                self.assertEqual(len(judgment), len(judged))

    def test_run_evidence_is_never_committed_or_published(self):
        self.assertTrue(model.is_run_evidence('.sdlc/orchestrations'))
        self.assertTrue(model.is_run_evidence('.sdlc/orchestrations/run/x.md'))
        self.assertFalse(model.is_run_evidence('.sdlc/orchestrations-old'))
        problems, _ = model.checkpoint_violations([], ['.sdlc/orchestrations'], True, True, ['src'])
        self.assertEqual([p['code'] for p in problems], ['run_evidence_staged', 'red_checkpoint'])
        problems, judgment = model.delivery_violations(['x'], [])
        self.assertEqual([p['code'] for p in problems], ['outside_scope'])
        self.assertEqual(len(judgment), 3)
        change = dict(commit='a' * 40, path='.sdlc/orchestrations/a', removed=False, credentials=set(), unpublished=False)
        self.assertEqual([p['code'] for p in model.outgoing_violations([change])], ['run_evidence_outgoing'])
        # What a commit removes is not published, and never hides what the next one carries.
        self.assertEqual([p['code'] for p in model.outgoing_violations([dict(change, removed=True),
                                                                        dict(change, path='keys/server.p12')])],
                         ['credential_outgoing'])

    def test_the_owners_permission_settles_a_commit_and_nothing_else(self):
        asked = dict(answer='ask', reason='Nothing granted', next='Ask')
        for permission, count, text in ((None, 1, 'commit authorization'), (asked, 2, 'commit authorization'),
                                        (dict(answer='allowed'), 1, 'milestone approval')):
            _, judgment = model.checkpoint_violations([], [], False, False, ['src'], permission)
            self.assertEqual(len(judgment), count)
            self.assertIn(text, judgment[0])
        self.assertNotIn('authorization', judgment[0])
        self.assertIn('approved scope', model.checkpoint_violations([], [], False, False, [])[1][-1])


if __name__ == '__main__':
    unittest.main()
