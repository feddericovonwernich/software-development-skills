import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import factory_process
from guards.rules.tests import process_policy
import test_factory_round
import test_factory_run_layout as layout
from test_factory_cli import FACTORY
from test_factory_handoff import digest, metadata
from test_factory_vault import INTAKE, TICKET, ticket_project


class CoordinatorJournalTest(unittest.TestCase):
    git = layout.FactoryRunLayoutTest.git
    cli = test_factory_round.FactoryRoundTest.factory
    ticket = 'DEM-T-001'

    def setUp(self):
        layout.FactoryRunLayoutTest.setUp(self)
        self.root = self.planning
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                                     SOFTWARE_FACTORY_RUN_ID=layout.RUN, SOFTWARE_FACTORY_WORKER_NAME='',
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

    def start(self):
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
        return self.save(self.prepared, 'assignment', 'prepare-ticket', 'demo', self.ticket,
                         '--manifest', self.manifest, '--body', self.body, '--writer', 'factory',
                         '--orchestrator', 'original', '--branch', 'delivery', '--base', 'HEAD')

    def test_owner_scope_and_prior_index(self):
        legacy = self.factory.read_bytes()
        self.cli(*self.init, status=1, violation='schedule_owner')
        self.cli('schedule', 'acquire')
        self.cli(*self.init, status=1)
        self.assertEqual(self.factory.read_bytes(), legacy)
        self.factory.unlink()
        with patch.dict(os.environ, HERDR_PANE_ID='w1:p2'):
            self.cli(*self.init, status=1, violation='schedule_owner')
        narrative = self.body.read_text()
        for invalid in ('  ', '---\nrun: other\n---\nInjected'):
            self.body.write_text(invalid)
            self.cli(*self.init, status=1, violation='invalid_body')
        self.body.write_text(narrative)
        self.assertEqual(self.cli(*self.init)['factory_run'], str(self.factory))
        original = self.factory.read_bytes()
        self.cli(*self.init)
        self.body.write_text('Different authority')
        self.cli(*self.init, status=1, violation='journal_conflict')
        self.assertEqual(self.factory.read_bytes(), original)
        self.assertTrue(original.endswith(narrative.encode()))

    @process_policy.real_processes('crash-injection')
    def test_interrupted_init_retries_without_adopting_other_files(self):
        self.factory.unlink()
        self.cli('schedule', 'acquire')
        unrelated = self.factory.with_name('tmpabcdefgh')
        unrelated.write_bytes(b'')
        self.cli(*self.init, status=1, violation='journal_conflict')
        self.assertEqual(unrelated.read_bytes(), b'')
        unrelated.unlink()
        interrupt = """
import os, runpy, sys
stage = sys.argv.pop(1)
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
original_open, original_link = os.open, os.link
def create(path, flags, *args, **kwargs):
    fd = original_open(path, flags, *args, **kwargs)
    if stage == 'create' and (flags & os.O_TMPFILE == os.O_TMPFILE or flags & os.O_CREAT):
        os._exit(77)
    return fd
def link(*args, **kwargs):
    original_link(*args, **kwargs)
    os._exit(78)
os.open, os.link = create, link
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        for stage, code in [('create', 77), ('link', 78)]:
            proc = subprocess.run([sys.executable, '-c', interrupt, stage, FACTORY, '--root', self.root, *self.init],
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
            self.assertEqual(self.factory.exists(), stage == 'link')
            self.cli(*self.init)
            self.assertEqual(self.factory.stat().st_nlink, 1)
            self.assertEqual(metadata(self.factory)['attempts'], [])
            if stage == 'create':
                self.factory.unlink()
        os.link(self.factory, unrelated)
        self.cli(*self.init, status=1, violation='invalid_journal')
        self.assertTrue(unrelated.samefile(self.factory))

    def launch(self, attempt, **kwargs):
        return self.cli('assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket,
                        '--attempt', str(attempt), '--launch', **kwargs)

    def test_pin_is_prelaunch_only_and_cannot_be_rebased(self):
        prepared = self.start()
        dispatch = Path(prepared['dispatch'])
        self.launch(1, status=1, violation='journal_conflict')
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'init', layout.RUN, self.ticket, '--factory-run', self.factory, '--owner', 'original',
                     status=1, violation='journal_conflict')
        self.assertFalse(Path(prepared['record']).exists())
        claim = Path(str(dispatch) + '.launch.json')
        claim.write_text('{}')
        self.cli(*self.pin, status=1, violation='launch_conflict')
        claim.unlink()
        original = dispatch.read_bytes()
        dispatch.write_bytes(original + b'drift')
        self.cli(*self.pin, status=1, violation='dispatch_digest')
        dispatch.write_bytes(original)
        pin = self.cli(*self.pin)
        self.assertEqual(pin['dispatch_sha256'], digest(dispatch))
        self.assertEqual(self.launch(1), prepared)
        self.assertEqual(self.cli(*self.pin), pin)
        journal = self.factory.read_bytes()
        dispatch.write_bytes(original + b'new instructions')
        self.launch(1, status=1, violation='dispatch_digest')
        self.save(self.prepared, 'assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1')
        self.cli(*self.pin, status=1, violation='journal_conflict')
        self.assertEqual(self.factory.read_bytes(), journal)

    def test_replace_preflight_block_without_relabeling_ready(self):
        self.replace_blocked(preflight=True)

    def test_inspect_accept_reconcile_and_replace(self):
        self.replace_blocked(preflight=False)

    def replace_blocked(self, *, preflight):
        from test_factory_continuity import StructuredHerdr, agent, bind
        StructuredHerdr.install_snapshot(self)
        StructuredHerdr.observe(self, agent('w2:p1', 'ticket-session', 'original', 'done', self.worktree))
        prepared = self.start()
        pin = self.cli(*self.pin)
        record = Path(pin['record'])
        claim = Path(pin['dispatch'] + '.launch.json')
        claim.write_text(json.dumps(dict(dispatch=pin['dispatch'], record=str(record), name='original',
                                         outcome=pin['outcome'], dispatch_sha256=prepared['sha256'])))
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'init', layout.RUN, self.ticket, '--factory-run', self.factory, '--owner', 'original')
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
            with patch.object(self, 'root', self.worktree):
                retry = self.cli('assignment', 'block-ticket', record, '--attempt', '1', '--body', self.body)
            self.assertEqual(retry, handoff)
        before = self.factory.read_bytes()
        inspected = self.save(self.inspection, *self.inspect)
        self.assertEqual(inspected['body'], self.body.read_text())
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
                             '--manifest', self.manifest, '--orchestrator', 'second', '--body', self.body)
        if preflight:
            dispatch = Path(prepared['dispatch'])
            original = dispatch.read_bytes()
            dispatch.write_bytes(b''.join(line for line in original.splitlines(keepends=True)
                                          if not line.startswith(b'resume_outcome_sha256:')))
            self.cli('assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '2',
                     status=1, violation='invalid_resume')
            dispatch.write_bytes(original)
        self.launch(2, status=1, violation='journal_conflict')
        transfer = ('run', 'handover', record, '--attempt', '2', '--owner', 'second',
                    '--dispatch-sha256', prepared['sha256'], '--reserve')
        with patch.object(self, 'root', self.worktree):
            brief = self.root / '.sdlc/orchestrations' / layout.RUN / 'ticket-run.md'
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
            self.assertEqual(self.cli(*transfer)['owner'], 'second')
        self.assertEqual(metadata(self.factory)['attempts'], [dict(pin, handoff=retained), replacement])
        self.cli(*self.reconcile, status=1, violation='journal_conflict')
