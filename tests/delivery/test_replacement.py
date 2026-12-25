import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from support import closure
from support import factory_process
from support import rounds
from support.handoff import digest, metadata


class ReplacementTest(unittest.TestCase):
    cli = rounds.RoundFixture.factory

    def setUp(self):
        f = self.fixture = closure.ClosureFixture()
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
                     '--reconciliation', self.saved, '--body', self.body)
        env = patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                         SOFTWARE_FACTORY_RUN_ID='run-2', SOFTWARE_FACTORY_TICKET_ID='', SOFTWARE_FACTORY_WORKER_NAME='',
                         HERDR_ENV='1', HERDR_PANE_ID='w1T:pA', HERDR_WORKSPACE_ID='w1T')
        env.start()
        self.addCleanup(env.stop)

    def reconcile(self, dispatch, handoff):
        proc = factory_process.run([rounds.FACTORY, '--root', self.root, 'assignment', 'reconcile-ticket', self.index,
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
        prepared = self.cli(*self.args)
        fields = metadata(self.next)
        for key in ('factory_run', 'record', 'repository', 'branch', 'base', 'writer'):
            self.assertEqual(fields[key], metadata(self.original)[key])
        self.assertEqual(fields['resume_outcome_sha256'], digest(self.outcome))
        # ADR-044: the factory names the replacement owner, a new session the replaced one never was.
        self.assertEqual((prepared['attempt'], prepared['orchestrator'], prepared['assignment'], prepared['sha256']),
                         (2, 'dem-t-001-owner-2', 'dem-t-001-owner-2', digest(self.next)))
        self.assertNotEqual(prepared['orchestrator'], metadata(self.original)['orchestrator'])
        self.assertEqual(self.cli('assignment', 'inspect-ticket', self.index, 'run-2', 'DEM-T-001',
                                  '--attempt', '2', '--launch'), prepared)
        inode = self.next.stat().st_ino
        self.assertEqual(self.cli(*self.args), prepared)
        self.assertEqual(inode, self.next.stat().st_ino)
        self.body.write_text('Changed instructions')
        self.cli(*self.args, status=1, violation='original_mismatch')
        self.assertEqual(digest(self.next), prepared['sha256'])
        self.assertEqual(metadata(f.delivery / 'ticket-run.md')['ownership'][-1]['owner'], 'original')
        f.factory('run', 'handover', f.record, '--attempt', '2', '--owner', prepared['orchestrator'],
                  '--dispatch-sha256', prepared['sha256'], '--reserve')
        self.cli(*self.args, status=1, violation='launch_conflict')
        handoff = f.factory(*f.block[:4], '2', *f.block[5:])
        self.reconcile(self.next, handoff)
        third = self.cli(*self.args)
        self.assertEqual((third['attempt'], third['orchestrator'], third['outcome']),
                         (3, 'dem-t-001-owner-3', str(self.next.with_name('outcome-03.md'))))
        self.assertEqual(metadata(Path(third['dispatch']))['resume_outcome_sha256'], handoff['outcome_sha256'])

    def test_a_replacement_skips_the_owner_an_earlier_release_named(self):
        # A record an earlier release wrote keeps the owner its coordinator chose (ADR-044). One that gave the
        # replaced owner the name the factory now gives the next attempt makes the replacement skip it, so the
        # delivery still hands over.
        f = self.fixture
        self.cli('schedule', 'acquire')
        prepared = self.cli(*self.args)
        chosen = 'dem-t-001-owner-3'
        self.next.chmod(0o600)
        self.next.write_bytes(self.next.read_bytes().replace(
            f"orchestrator: {prepared['orchestrator']}\n".encode(), f'orchestrator: {chosen}\n'.encode()))
        self.assertEqual(metadata(self.next)['orchestrator'], chosen)
        replay = self.cli(*self.args)
        self.assertEqual((replay['orchestrator'], replay['assignment']), (chosen, prepared['assignment']))
        f.factory('run', 'handover', f.record, '--attempt', '2', '--owner', chosen,
                  '--dispatch-sha256', digest(self.next), '--reserve')
        self.reconcile(self.next, f.factory(*f.block[:4], '2', *f.block[5:]))
        third = self.cli(*self.args)
        self.assertEqual((third['attempt'], third['orchestrator']), (3, 'dem-t-001-owner-3-2'))
        self.assertEqual(metadata(Path(third['dispatch']))['assignment'], third['orchestrator'])
        self.assertEqual(self.cli(*self.args)['sha256'], third['sha256'])  # Replayed under the names it published.
        f.factory('run', 'handover', f.record, '--attempt', '3', '--owner', third['orchestrator'],
                  '--dispatch-sha256', third['sha256'], '--reserve')

    def test_a_replacement_skips_the_factory_writer_an_earlier_release_named(self):
        # An owner never writes its own dispatch: one whose factory writer an earlier release gave the next owner's name
        # makes the replacement skip that name too, and the delivery still hands over (ADR-044).
        f = self.fixture
        self.cli('schedule', 'acquire')
        prepared = self.cli(*self.args)
        writer = metadata(self.next)['writer']
        self.next.chmod(0o600)
        self.next.write_bytes(self.next.read_bytes().replace(f'writer: {writer}\n'.encode(), b'writer: dem-t-001-owner-3\n'))
        f.factory('run', 'handover', f.record, '--attempt', '2', '--owner', prepared['orchestrator'],
                  '--dispatch-sha256', digest(self.next), '--reserve')
        self.reconcile(self.next, f.factory(*f.block[:4], '2', *f.block[5:]))
        third = self.cli(*self.args)
        self.assertEqual((third['orchestrator'], metadata(Path(third['dispatch']))['writer']),
                         ('dem-t-001-owner-3-2', 'dem-t-001-owner-3'))
        f.factory('run', 'handover', f.record, '--attempt', '3', '--owner', third['orchestrator'],
                  '--dispatch-sha256', third['sha256'], '--reserve')

    def test_reject_drift_holds_and_uncertain_launch(self):
        self.cli('schedule', 'acquire')
        self.schedule(active=True)
        self.cli(*self.args, status=1, violation='capacity_exceeded')
        self.schedule()
        claim = Path(str(self.original) + '.launch.json')
        duplicate = self.original.with_name('ticket-dispatch-01.md')
        duplicate.write_bytes(self.original.read_bytes())
        self.cli(*self.args, status=1, violation='dispatch_invalid')
        duplicate.unlink()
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
        original = self.ticket.read_text()
        self.ticket.write_text(original.replace('[x]', '[ ]'))
        self.cli('assignment', 'inspect-ticket', self.index, 'run-2', 'DEM-T-001', '--attempt', '2',
                 status=1, violation='invalid_resume')
        self.ticket.write_text(original)
        self.schedule(confirmed=False)
        self.cli(*self.args, status=1, violation='ticket_not_eligible')
