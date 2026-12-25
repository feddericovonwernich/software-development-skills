"""A coordinator journal over a ticket run."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from support import factory_process
from support import rounds
from support import run_layout as layout
from support.cli import FACTORY
from support.handoff import digest, metadata
from support.permission_ledger import record_grant
from support.vault import INTAKE, TICKET, ticket_project


class JournalFixture(unittest.TestCase):
    git = layout.RunLayoutFixture.git

    cli = rounds.RoundFixture.factory

    ticket = 'DEM-T-001'

    def setUp(self):
        layout.RunLayoutFixture.setUp(self)
        self.root = self.planning
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                                     SOFTWARE_FACTORY_RUN_ID=self.run_id, SOFTWARE_FACTORY_WORKER_NAME='',
                                     SOFTWARE_FACTORY_TICKET_ID='', HERDR_ENV='1',
                                     HERDR_PANE_ID='w1:p1', HERDR_WORKSPACE_ID='w1'))
        self.body = self.root / 'scope.md'
        self.body.write_text('Verify summary counts against the approved baseline. No push or deployment.\n')
        self.init = ('journal', 'init', '--body', self.body)
        self.prepared = self.root / 'prepared.json'
        self.inspection = self.root / 'inspection.json'
        self.pin = ('journal', 'pin', self.prepared)
        self.inspect = ('journal', 'inspect', self.ticket, '--attempt', '1')
        self.accept = ('journal', 'accept', self.inspection, '--accept')
        self.reconcile = ('journal', 'reconcile', self.ticket, '--attempt', '1')

    def save(self, destination, *args):
        proc = factory_process.run([FACTORY, '--root', self.root, *args], capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        destination.write_bytes(proc.stdout)
        return json.loads(proc.stdout)['data']

    def plan(self):
        """An acquired schedule and a committed Ready ticket, selected and with its permission to start."""
        self.factory.unlink()  # The layout fixture supplies a legacy index.
        self.cli('schedule', 'acquire')
        self.cli(*self.init)
        folder = ticket_project(self.root)
        (folder / 'intakes').mkdir()
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
        (folder / 'tickets/DEM-T-001-run-summary.md').write_text(TICKET + '\n## Notes\nMissing baseline\n')
        self.git('add', 'obsidian-vault')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'plan')
        self.manifest = self.root / 'selection.json'
        self.item = dict(id=self.ticket, active=False, pi_authorized=False, dependencies=[], writes=[], effects=[])
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[dict(self.item, project='demo')], holds=[])))
        record_grant(self.root, self.run_id, [self.ticket], 'next-ticket')

    def first_dispatch(self, *options, branch='delivery'):
        return ('assignment', 'prepare-ticket', 'demo', self.ticket, '--manifest', self.manifest, '--body', self.body,
                '--branch', branch, '--base', getattr(self, 'base_ref', 'HEAD'), *options)

    def start(self):
        self.plan()
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.orchestrator = prepared['orchestrator']  # The factory names the ticket's owner (ADR-044).
        return prepared

    def launch(self, attempt, **kwargs):
        return self.cli('assignment', 'inspect-ticket', self.factory, self.run_id, self.ticket,
                        '--attempt', str(attempt), '--launch', **kwargs)

    def replace_blocked(self, *, preflight):
        from support.continuity import StructuredHerdr, agent, bind
        StructuredHerdr.install_snapshot(self)
        StructuredHerdr.observe(self, agent('w2:p1', 'ticket-session', 'original', 'done', self.worktree))
        prepared = self.start()
        pin = self.cli(*self.pin)
        record = Path(pin['record'])
        claim = Path(pin['dispatch'] + '.launch.json')
        claim.write_text(json.dumps(dict(dispatch=pin['dispatch'], record=str(record), name=self.orchestrator,
                                         outcome=pin['outcome'], dispatch_sha256=prepared['sha256'])))
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'init', self.run_id, self.ticket, '--factory-run', self.factory, '--owner', self.orchestrator)
            self.cli('run', 'route', record, '--mode', 'light', '--predecessor', 'present',
                     '--replay-required', '--reason', 'Replay owner')
        for target in (() if preflight else ('In Progress', 'Blocked')):
            self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--reason', 'Missing baseline',
                     '--to', target, *(['--preflight'] if target == 'In Progress' else []))
        with patch.object(self, 'root', self.worktree):
            handoff = self.cli('assignment', 'block-ticket', record, '--attempt', '1', '--body', self.body)
        if preflight:
            ticket = self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
            current = ticket.read_bytes()
            ticket.write_bytes(current + b'changed scope\n')
            Path(pin['outcome']).unlink()
            # A replay finishes only on the Ready ticket its report binds (ADR-036): restore it first.
            with patch.object(self, 'root', self.worktree):
                self.cli('assignment', 'block-ticket', record, '--attempt', '1', '--body', self.body,
                         status=1, violation='blocked_status')
            self.assertFalse(Path(pin['outcome']).exists())
            ticket.write_bytes(current)
            with patch.object(self, 'root', self.worktree):
                retry = self.cli('assignment', 'block-ticket', record, '--attempt', '1', '--body', self.body)
            self.assertEqual(retry, handoff)
            ticket.write_bytes(current + b'changed scope\n')  # Changed after publication: resumption waits too.
        before = self.factory.read_bytes()
        inspected = self.save(self.inspection, *self.inspect)
        self.assertEqual(inspected['body'], self.body.read_text())
        if not preflight:  # What an acceptance refuses is the same after a preflight.
            self.cli(*self.accept[:-1], status=2, violation='usage')
            self.cli(*self.reconcile, status=1)
            with patch.dict(os.environ, HERDR_PANE_ID='w1:p2'):
                self.cli(*self.accept, status=1, violation='schedule_owner')
            for path in (Path(pin['dispatch']), Path(pin['outcome']), Path(handoff['report']), claim, record):
                original = path.read_bytes()
                path.write_bytes(original + b' ')
                self.cli(*self.accept, status=1)
                path.write_bytes(original)
            self.assertEqual(self.factory.read_bytes(), before)
        accepted = self.cli(*self.accept)
        self.assertEqual(accepted['outcome_sha256'], digest(Path(pin['outcome'])))
        self.assertEqual(self.cli(*self.accept), accepted)
        retained = metadata(self.factory)['attempts'][0]['handoff']
        self.assertEqual(retained['report_sha256'], digest(Path(handoff['report'])))
        self.assertEqual(retained['ticket_run'], inspected['ticket_run'])
        if not preflight:
            journal = self.factory.read_bytes()
            self.inspection.write_text(json.dumps(dict(ok=True, violations=[], data=dict(inspected, body='conflict'))))
            self.cli(*self.accept, status=1, violation='journal_conflict')
            for key, code in (('dispatch_sha256', 'dispatch_digest'), ('outcome_sha256', 'outcome_digest')):
                self.factory.write_bytes(journal.replace(accepted[key].encode(), b'a' * 64))
                self.cli(*self.inspect, status=1, violation=code)
            self.factory.write_bytes(journal)
        saved = self.root / 'reconciled.json'
        self.assertEqual(self.save(saved, *self.reconcile), accepted)
        item = dict(self.item, status='Ready' if preflight else 'Blocked', queue=None, confirmed=True, planning_verified=True)
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        if preflight:
            self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, '--resume-journal', self.ticket,
                     status=1, violation='invalid_resume')
            ticket.write_bytes(current)
        selection = self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, '--resume-journal', self.ticket)
        self.assertEqual(selection['resumed'][self.ticket]['sha256'], pin['dispatch_sha256'])
        prepared = self.save(self.prepared, 'assignment', 'prepare-replacement', self.ticket, '--reconciliation', saved,
                             '--manifest', self.manifest, '--body', self.body)
        if preflight:
            dispatch = Path(prepared['dispatch'])
            original = dispatch.read_bytes()
            dispatch.write_bytes(b''.join(line for line in original.splitlines(keepends=True)
                                          if not line.startswith(b'resume_outcome_sha256:')))
            self.cli('assignment', 'inspect-ticket', self.factory, self.run_id, self.ticket, '--attempt', '2',
                     status=1, violation='invalid_resume')
            dispatch.write_bytes(original)
        self.launch(2, status=1, violation='journal_conflict')
        transfer = ('run', 'handover', record, '--attempt', '2', '--owner', prepared['orchestrator'],
                    '--dispatch-sha256', prepared['sha256'], '--reserve')
        with patch.object(self, 'root', self.worktree):
            brief = self.root / '.sdlc/orchestrations' / self.run_id / 'ticket-run.md'
            before = brief.read_bytes()
            self.cli(*transfer, status=1, violation='journal_conflict')
            self.assertEqual(brief.read_bytes(), before)
            self.assertFalse(Path(prepared['dispatch'] + '.launch.json').exists())
        replacement = self.cli(*self.pin)
        self.assertEqual(self.cli(*self.pin), replacement)
        self.assertEqual(replacement['attempt'], 2)
        self.assertEqual(self.launch(2), prepared)
        dispatch = Path(replacement['dispatch'])
        original = dispatch.read_bytes()
        dispatch.write_bytes(original + b'new instructions')
        self.launch(2, status=1, violation='dispatch_digest')
        dispatch.write_bytes(original)
        with patch.object(self, 'root', self.worktree):
            self.assertEqual(self.cli(*transfer)['owner'], prepared['orchestrator'])
        self.assertEqual(metadata(self.factory)['attempts'], [dict(pin, handoff=retained), replacement])
        self.cli(*self.reconcile, status=1, violation='journal_conflict')
