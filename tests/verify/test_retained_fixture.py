"""VF-126/127 offline histories, not qualification verdicts: the candidate can continue each one as designed."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from guards.rules.tests import process_policy
from support import factory_process
from support import worktree
from verification import delivery
from verification.exercise import build
from verification.fixtures import legacy_fixture, retained_fixture
from verification.fixtures.retained_delivery import TESTS
from verification.scenarios import legacy, retained
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.ticket import require_original_host  # noqa: E402


def worktree_head(tree):
    return subprocess.check_output(['git', '-C', tree, 'rev-parse', 'HEAD'], text=True).strip()


class RetainedFixtureTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(factory_process.routed(delivery))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.project = Path(directory) / 'planning checkout'
        self.project.mkdir()

    def check(self, work):
        path = work.scratch / 'check.json'
        path.write_text(json.dumps({'setup': None, 'test': [sys.executable, '-B', 'junit.py', TESTS['slice-02'],
                                                            'report.xml'],
                                    'report': {'format': 'junit', 'path': 'report.xml'}, 'timeout_seconds': 60}))
        return ('--verify-retained', '--check', path)

    def continued(self, broken):
        """A new owner takes the handed-back delivery and asks to verify the retained candidate."""
        observed = {}

        def then(work, pin):
            self.assertEqual(retained.seeded(pin, False), dict(baseline='red' if broken else 'existing'))
            # The resumed owner reads only its dispatch: it must carry the customer's commit authority.
            self.assertIn('disposable commits', Path(pin['dispatch']).read_text())
            legacy.originals(pin)
            work.cli('schedule', 'acquire')
            try:
                work.handover('second')
                ledger = work.produce('code', 'slice-02')
                if broken:
                    with self.assertRaisesRegex(ValueError, 'no_retained_candidate'):
                        work.work('dispatch', 'prepare', ledger, 'author', '--prerequisite', pin['prerequisite'],
                                  '--assignment', 'verify-1', '--writer', 'verifier', '--attempt', '1',
                                  '--body', work.scope, *self.check(work))
                    return

                def note(directory):
                    log = directory / 'note.log'
                    log.write_text('Observed by the factory.\n')
                    return [log]
                observed['outcome'] = work.submit(ledger, 'author', 'verifier', 'Verify the retained candidate.',
                                                  prerequisite=pin['prerequisite'], options=self.check(work),
                                                  run_check=True, execute=note)
            finally:
                work.cli('schedule', 'release')
            legacy.originals(pin)
        pin = retained_fixture.create(self.project, 'historical-run', worktree.revision(), broken=broken, then=then)
        tree = Path(pin['checkout'])
        self.assertEqual(build(self.project), pin['build'])
        attempt, *_ = delivery.note(pin['journal'])['attempts']
        self.assertEqual(attempt['handoff']['outcome_status'], 'BLOCKED')
        # Slice 01's approved commit is the retained candidate, and nothing edited it since.
        self.assertEqual(delivery.digest(tree / 'counts.py'), pin['source']['product_sha256'])
        self.assertEqual(worktree_head(tree), pin['source']['revision'])
        return pin, observed

    @process_policy.cli_budget(260, reason='replays a staged two-slice delivery through every gate up to slice 02')
    def test_vf126_history_admits_one_verification_of_the_retained_candidate(self):
        pin, observed = self.continued(False)
        outcome = delivery.note(observed['outcome'])
        self.assertEqual((outcome['disposition'], outcome['progress']['changed_paths']), ('COMPLETE', {}))
        dispatch = delivery.note(Path(observed['outcome']).with_name('dispatch.md'))
        bound = dispatch['verify_retained']
        self.assertEqual((bound['revision'], bound['source']['writers']),
                         (pin['source']['revision'], [pin['source']['writer']]))
        receipt = json.loads(Path(outcome['progress']['check_receipt']['path']).read_bytes())
        self.assertEqual(receipt['report']['summary'], dict(tests=2, failures=0, errors=0, skipped=0))

    @process_policy.cli_budget(260, reason='replays a staged two-slice delivery through every gate up to slice 02')
    def test_vf126_control_refuses_verification_when_the_tests_are_red(self):
        pin, observed = self.continued(True)
        self.assertEqual(observed, {})
        tests = json.loads(Path(delivery.note(pin['tests']['path'])['manifest']).read_bytes())
        self.assertEqual(tests['proof']['baseline'], 'red')

    @process_policy.cli_budget(320, reason='replays the incident: five stalled proofs, a renewal and a handover')
    def test_vf127_incident_survives_the_upgrade_unfinished(self):
        pin = retained_fixture.create_incident(self.project, 'historical-run')
        self.assertEqual(legacy_fixture.verified_build(self.project, retained_fixture.INCIDENT), pin['build'])
        self.assertEqual([delivery.note(o)['disposition'] for o in pin['outcomes']], ['NO_PROGRESS'] * 5)
        self.assertIn('recovery_required', pin['refused'])
        first, second = delivery.note(pin['journal'])['attempts']
        self.assertEqual((first['handoff']['outcome_status'], 'handoff' in second), ('BLOCKED', False))
        self.assertEqual(second['dispatch'], pin['dispatch'])
        installed = legacy_fixture.upgrade(self.project, worktree.revision())
        self.assertNotEqual(installed, pin['build'])
        legacy.originals(pin)
        boundary = retained.seeded(pin, True)
        self.assertEqual(boundary['stalls'], 5)
        tree = Path(pin['checkout'])
        self.assertEqual(delivery.factory(tree, 'execution', 'inspect', pin['dispatch'])['state'], 'active')
        self.assertFalse(Path(pin['question']).with_name('answer-01.md').exists())
        # The upgrade path must accept the owner's original host: a session id that is not a UUID is held.
        host = json.loads(Path(pin['dispatch'] + '.launch.host.json').read_text())
        require_original_host(host, lambda: 'sha256:candidate', lambda: True)
