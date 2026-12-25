"""The Assignment's one answer to "is this retained evidence execution output?" (ADR-025)."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.assignment import authored_twin, evidence_directory, execution_output

D = 'a' * 64
ROUND = 'code/slice-01/round-01/evidence'


def output(path, *, authored=False, empty=False):
    return execution_output(path, D, authored=authored, empty=empty)


class ExecutionOutputTest(unittest.TestCase):
    def test_only_a_file_captured_under_its_digest_is_output(self):
        self.assertIsNone(output(f'{ROUND}/{D}/run.log'))
        self.assertIsNone(output(f'final/round-02/evidence/{D}/junit.xml'))
        # Typed text and its copies are not.
        self.assertEqual(output(f'{ROUND}/authored/{D}/evidence.md'), 'authored')
        self.assertEqual(output(f'{ROUND}/{D}/evidence.md', authored=True), 'authored')
        # Nor are chosen names, snapshots, other digests and blank output.
        for path in (f'{ROUND}/replay.txt', f'{ROUND}/worktree/{D}/counts.py', f'{ROUND}/{"b" * 64}/run.log',
                     f'{ROUND}/{D}/nested/run.log', 'scratch/run.log', f'code/slice-01/evidence/{D}/run.log',
                     f'code/slice-01/round-01/notes/{D}/run.log'):
            with self.subTest(path=path):
                self.assertEqual(output(path), 'not_captured')
        self.assertEqual(output(f'{ROUND}/{D}/run.log', empty=True), 'empty')

    def test_the_facts_a_caller_observes(self):
        for name in (f'{D}/run.log', 'replay.txt'):
            self.assertEqual(evidence_directory(f'{ROUND}/{name}'), ROUND)
        self.assertEqual(authored_twin(f'{ROUND}/{D}/run.log', D), f'{ROUND}/authored/{D}')
        self.assertIsNone(authored_twin('scratch/run.log', D))
