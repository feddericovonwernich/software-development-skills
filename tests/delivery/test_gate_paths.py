"""The GateRound model reads paths as PurePosixPath does."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import link


class PathTest(unittest.TestCase):
    def test_posix_path_matches_pure_posix_path_normal_form(self):
        self.assertEqual(gate.posix_path('a//b/./c/'), 'a/b/c')
        self.assertEqual(gate.posix_path('//a'), '//a')
        self.assertEqual(gate.posix_path('///a'), '/a')
        self.assertEqual(gate.posix_path(''), '.')
        with self.assertRaises(TypeError):
            gate.posix_path(None)

    def test_ancestor_and_gate_folder(self):
        self.assertEqual(gate.gate_folder(link('tests')), 'tests')
        self.assertEqual(gate.ancestor_name('/run/tests/slice-01/round-1/round.md', 3), 'tests')
        self.assertEqual(gate.ancestor_name('round-1/round.md', 2), '')


if __name__ == '__main__':
    unittest.main()
