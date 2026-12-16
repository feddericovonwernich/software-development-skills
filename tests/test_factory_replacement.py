import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import factory_process
import test_factory_closure
from test_factory_handoff import digest, metadata
import test_factory_round


class ReplacementTest(unittest.TestCase):
    cli = test_factory_round.FactoryRoundTest.factory

    def setUp(self):
        f = self.fixture = test_factory_closure.FactoryClosureTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.root, self.ticket, self.original, self.report, self.outcome, _, transition = f.blocked_factory()
        transition('Blocked')
        handoff = f.factory(*f.block)
        self.index = metadata(self.original)['factory_run']
        self.saved = self.root / 'reconciliation.json'
        self.reconcile(self.original, handoff)
        self.manifest = self.root / 'schedule.json'
        self.schedule()
        self.body = self.root / 'scope.md'
        self.body.write_text('Resume baseline verification on the approved checkout.\n')
        self.next = self.original.with_name('ticket-dispatch-02.md')
        self.args = ('assignment', 'prepare-replacement', 'DEM-T-001', '--manifest', self.manifest,
                     '--reconciliation', self.saved, '--body', self.body, '--orchestrator', 'second')
        env = patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                         SOFTWARE_FACTORY_RUN_ID='run-2', SOFTWARE_FACTORY_TICKET_ID='', SOFTWARE_FACTORY_WORKER_NAME='',
                         HERDR_ENV='1', HERDR_PANE_ID='w1T:pA', HERDR_WORKSPACE_ID='w1T')
        env.start()
        self.addCleanup(env.stop)

    def reconcile(self, dispatch, handoff):
        proc = factory_process.run([test_factory_round.FACTORY, '--root', self.root, 'assignment', 'reconcile-ticket', self.index,
                               'run-2', 'DEM-T-001', '--attempt', str(handoff['attempt']),
                               '--dispatch-sha256', digest(dispatch), '--outcome-sha256', handoff['outcome_sha256']],
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.saved.write_bytes(proc.stdout)

    def schedule(self, **changes):
        item = dict(id='DEM-T-001', status='Blocked', queue=None, confirmed=True, planning_verified=True,
                    active=False, pi_authorized=False, dependencies=[], writes=[str(self.ticket)], effects=[])
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[{**item, **changes}], holds=[])))

    def test_publish_retry_reserve_and_replace_again(self):
        f = self.fixture
        self.cli(*self.args, status=1, violation='schedule_owner')
        self.cli('schedule', 'acquire')
        self.cli(*self.args[:-1], 'original', status=1, violation='dispatch_identity')
        prepared = self.cli(*self.args)
        fields = metadata(self.next)
        for key in ('factory_run', 'record', 'repository', 'branch', 'base', 'writer'):
            self.assertEqual(fields[key], metadata(self.original)[key])
        self.assertEqual(fields['resume_outcome_sha256'], digest(self.outcome))
        self.assertEqual((prepared['attempt'], prepared['assignment'], prepared['sha256']),
                         (2, 'second-02', digest(self.next)))
        self.assertEqual(self.cli('assignment', 'inspect-ticket', self.index, 'run-2', 'DEM-T-001',
                                  '--attempt', '2', '--launch'), prepared)
        inode = self.next.stat().st_ino
        self.assertEqual(self.cli(*self.args), prepared)
        self.assertEqual(inode, self.next.stat().st_ino)
        self.body.write_text('Changed instructions')
        self.cli(*self.args, status=1, violation='original_mismatch')
        self.assertEqual(digest(self.next), prepared['sha256'])
        self.assertEqual(metadata(f.delivery / 'ticket-run.md')['ownership'][-1]['owner'], 'original')
        f.factory('run', 'handover', f.record, '--attempt', '2', '--owner', 'second',
                  '--dispatch-sha256', prepared['sha256'], '--reserve')
        self.cli(*self.args, status=1, violation='launch_conflict')
        handoff = f.factory(*f.block[:4], '2', *f.block[5:])
        self.reconcile(self.next, handoff)
        third = self.cli(*self.args[:-1], 'third')
        self.assertEqual((third['attempt'], third['outcome']), (3, str(self.next.with_name('outcome-03.md'))))
        self.assertEqual(metadata(Path(third['dispatch']))['resume_outcome_sha256'], handoff['outcome_sha256'])

    def test_reject_drift_holds_and_uncertain_launch(self):
        self.cli('schedule', 'acquire')
        self.schedule(active=True)
        self.cli(*self.args, status=1, violation='capacity_exceeded')
        self.schedule()
        claim = Path(str(self.original) + '.launch.json')
        saved = json.loads(self.saved.read_bytes())
        for key in ('dispatch_sha256', 'outcome_sha256', 'assignment'):
            self.saved.write_text(json.dumps({**saved, 'data': {**saved['data'], key: '0' * 64}}))
            self.cli(*self.args, status=1)
        self.saved.write_text(json.dumps(saved))
        for path, change in ((claim, None), (claim, b'{}'), (claim, b'{'),
                             (claim, json.dumps(dict(json.loads(claim.read_bytes()), state='unknown')).encode()),
                             (self.outcome, self.outcome.read_bytes() + b'drift'),
                             (self.report, self.report.read_bytes() + b'drift'),
                             (self.body, b'---\nattempt: 3\n---\nManual draft')):
            with self.subTest(path=path):
                original = path.read_bytes()
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                self.cli(*self.args, status=1)
                path.write_bytes(original)
        for path in (Path(str(self.next) + '.launch.json'), self.next.with_name('outcome-02.md'),
                     self.next.with_name('ticket-dispatch-03.md.launch.json')):
            path.write_text('{}')
            self.cli(*self.args, status=1)
            path.unlink()
        self.assertFalse(self.next.exists())
        self.cli(*self.args)
        self.schedule(confirmed=False)
        self.cli(*self.args, status=1, violation='ticket_not_eligible')
