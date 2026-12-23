"""The one-process-scope rule, on a minimal repository with one stray reader introduced."""
import unittest

from guards import rules
from guards.rules.code import identity
from guards.tests.repository_fixture import breaches, repository_copy


class ProcessScopeRuleTest(unittest.TestCase):
    setUp = repository_copy

    def test_only_the_declared_readers_compose_a_scope(self):
        reading = f"scope = os.readlink('{identity.NAMESPACE}')\n"
        for name in (*identity.READERS, 'tests/test_stray.py', 'src/bin/stray', 'src/extensions/factory-trace/stray.ts',
                     'src/extensions/factory-trace/node_modules/dependency.ts'):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(reading)
        (self.root / 'tests/test_near.py').write_text("other = os.readlink('/proc/self/ns/net')\n")
        self.assertEqual(breaches(self, identity.one_process_scope),
                         ['src/bin/stray', 'src/extensions/factory-trace/stray.ts', 'tests/test_stray.py'])

    def test_the_repository_follows_it_and_every_reader_still_reads(self):
        self.assertEqual(list(identity.one_process_scope(rules.Context())), [])
        for name in identity.READERS:
            self.assertIn(identity.NAMESPACE, (rules.ROOT / name).read_text(), name)


if __name__ == '__main__':
    unittest.main()
