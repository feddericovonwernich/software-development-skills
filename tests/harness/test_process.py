"""In-process CLI runs must be indistinguishable from real processes to the tests that use them."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import factory_process
from support.cli import FACTORY, project


@process_policy.real_processes('equivalence')
class FactoryProcessTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='factory process '))).resolve()
        self.root = self.base / 'planning'
        project(self.root)
        if factory_process.forced_subprocess():
            self.skipTest('Checks in-process runs, which FACTORY_TESTS_SUBPROCESS=1 turns off')

    def both(self, args, **options):
        with patch.dict(os.environ, FACTORY_TESTS_SUBPROCESS='1'):
            real = subprocess.run(args, **options)
        return real, factory_process.run(args, **options)

    def test_results_match_a_real_process(self):
        cases = [
            (['project', 'inspect', 'demo'], {}),                         # success
            (['project', 'inspect', 'missing'], {}),                      # failed check
            (['ticket', 'validate'], {}),                                 # usage error
            (['ticket', '--help'], {}),                                   # argparse exit
            (['--help'], {}),
            (['project', 'inspect', 'demo'], {'text': True}),
        ]
        for args, extra in cases:
            with self.subTest(args=args, **extra):
                real, ours = self.both([FACTORY, '--root', self.root, *args], cwd=self.base,
                                       capture_output=True, **extra)
                self.assertEqual((ours.returncode, ours.stdout, ours.stderr),
                                 (real.returncode, real.stdout, real.stderr))

    def test_environment_and_working_directory_reach_the_cli_and_are_restored(self):
        env = {**os.environ, 'SOFTWARE_FACTORY_COMPONENT': 'ticket_orchestrator',
               'SOFTWARE_FACTORY_DELIVERY_RECORD': str(self.base / 'missing.json')}
        before = (dict(os.environ), os.getcwd(), sys.argv[:])
        real, ours = self.both([FACTORY, 'project', 'inspect', 'demo'], cwd=self.root, env=env,
                               capture_output=True)
        self.assertEqual((ours.returncode, ours.stdout), (real.returncode, real.stdout))
        self.assertNotEqual(ours.returncode, 0)  # The pinned-layout rule saw the environment.
        self.assertEqual((dict(os.environ), os.getcwd(), sys.argv), before)

    def test_output_sinks_and_check(self):
        with tempfile.TemporaryFile() as sink:
            factory_process.run([FACTORY, '--root', self.root, 'project', 'inspect', 'demo'], stdout=sink, check=True)
            sink.seek(0)
            self.assertIn(b'"ok": true', sink.read())
        with self.assertRaises(subprocess.CalledProcessError):
            factory_process.run([FACTORY, '--root', self.root, 'project', 'inspect', 'missing'],
                                stdout=subprocess.DEVNULL, check=True)
        self.assertIn(b'"ok": true', factory_process.check_output([FACTORY, '--root', self.root,
                                                                   'project', 'inspect', 'demo']))

    def test_test_patches_do_not_reach_the_cli(self):
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            from factorylib.planning import project as theirs
        with patch.object(theirs, 'inspect', side_effect=AssertionError('patched')):
            result = factory_process.run([FACTORY, '--root', self.root, 'project', 'inspect', 'demo'],
                                         capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_other_threads_and_commands_use_real_processes(self):
        seen = []
        real_run = subprocess.run

        def spy(*args, **kwargs):
            seen.append(args[0][0])
            return real_run(*args, **kwargs)

        with patch.object(subprocess, 'run', spy):
            worker = threading.Thread(target=factory_process.run,
                                      args=([FACTORY, '--root', self.root, 'project', 'inspect', 'demo'],),
                                      kwargs={'capture_output': True})
            worker.start()
            worker.join()
            factory_process.run([sys.executable, '-c', 'pass'])
            factory_process.run([FACTORY, '--root', self.root, 'project', 'inspect', 'demo'], capture_output=True)
        self.assertEqual([c for c in seen if c in (FACTORY, sys.executable)], [FACTORY, sys.executable])

    def test_an_installation_changed_in_place_runs_its_new_code(self):
        copy = self.base / 'installed/bin'
        shutil.copytree(FACTORY.parent, copy, ignore=shutil.ignore_patterns('__pycache__'))
        entry = copy / 'factory'
        args = [entry, '--root', self.root, 'project', 'inspect', 'demo']
        self.assertEqual(factory_process.run(args, capture_output=True).returncode, 0)
        module = copy / 'factorylib/planning/project.py'
        module.write_text(module.read_text().replace('def inspect(args):', 'def inspect(args):\n    raise OSError("upgraded")', 1))
        upgraded = factory_process.run(args, capture_output=True, text=True)
        self.assertEqual(upgraded.returncode, 1)
        self.assertIn('upgraded', upgraded.stdout)


if __name__ == '__main__':
    unittest.main()
