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

FACTORY = rules.ROOT / 'src/bin/factory'


class ProcessPolicyTest(unittest.TestCase):
    def test_declarations_are_checked(self):
        with self.assertRaises(ValueError):
            process_policy.real_processes('convenience')
        with self.assertRaises(ValueError):
            process_policy.external_tools('herdr', reason=' ')
        with self.assertRaises(ValueError):
            process_policy.external_tools('ssh', reason='not a known tool')
        self.assertEqual(process_policy.external_tools('claude', reason='a live lane check')(lambda: None).__process_policy__,
                         {'external_tools': frozenset({'claude'})})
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

    def suite(self, files):
        suite = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, source in files.items():
            (suite / name).parent.mkdir(parents=True, exist_ok=True)
            (suite / name).write_text(textwrap.dedent(source))
        return rules.Context(suites=(suite,)), suite

    def test_fixtures_in_support(self):
        context, suite = self.suite({
            'test_a.py': 'import test_b\nfrom test_c import helper\nfrom support.shared import Fixture\n',
            'test_d.py': 'def run():\n    from test_e import late\n    import delivery.test_dispatch\n',
            'support/shared.py': 'class Fixture:\n    def test_leaks(self):\n        pass\n\n    def helper(self):\n        pass\n',
        })
        found = [(Path(path).relative_to(suite).as_posix(), line) for path, line, _ in static.fixtures_in_support(context)]
        self.assertEqual(sorted(found), [('support/shared.py', 2), ('test_a.py', 1), ('test_a.py', 2), ('test_d.py', 2),
                                         ('test_d.py', 3)])

    def test_the_verifier_shares_fixtures_through_support(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'src/verification').mkdir(parents=True)
        (root / 'src/verification/fixture.py').write_text(
            'def create():\n    from support.reset import ResetFixture\n    from test_factory_reset import ResetTest\n')
        found = [(Path(path).name, line) for path, line, _ in static.fixtures_in_support(rules.Context(root=root))]
        self.assertEqual(found, [('fixture.py', 3)])

    def test_test_paths_from_root(self):
        context, suite = self.suite({
            'test_a.py': 'from pathlib import Path\nHERE = Path(__file__).parent\n',
            'support/__init__.py': 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\n',
            'support/paths.py': 'DATA = __file__\n',
        })
        found = [Path(path).relative_to(suite).as_posix() for path, _, _ in static.test_paths_from_root(context)]
        self.assertEqual(sorted(found), ['support/paths.py', 'test_a.py'])

    def test_tests_mirror_domains(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = {
            'src/bin/factorylib/delivery/__init__.py': '',
            'src/bin/factorylib/review/__init__.py': '',
            'src/bin/factorylib/commands.py': "COMMANDS = {'dispatch': 'delivery.dispatch', 'gate': 'review.gate'}\n",
            'tests/__init__.py': '',
            'tests/test_stray.py': '',
            'tests/support/helpers.py': '',
            'tests/delivery/__init__.py': '',
            'tests/delivery/test_dispatch.py': '',
            'tests/delivery/test_gate.py': '',
            'tests/delivery/helpers.py': '',
            'tests/delivery/nested/test_deep.py': '',
            'tests/review/test_closure.py': '',
            'tests/verify/__init__.py': '',
            'tests/verify/test_report.py': '',
            'tests/misc/__init__.py': '',
        }
        for name, source in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(source)
        found = sorted((Path(path).relative_to(root / 'tests').as_posix(), message.split(':')[0])
                       for path, _, message in static.tests_mirror_domains(rules.Context(root=root)))
        self.assertEqual(found, [
            ('delivery/helpers.py', 'shared helpers live in tests/support/, not in a test package'),
            ('delivery/nested', 'test packages are flat'),
            ('delivery/test_gate.py', 'tests the gate command, which belongs to review'),
            ('misc', 'tests/misc is not a factorylib domain (delivery, review) or one of cli, decisions, harness, sandbox, verify'),
            ('review', 'a test package needs an __init__.py, or unittest discovery skips it'),
            ('test_stray.py', 'test modules live in a domain package'),
        ])

    def test_check_reports_file_and_line(self):
        suite = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (suite / 'test_waits.py').write_text('import time\n\ntime.sleep(1)\n')
        (suite / 'notes.txt').write_text('time.sleep(1)\n')
        self.assertEqual(rules.check(rules.Context(suites=(suite,))),
                         [f'[no-sleep] {suite / "test_waits.py"}:3: sleeps; wait for the condition instead'])


if __name__ == '__main__':
    unittest.main()
