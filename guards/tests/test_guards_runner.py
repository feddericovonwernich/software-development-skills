"""guards/run.py enforces the rules on a real run, against a fixture suite."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

from guards.rules import ROOT

GUARDS = ROOT / 'guards'
FACTORY = GUARDS.parent / 'src/bin/factory'


class RunnerTest(unittest.TestCase):
    def run_suite(self, source):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='guards runner ')))
        suite = directory / 'suite'
        suite.mkdir()
        (suite / 'test_cases.py').write_text(textwrap.dedent(source))
        # Tools under `real` count as installed: the child's temporary directory is elsewhere.
        (directory / 'temporary').mkdir()
        (directory / 'real').mkdir()
        herdr = directory / 'real/herdr'
        herdr.write_text('#!/bin/sh\nexit 0\n')
        herdr.chmod(0o755)
        environment = {key: value for key, value in os.environ.items() if key != 'FACTORY_TESTS_SUBPROCESS'}
        environment.update(TMPDIR=str(directory / 'temporary'), REAL_TOOLS=str(directory / 'real'))
        return subprocess.run([sys.executable, GUARDS / 'run.py', '--suite', suite, '-j', '2', '--slowest', '0'],
                              capture_output=True, text=True, timeout=120, env=environment)

    def test_undeclared_processes_fail_and_declared_ones_pass(self):
        result = self.run_suite(f'''
            import os
            import subprocess
            import unittest

            from guards.rules.tests import process_policy

            FACTORY = {str(FACTORY)!r}


            class Cases(unittest.TestCase):
                def test_undeclared(self):
                    subprocess.run([FACTORY, '--help'], capture_output=True, check=True)

                @process_policy.real_processes('entry-point')
                def test_declared(self):
                    subprocess.run([FACTORY, '--help'], capture_output=True, check=True)

                def test_real_tool(self):
                    path = os.environ['REAL_TOOLS'] + os.pathsep + os.environ['PATH']
                    subprocess.run(['herdr'], env=dict(os.environ, PATH=path), check=True)
        ''')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('Ran 3 tests', result.stdout)
        self.assertIn('1 ok, 2 fail', result.stdout)
        self.assertIn('test_cases.Cases.test_undeclared\nGuard rules broken while running', result.stdout)
        self.assertIn('[no-installed-tools] ran the installed herdr', result.stdout)
        self.assertNotIn('test_cases.Cases.test_declared\n', result.stdout)

    def test_no_test_reaches_the_state_of_whoever_runs_the_suite(self):
        result = self.run_suite('''
            import os
            from pathlib import Path
            import unittest


            class Cases(unittest.TestCase):
                def test_inherited(self):
                    Path(os.environ['XDG_STATE_HOME'], 'software-factory').mkdir(parents=True)

                def test_claude(self):
                    Path(os.environ['CLAUDE_CONFIG_DIR']).mkdir(parents=True)
        ''')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count('\nNotADirectoryError'), 2, result.stdout)

    def test_static_rules_stop_the_run_before_any_test(self):
        result = self.run_suite('''
            import time
            import unittest


            class Cases(unittest.TestCase):
                def test_waits(self):
                    time.sleep(0)
        ''')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('Guard rules broken (guards/rules/; why each exists: guards/HISTORY.md):', result.stdout)
        self.assertIn('[no-sleep] ', result.stdout)
        self.assertIn('test_cases.py:8: sleeps', result.stdout)
        self.assertNotIn('Ran ', result.stdout)


if __name__ == '__main__':
    unittest.main()
