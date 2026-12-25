"""Whether a recorded process may still run, across boots, PID namespaces and starts of a factory's container (ADR-042)."""
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.core import Failure
from factorylib.runtime import _herdr

A, B = (f'{n:08x}-0000-4000-8000-000000000000' for n in (10, 11))
FIRST, SECOND = (f'{n:08x}-0000-4000-8000-000000000000' for n in (1, 2))
OTHER_BOOT = '00000000-0000-4000-8000-000000000001'


class ProcessIdentityTest(unittest.TestCase):
    def setUp(self):
        self.identity = Path(self.enterContext(TemporaryDirectory())) / 'identity'
        self.enterContext(patch.object(_herdr, 'IDENTITY', self.identity))

    def here(self, factory=None, start=None):
        """Run the caller in a start of a factory's container, or outside one."""
        if factory:
            self.identity.write_text(f'{factory}/{start}\n')
        else:
            self.identity.unlink(missing_ok=True)

    def record(self, factory=None, start=None, **changes):
        """This very process, recorded there: its namespace, PID and start time match every caller's."""
        self.here(factory, start)
        instance = runtime.instance(os.getpid())
        boot, namespace, *container = instance['scope'].split('/')
        boot, namespace = changes.get('boot', boot), changes.get('namespace', namespace)
        return dict(instance, scope='/'.join((boot, namespace, *container)))

    def test_bound_command_kills_stragglers_and_reaps_a_timed_out_runner(self):
        output = self.identity.with_name('output')
        with patch.object(subprocess, 'Popen') as start, patch.object(os, 'killpg') as kill:
            runner = start.return_value
            runner.wait.return_value = 0
            self.assertEqual(runtime.run_bound(['check'], output.parent, 5, output)['exit_code'], 0)
            kill.assert_called_with(runner.pid, signal.SIGKILL)
            self.assertEqual(runner.wait.call_count, 1)
            kill.reset_mock()
            runner.wait.side_effect = [subprocess.TimeoutExpired('check', 5), -signal.SIGKILL]
            result = runtime.run_bound(['check'], output.parent, 5, output)
            self.assertEqual(result, dict(exit_code=None, timed_out=True, error='timeout'))
            kill.assert_called_with(runner.pid, signal.SIGKILL)
            runner.wait.assert_called_with()
            runner.wait.side_effect = [KeyboardInterrupt(), -signal.SIGKILL]
            kill.reset_mock()
            with self.assertRaises(KeyboardInterrupt):
                runtime.run_bound(['check'], output.parent, 5, output)
            kill.assert_called_with(runner.pid, signal.SIGKILL)
            runner.wait.assert_called_with()
            start.side_effect = OSError('launch denied')
            self.assertEqual(runtime.run_bound(['check'], output.parent, 5, output)['error'], 'not_started')
            self.assertIn('launch denied', output.read_text())

    def test_a_scope_names_the_container_only_inside_one(self):
        self.assertEqual(len(self.record()['scope'].split('/')), 2)
        self.assertTrue(self.record(A, FIRST)['scope'].endswith(f'/{A}/{FIRST}'))
        self.identity.write_bytes(b'\xff')
        with self.assertRaisesRegex(Failure, 'Unreadable container identity'):
            runtime.instance(os.getpid())

    def test_the_first_difference_decides(self):
        nested = dict(namespace='pid:[1]')
        for recorded, caller, answer in (
                # Another factory is never observed, not even across a reboot of the machine.
                ((B, FIRST, {}), (A, FIRST), 'unknown'),
                ((B, FIRST, dict(boot=OTHER_BOOT)), (A, FIRST), 'unknown'),
                ((A, FIRST, dict(boot=OTHER_BOOT)), (A, SECOND), 'different_boot'),
                ((None, None, dict(boot=OTHER_BOOT)), (None, None), 'different_boot'),
                ((None, None, dict(boot=OTHER_BOOT)), (A, FIRST), 'different_boot'),
                # One side outside a container: the same numbers name different processes.
                ((None, None, {}), (A, FIRST), 'unknown'),
                ((A, FIRST, {}), (None, None), 'unknown'),
                # An earlier start ended, whatever numbers this one reuses.
                ((A, FIRST, {}), (A, SECOND), 'different_boot'),
                ((A, FIRST, nested), (A, SECOND), 'different_boot'),
                ((A, FIRST, nested), (A, FIRST), 'unknown'),
                ((None, None, nested), (None, None), 'unknown'),
                ((A, FIRST, {}), (A, FIRST), 'live'),
                ((None, None, {}), (None, None), 'live')):
            with self.subTest(recorded=recorded, caller=caller):
                factory, start, changes = recorded
                instance = self.record(factory, start, **changes)
                self.here(*caller)
                self.assertEqual(runtime.process(instance), answer)

    def test_an_ended_or_reused_pid_of_this_start_is_gone(self):
        self.here(A, FIRST)
        with subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE) as child:
            instance = runtime.instance(child.pid)
            self.assertEqual(runtime.process(instance), 'live')
        self.assertEqual(runtime.process(instance), 'gone')
        self.assertEqual(runtime.process(dict(runtime.instance(os.getpid()), start='1')), 'gone')
        with self.assertRaises(Failure):
            runtime.instance(child.pid)

    def test_a_malformed_identity_or_record_is_refused(self):
        instance = self.record(A, FIRST)
        for text in ('', A, f'{A}/', f'{A}/{FIRST}/{SECOND}', f'a {FIRST}'):
            self.identity.write_text(text)
            with self.subTest(text=text), self.assertRaises(Failure):
                runtime.process(instance)
        self.here(A, FIRST)
        scope = instance['scope']
        with patch.object(_herdr, '_ticks', return_value='?'):
            self.assertEqual(runtime.process(instance), 'unknown')
        self.assertEqual(runtime.process(dict(instance, pid=2**31 - 1)), 'gone')
        for bad in (None, [], dict(instance, scope=scope.rsplit('/', 1)[0]), dict(instance, scope=f'{scope}/{SECOND}'),
                    dict(instance, scope=None), dict(instance, start=1), dict(instance, start='x'),
                    dict(instance, pid='1'), dict(instance, pid=True), dict(instance, pid=0), dict(instance, pid=2**31)):
            with self.subTest(bad=bad), self.assertRaises(Failure):
                runtime.process(bad)


if __name__ == '__main__':
    unittest.main()
