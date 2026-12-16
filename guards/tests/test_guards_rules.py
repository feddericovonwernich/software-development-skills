"""The test rules themselves: declarations, classification, verdicts and static checks."""
import ast
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest

from guards import rules
from guards.rules.tests import process_policy, static

FACTORY = Path(__file__).resolve().parents[2] / 'bin/factory'


class ProcessPolicyTest(unittest.TestCase):
    def test_declarations_are_checked(self):
        with self.assertRaises(ValueError):
            process_policy.real_processes('convenience')
        with self.assertRaises(ValueError):
            process_policy.external_tools('herdr', reason=' ')
        with self.assertRaises(ValueError):
            process_policy.external_tools('ssh', reason='not a known tool')
        with self.assertRaises(ValueError):
            process_policy.cli_budget(process_policy.CLI_BUDGET, reason='not above the default')

    def test_method_declarations_extend_the_class(self):
        @process_policy.real_processes('entry-point')
        class Declared(unittest.TestCase):
            @process_policy.cli_budget(300, reason='long history')
            def test_long(self):
                pass

            def test_short(self):
                pass

        self.assertEqual(process_policy.policy_of(Declared('test_long')),
                         {'real_processes': 'entry-point', 'cli_budget': 300})
        self.assertEqual(process_policy.policy_of(Declared('test_short')), {'real_processes': 'entry-point'})

    def test_classify(self):
        stub = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (stub / 'herdr').write_text('#!/bin/sh\n')
        (stub / 'herdr').chmod(0o755)
        self.assertEqual(process_policy.classify([FACTORY, '--help'], None), ('factory',))
        self.assertEqual(process_policy.classify([sys.executable, '-c', 'pass', FACTORY], None), ('factory',))
        self.assertIsNone(process_policy.classify([sys.executable, '-c', 'pass'], None))
        self.assertIsNone(process_policy.classify(['herdr', 'pane', 'list'], str(stub)))
        self.assertIsNone(process_policy.classify([stub / 'herdr'], None))
        self.assertEqual(process_policy.classify(['/usr/local/bin/omp'], None),
                         ('tool', 'omp', '/usr/local/bin/omp'))
        self.assertIsNone(process_policy.classify(['git', 'status'], os.environ.get('PATH')))

    def test_violations(self):
        counts = {'factory': 2, 'tools': {'omp': '/usr/local/bin/omp'}, 'cli': 201}
        found = process_policy.violations(counts, {})
        self.assertEqual(len(found), 3)
        self.assertIn('factory_process.run', found[0])
        self.assertIn("external_tools('omp'", found[1])
        self.assertIn('201 CLI calls', found[2])
        declared = {'real_processes': 'concurrency', 'external_tools': frozenset({'omp'}), 'cli_budget': 250}
        self.assertEqual(process_policy.violations(counts, declared), [])
        self.assertEqual(process_policy.violations({'factory': 3}, {}, real_cli=True), [])


class StaticRulesTest(unittest.TestCase):
    def breaches(self, rule, source):
        return [line for line, _ in rule(ast.parse(textwrap.dedent(source)))]

    def test_no_sleeping(self):
        self.assertEqual(self.breaches(static.no_sleeping, '''
            import time
            from time import sleep
            time.sleep(1)
            sleep(0)
            time.monotonic()
        '''), [3, 4, 5])

    def test_installs_use_the_working_tree(self):
        self.assertEqual(self.breaches(static.installs_use_the_working_tree, '''
            install(root, candidate='HEAD')
            install(root, candidate=worktree.revision())
            git('rev-parse', 'HEAD')
        '''), [2])

    def test_helpers_are_not_named_test(self):
        self.assertEqual(self.breaches(static.helpers_are_not_named_test, '''
            class Cases:
                def test_plain(self):
                    pass

                def tested(self, inputs):
                    pass

                def test_with_star(self, *args):
                    pass

                def with_inputs(self, inputs):
                    pass

                @patch.dict(os.environ, A='1')
                @patch.object(module, 'name')
                @mock.patch('module.other')
                def test_patched(self, name, other):
                    pass

                @patch.object(module, 'name', 'replacement')
                def test_replaced(self, extra):
                    pass

            def test_module_function(inputs):
                pass
        '''), [6, 9, 22])

    def test_check_reports_file_and_line(self):
        suite = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (suite / 'test_waits.py').write_text('import time\n\ntime.sleep(1)\n')
        (suite / 'notes.txt').write_text('time.sleep(1)\n')
        self.assertEqual(rules.check(rules.Context(suites=(suite,))),
                         [f'[no-sleep] {suite / "test_waits.py"}:3: sleeps; wait for the condition instead'])


if __name__ == '__main__':
    unittest.main()
