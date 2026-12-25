"""Who may take, adopt or keep the coordinator's lock of a run (ADR-042)."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import rounds
from support.cli import FACTORY
from support.continuity import StructuredHerdr, agent

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import schedule
from factorylib.core import Failure
from factorylib.runtime import _herdr

RUN = 'a' * 32
A, B = (f'{n:08x}-0000-4000-8000-000000000000' for n in (10, 11))
FIRST, SECOND = (f'{n:08x}-0000-4000-8000-000000000000' for n in (1, 2))


class CoordinatorLockTest(StructuredHerdr, unittest.TestCase):
    factory = rounds.RoundFixture.factory

    def setUp(self):
        rounds.RoundFixture.setUp(self)
        self.install_snapshot()
        self.observe()
        self.identity = Path(self.enterContext(TemporaryDirectory())) / 'identity'
        self.enterContext(patch.object(_herdr, 'IDENTITY', self.identity))
        self.directory = self.delivery.parent / RUN / 'factory'
        self.metadata = self.directory / 'owner.lock/owner.json'
        self.children = []

    def child(self):
        child = self.enterContext(subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE))
        self.children.append(child)
        return child

    def session(self, name, pane, process=None):
        """The environment of a coordinator session: its harness process defaults to one of its own."""
        process = process or runtime.instance(self.child().pid)
        return dict(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=RUN,
                    SOFTWARE_FACTORY_WORKER_NAME='', SOFTWARE_FACTORY_TICKET_ID='', SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1',
                    SOFTWARE_FACTORY_OWNER_SESSION_ID=name, SOFTWARE_FACTORY_OWNER_PROCESS=json.dumps(process) if process != 'none' else '',
                    HERDR_PANE_ID=pane, HERDR_WORKSPACE_ID=pane.split(':')[0])

    def run_as(self, session, command=schedule.acquire, *, violation=None):
        """Run the command here, not through bin/factory, so that it reads this test's container identity."""
        with patch.dict(os.environ, session):
            if violation is None:
                return command(SimpleNamespace(root=self.root))
            with self.assertRaises(Failure) as caught:
                command(SimpleNamespace(root=self.root))
        self.assertEqual(caught.exception.code, violation, caught.exception)
        return str(caught.exception)

    def end(self, child=-1):
        self.children[child].communicate(timeout=5)

    def held(self, session, message):
        before = self.metadata.read_bytes()
        self.assertIn(message, self.run_as(session, violation='schedule_locked'))
        self.assertEqual(self.metadata.read_bytes(), before)
        self.assertFalse((self.directory / 'ended-owners').exists())

    def kept(self):
        return [json.loads((path / 'owner.json').read_bytes()) for path in (self.directory / 'ended-owners').iterdir()]

    def test_a_fresh_session_takes_only_the_lock_of_an_ended_coordinator_and_keeps_the_original(self):
        old = self.run_as(self.session('old', 'w1:p1'))
        fresh = self.session('fresh', 'w1:p2')
        self.held(fresh, 'is still running')
        self.end(0)
        self.observe(agent('w1:p7', 'old', 'owner', 'idle', self.root))
        self.held(fresh, 'still open in pane w1:p7')
        # A restored pane that is not a plain shell may still be the coordinator's.
        self.observe(agent('w1:p1', 'other', 'owner', 'idle', self.root))
        self.held(fresh, 'cannot identify every pane')
        with patch.object(schedule._runtime, 'snapshot', return_value=None):
            self.held(fresh, 'cannot identify every pane')
        self.observe()
        taken = self.run_as(fresh)
        self.assertEqual((taken['session_id'], json.loads(self.metadata.read_bytes())), ('fresh', taken))
        self.assertEqual(self.kept(), [old])
        # Each takeover keeps its own original.
        self.end()
        self.run_as(self.session('third', 'w1:p3'))
        self.assertCountEqual(self.kept(), [old, taken])

    def test_an_earlier_start_of_the_container_ended_even_if_its_numbers_are_reused(self):
        self.identity.write_text(f'{A}/{FIRST}')
        self.run_as(self.session('old', 'w1:p1'))
        self.identity.write_text(f'{A}/{SECOND}')
        self.run_as(self.session('fresh', 'w1:p2'))
        self.assertEqual(len(self.kept()), 1)

    def test_a_session_open_in_two_processes_has_one_coordinator(self):
        first = self.session('old', 'w1:p1')
        self.run_as(first)
        second = self.session('old', 'w1:p2')
        # Herdr shows only the second pane, as a second server or a missed detection would.
        self.observe(agent('w1:p2', 'old', 'owner', 'working', self.root))
        self.held(second, 'also open in process')
        self.run_as(second, schedule.release, violation='schedule_owner')
        self.run_as(first)

    def test_a_copy_takes_and_adopts_nothing_even_after_a_reboot(self):
        self.identity.write_text(f'{A}/{FIRST}')
        old = self.run_as(self.session('old', 'w1:p1'))
        self.end()
        self.identity.write_text(f'{B}/{SECOND}')
        self.held(self.session('fresh', 'w1:p2'), 'cannot be observed from here')
        self.observe(agent('w1:p1', 'old', 'owner', 'working', self.root))
        self.held(self.session('old', 'w1:p1'), 'cannot be observed from here')
        self.run_as(self.session('old', 'w1:p1'), schedule.release, violation='schedule_owner')
        boot = old['process']['scope'].split('/', 1)[1]
        rebooted = dict(old, process=dict(old['process'], scope='00000000-0000-4000-8000-000000000001/' + boot))
        self.metadata.write_text(json.dumps(rebooted))
        self.observe()
        self.held(self.session('fresh', 'w1:p2'), 'cannot be observed from here')

    def test_a_lock_without_a_process_waits_for_the_owner_but_serves_its_own_session(self):
        self.run_as(self.session('old', 'w1:p1', 'none'))
        self.assertNotIn('process', json.loads(self.metadata.read_bytes()))
        self.held(self.session('fresh', 'w1:p2'), 'it records no process')
        own = self.session('old', 'w1:p1')
        self.assertEqual(self.run_as(own)['process'], json.loads(own['SOFTWARE_FACTORY_OWNER_PROCESS']))
        self.run_as(own, schedule.release)
        self.run_as(self.session('old', 'w1:p1', 'none'))
        self.run_as(own, schedule.release)
        self.assertFalse(self.metadata.parent.exists())

    def test_a_lock_of_another_run_or_shape_is_refused(self):
        owner = self.run_as(self.session('old', 'w1:p1'))
        self.end()
        fresh = self.session('fresh', 'w1:p2')
        for bad in (dict(owner, run='b' * 32), dict(owner, extra=1), dict(owner, process=dict(owner['process'], scope='x')), []):
            with self.subTest(bad=bad):
                self.metadata.write_text(json.dumps(bad))
                self.held(fresh, 'Existing owner.lock')

    def test_a_caller_whose_recorded_process_does_not_run_here_is_refused(self):
        gone = runtime.instance(self.child().pid)
        self.end()
        for process in (gone, dict(gone, pid='x')):
            self.run_as(self.session('old', 'w1:p1', process), violation='schedule_identity')
        self.assertFalse(self.metadata.exists())

    def test_its_own_session_asks_again_and_reopened_keeps_the_lock_from_a_fresh_one(self):
        first = self.session('old', 'w1:p1')
        owner = self.run_as(first)
        self.assertEqual(self.run_as(first), owner)
        self.end()
        for pane in ('w1:p1', 'w1:p4'):
            with self.subTest(pane=pane):
                reopened = self.session('old', pane)
                # Until Herdr shows the session in this pane, it is not adopted.
                self.observe()
                self.run_as(reopened, schedule.release, violation='schedule_owner')
                self.observe(agent(pane, 'old', 'owner', 'working', self.root))
                before = self.metadata.read_bytes()
                with patch.object(schedule, '_persist', side_effect=OSError('disk full')), self.assertRaises(OSError):
                    self.run_as(reopened)
                self.assertEqual(self.metadata.read_bytes(), before)
                self.assertFalse(list(self.directory.glob(schedule.STAGING + '*')))
                adopted = self.run_as(reopened)
                self.assertEqual((adopted['pane'], adopted['process']),
                                 (pane, json.loads(reopened['SOFTWARE_FACTORY_OWNER_PROCESS'])))
                self.assertEqual(json.loads(self.metadata.read_bytes()), adopted)
                self.held(self.session('fresh', 'w1:p2'), 'is still running')
                self.end(-2)
                self.end(-1)

    def test_an_interrupted_takeover_leaves_the_lock_free_and_the_original_kept(self):
        old = self.run_as(self.session('old', 'w1:p1'))
        self.end()
        fresh = self.session('fresh', 'w1:p2')
        with patch.object(schedule, '_publish_lock', side_effect=OSError('interrupted')), self.assertRaises(OSError):
            self.run_as(fresh)
        self.assertEqual((self.metadata.exists(), self.kept()), (False, [old]))
        self.assertEqual(self.run_as(fresh)['session_id'], 'fresh')

    def test_an_interrupted_release_leaves_the_lock_free(self):
        # A container killed here left an empty owner.lock, which no session could take or adopt.
        old = self.session('old', 'w1:p1')
        self.run_as(old)
        with patch.object(schedule.os, 'rmdir', side_effect=OSError('interrupted')), self.assertRaises(OSError):
            self.run_as(old, schedule.release)
        self.assertFalse(self.metadata.parent.exists())
        self.end()
        self.assertEqual(self.run_as(self.session('fresh', 'w1:p2'))['session_id'], 'fresh')

    @process_policy.real_processes('concurrency')
    def test_only_one_of_two_fresh_coordinators_takes_the_lock(self):
        # Real processes do not see this test's identity file, so this runs outside a container unless the test does.
        self.enterContext(patch.object(_herdr, 'IDENTITY', Path('/run/software-factory/identity')))
        self.run_as(self.session('old', 'w1:p1'))
        self.end()
        racers = [subprocess.Popen([FACTORY, '--root', self.root, 'schedule', 'acquire'], stdout=subprocess.PIPE, text=True,
                                   env={**os.environ, **self.session(name, pane)})
                  for name, pane in (('one', 'w1:p2'), ('two', 'w1:p3'))]
        reports = [json.loads(racer.communicate(timeout=20)[0]) for racer in racers]
        winner, = [report['data'] for report in reports if report['ok']]
        self.assertEqual(json.loads(self.metadata.read_bytes()), winner)
        self.assertEqual(len(self.kept()), 1)


if __name__ == '__main__':
    unittest.main()
