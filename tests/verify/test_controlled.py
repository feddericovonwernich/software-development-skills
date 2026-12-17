"""factory-verify's controlled cases name real tests and run them against the installed candidate."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

from support import ROOT
from verification import controlled


class ControlledCasesTest(unittest.TestCase):
    def test_every_case_names_tests(self):
        for scenario, name in controlled.CASES.items():
            with self.subTest(scenario=scenario):
                tests = list(_flatten(unittest.defaultTestLoader.loadTestsFromName(name)))
                self.assertTrue(tests, f'{name} names no test')
                self.assertFalse([t for t in tests if isinstance(t, unittest.loader._FailedTest)], name)

    def test_loaded_cases_use_the_given_factory(self):
        candidate = '/installed/candidate/.software-factory/bin/factory'
        script = textwrap.dedent(f'''
            import json, sys
            from pathlib import Path
            sys.path.insert(0, {str(ROOT / 'src')!r})
            from verification import controlled
            controlled.load(None, Path({candidate!r}))
            seen = {{name: str(module.FACTORY) for name, module in sys.modules.items()
                     if (name.startswith(('support.', 'test_'))) and hasattr(module, 'FACTORY')
                     and name != 'support.factory_process'}}
            print(json.dumps(seen))
        ''')
        env = {key: value for key, value in os.environ.items() if key != 'FACTORY_TESTS_CLI'}
        result = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True, text=True,
                                timeout=60, env=env, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        seen = json.loads(result.stdout)
        self.assertIn('support.cli', seen)
        self.assertIn('support.rounds', seen)
        self.assertEqual({name: path for name, path in seen.items() if path != candidate}, {})

    def test_every_case_imports_outside_the_checkout(self):
        # factory-verify loads cases in a fresh process whose working directory is not the checkout.
        script = textwrap.dedent(f'''
            import json, sys, unittest
            from pathlib import Path
            sys.path.insert(0, {str(ROOT / 'src')!r})
            from verification import controlled
            def flatten(suite):
                for item in suite:
                    yield from flatten(item) if isinstance(item, unittest.TestSuite) else [item]
            failed = sorted(case for case, suite in controlled.load(None, Path({str(ROOT / 'src/bin/factory')!r})).items()
                            if any(isinstance(t, unittest.loader._FailedTest) for t in flatten(suite)))
            print(json.dumps(failed))
        ''')
        env = {key: value for key, value in os.environ.items() if key not in ('FACTORY_TESTS_CLI', 'PYTHONPATH')}
        with tempfile.TemporaryDirectory() as elsewhere:
            result = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True, text=True,
                                    timeout=60, env=env, cwd=elsewhere)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])

    def test_loading_after_fixtures_were_imported_is_refused(self):
        # This process imported support already, so its fixtures keep the checkout's factory.
        with self.assertRaisesRegex(RuntimeError, 'fresh process'):
            controlled.load(['VF-022'], ROOT / 'elsewhere/bin/factory')
        self.assertNotIn('FACTORY_TESTS_CLI', os.environ)


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


if __name__ == '__main__':
    unittest.main()
