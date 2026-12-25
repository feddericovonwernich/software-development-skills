import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support import journal
from support import run_layout as layout
from support.permission_ledger import record_confirmation, record_grant
from support.handoff import metadata
from support.vault import INTAKE, TICKET, ticket_project
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _durable, _restart, recovery
from factorylib.core import Failure


class RecoveryTest(unittest.TestCase):
    git = journal.JournalFixture.git
    cli = journal.JournalFixture.cli
    ticket = journal.JournalFixture.ticket
    save = journal.JournalFixture.save

    def setUp(self):
        journal.JournalFixture.setUp(self)
        self.factory.unlink()
        self.cli('schedule', 'acquire')
        self.cli(*self.init)
        folder = ticket_project(self.root)
        (folder / 'intakes').mkdir()
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
        self.note = folder / 'tickets/DEM-T-001-run-summary.md'
        self.note.write_text(TICKET)
        self.git('add', 'obsidian-vault')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'plan')
        self.manifest = self.root / 'manifest.json'
        item = dict(id=self.ticket, project='demo', active=False, pi_authorized=False, dependencies=[], writes=[], effects=[])
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        self.check = ('schedule', 'check', self.manifest, '--ticket', self.ticket)
        self.prepare = ('assignment', 'prepare-ticket', 'demo', self.ticket, '--manifest', self.manifest,
                        '--body', self.body, '--branch', 'next-delivery', '--base', 'shared')
        self.git('branch', 'shared')
        self.old = self.base / 'temporary plan'
        self.git('worktree', 'add', '-q', '--detach', self.old)
        brief = self.old / layout.RUNS / 'lost/factory/factory-run.md'
        brief.parent.mkdir(parents=True)
        brief.write_text('# Factory run\nLayout: round-first-v1\n')
        record_confirmation(self.root, [self.ticket])  # For the lost run only: the owner takes it back.
        with patch.object(self, 'root', self.worktree), patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='lost'):
            self.cli('run', 'init', 'lost', self.ticket, '--factory-run', brief, '--owner', 'old-owner')
        self.cli('intake', 'withdraw', 'demo', 'DEM-R-001', '--reason', 'That run was lost')
        self.candidate = self.worktree / 'candidate.py'
        self.candidate.write_text('print(42)\n')
        self.old.rename(self.base / 'quarantine')
        self.source = (self.ticket, '--run', 'lost', '--worktree', self.worktree)
        self.status = ('recovery', 'status', self.ticket)
        self.decide = (self.ticket, '--run', 'lost', '--authorized-by', 'owner', '--reason', 'Confirmed local fixture only')
        self.clear = ('--writers-inactive', '--effects-cleared')

    def preserve(self):
        held = self.cli('recovery', 'hold', *self.source)
        self.assertEqual(held, self.cli('recovery', 'hold', *self.source))
        saved = self.cli('recovery', 'preserve', *self.source)
        self.assertEqual(saved, self.cli('recovery', 'preserve', *self.source))
        self.decide += ('--snapshot', saved['snapshot'])
        return saved

    def test_successor_revalidates_without_inheriting_authority(self):
        original = self.note.read_bytes()
        self.assertEqual(self.cli('recovery', 'inspect', *self.source)['source']['run'], 'lost')
        self.assertEqual(self.cli(*self.status)['state'], 'unregistered')
        saved = self.preserve()
        self.cli(*self.check, status=1, violation='ticket_not_eligible')
        self.cli(*self.prepare, status=1, violation='ticket_not_eligible')
        self.cli('ticket', 'transition', 'demo', self.ticket, '--to', 'In Progress', '--preflight',
                 '--authorize', '--reason', 'start', status=1, violation='recovery_hold')
        self.cli('run', 'init', 'bypass', self.ticket, status=1, violation='recovery_hold')
        self.cli('recovery', 'adopt', *self.decide, status=1, violation='invalid_recovery')
        self.cli('recovery', 'retire', *self.decide, status=1, violation='authorization_required')
        self.cli('recovery', 'retire', *self.decide[:-1], '0' * 64, *self.clear, status=1, violation='invalid_recovery')
        retired = self.cli('recovery', 'retire', *self.decide, *self.clear)
        self.assertEqual(retired, self.cli('recovery', 'retire', *self.decide, *self.clear))
        self.cli(*self.check, status=1, violation='ticket_not_eligible')
        self.note.unlink()
        self.cli('recovery', 'adopt', *self.decide, status=1, violation='invalid_ticket')
        self.note.write_bytes(original)
        for branch in ('master', 'main'):
            self.git('branch', '-M', branch)
            self.git('tag', branch)
            self.cli('recovery', 'adopt', *self.decide, status=1, violation='base_branch')
        self.git('switch', '-qc', 'csv-recovery-plan')
        adopted = self.cli('recovery', 'adopt', *self.decide)
        self.assertEqual(adopted['previous'], retired['digest'])
        repair = ('ticket', 'reconcile-blocked', 'demo', self.ticket, '--authorize', '--reason', 'Repair')
        self.git('switch', '-q', 'main')
        self.cli(*repair, status=1, violation='base_branch')
        self.cli('ticket', 'transition', 'demo', self.ticket, '--to', 'In Progress', '--preflight',
                 '--authorize', '--reason', 'start', status=1, violation='base_branch')
        self.git('switch', '-q', 'csv-recovery-plan')
        self.assertEqual(self.note.read_bytes(), original)
        self.assertEqual(Path(saved['archive'], 'candidate/candidate.py').read_bytes(), self.candidate.read_bytes())
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='competing'):
            self.cli(*self.check, status=1, violation='ticket_not_eligible')
        self.cli(*self.prepare, status=1, violation='confirmation_required')  # The owner adopted it, and still confirms its scope.
        record_confirmation(self.root, [self.ticket])
        prepared = self.save(self.prepared, *self.prepare)
        self.assertEqual(metadata(Path(prepared['dispatch']))['recovery'], adopted['digest'])
        self.cli(*self.pin)
        launch = ('assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1', '--launch')
        self.cli(*launch, '--worktree', self.worktree, status=1, violation='recovery_hold')
        self.cli(*launch)
        self.candidate.write_text('changed after adoption')
        self.cli(*launch, status=1)
        successor = self.base / 'new delivery'
        self.git('worktree', 'add', '-qb', 'next-delivery', successor)
        dispatch = Path(prepared['dispatch'])
        first = dispatch.read_bytes()
        dispatch.write_bytes(first.replace(b'attempt: 1', b'attempt: 2'))
        with self.assertRaises(Failure) as refused:
            recovery.check_start(self.root, self.ticket, layout.RUN, successor, self.factory)
        self.assertEqual(refused.exception.code, 'invalid_recovery')
        dispatch.write_bytes(first)
        with patch.object(self, 'root', successor):
            self.cli('run', 'init', layout.RUN, self.ticket, '--factory-run', self.factory,
                     '--owner', prepared['orchestrator'], status=1, violation='recovery_drift')
        self.assertFalse(Path(prepared['record']).exists())
        self.candidate.write_text('print(42)\n')
        project = self.note.parents[1] / 'project.md'
        project.write_text(project.read_text() + '\nRevised constraints\n')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'change', '--', project)
        self.cli(*launch, status=1, violation='invalid_recovery')
        renewed = self.cli('recovery', 'reauthorize', *self.decide, '--previous', adopted['digest'])
        self.assertNotEqual(renewed['planning']['project'], adopted['planning']['project'])
        self.assertEqual(renewed['adoption'], adopted['digest'])
        self.cli(*launch)
        reserve = ('assignment', 'reserve-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1', '--digest')
        self.cli(*reserve, '0' * 64, status=1, violation='dispatch_digest')
        self.cli(*reserve, prepared['sha256'], status=1, violation='branch_exists')  # Its worktree is made by the launch (ADR-047).
        self.git('worktree', 'remove', '--force', successor)
        self.git('branch', '-qD', 'next-delivery')
        self.cli(*reserve, prepared['sha256'])
        self.cli(*reserve, prepared['sha256'], status=1, violation='launch_conflict')
        self.cli('recovery', 'reauthorize', *self.decide, '--previous', renewed['digest'],
                 status=1, violation='launch_conflict')
        # Even before a valid pin exists the successor's locator must be checked.
        Path(prepared['record']).mkdir()
        self.cli(*repair, status=1, violation='invalid_layout')

    def test_a_retired_orphan_whose_note_moved_on_starts_over_and_is_then_adopted(self):
        ready = self.note.read_bytes()
        commit = ('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qam', 'Note')
        self.git('switch', '-qc', 'csv-recovery-plan')
        self.note.write_bytes(ready.replace(b'status: Ready', b'status: In Progress'))
        self.git(*commit)
        restart = ('ticket', 'restart', 'demo', self.ticket, '--authorized-by', 'owner', '--reason', 'Its planning is gone')
        self.preserve()
        self.cli(*restart, *self.clear, status=1, violation='recovery_hold')  # Not retired yet.
        self.cli('recovery', 'retire', *self.decide, *self.clear)
        self.cli('recovery', 'adopt', *self.decide, status=1)
        started = self.save(self.prepared, *restart)
        self.assertIn('factory recovery adopt', ' '.join(json.loads(self.prepared.read_bytes())['judgment_required']))
        self.assertEqual(self.note.read_bytes(), ready)
        self.git(*commit)
        self.cli(*self.check, status=1, violation='ticket_not_eligible')  # Held until it is adopted.
        self.git('switch', '-qc', 'older', 'shared')  # Ready too, and not what was started over.
        self.cli('recovery', 'adopt', *self.decide, status=1, violation='recovery_hold')
        self.git('switch', '-q', 'csv-recovery-plan')
        managed = self.factory.read_bytes()
        self.factory.write_text('# Factory run\n')
        self.cli('recovery', 'adopt', *self.decide, status=1, violation='recovery_hold')  # While a new run can still do it.
        self.factory.write_bytes(managed)
        adopted = self.cli('recovery', 'adopt', *self.decide)
        self.assertEqual(self.cli(*restart), started)  # The same decision, until its first dispatch.
        # Its planning was merged by squash: nothing here has the commit of the decision, so this run's owner decides again.
        self.git('switch', '-q', '--orphan', 'squashed')
        self.git('checkout', '-q', 'csv-recovery-plan', '--', '.')
        self.git(*commit)
        self.git('branch', '-qM', 'csv-recovery-plan')  # The same name and the same notes.
        self.cli(*self.check, status=1, violation='ticket_not_eligible')
        self.cli('recovery', 'reauthorize', *self.decide, '--previous', adopted['digest'], status=1, violation='recovery_hold')
        orphan = recovery.current(self.root, self.ticket)
        for successor, allowed in ((orphan['successor'], True), ('competing', False)):
            with self.subTest(successor=successor), patch.object(recovery, 'current', return_value=dict(orphan, successor=successor)), \
                    patch.object(_restart, '_append', side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt if allowed else Failure):
                _restart.restart(SimpleNamespace(root=self.root, slug='demo', id=self.ticket, authorized_by='owner', reason='x',
                                                 writers_inactive=False, effects_cleared=False))
        started = self.cli(*restart)
        record_confirmation(self.root, [self.ticket])
        prepared = self.save(self.prepared, *self.prepare)
        self.cli(*restart, status=1, violation='recovery_hold')
        fields = metadata(Path(prepared['dispatch']))
        self.assertEqual((fields['recovery'], fields['restart']), (adopted['digest'], started['restart']))
        self.assertEqual(self.save(self.prepared, *self.prepare), prepared)
        self.cli(*self.pin)
        launch = ('assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1', '--launch')
        self.cli(*launch, status=1, violation='invalid_recovery')  # The adoption was for the decision before.
        Path(prepared['dispatch']).with_name('tmpabc').write_text('An earlier publication was cut')
        self.cli('recovery', 'reauthorize', *self.decide, '--previous', adopted['digest'])
        self.cli(*launch)

    def test_authorized_refresh_keeps_old_snapshot_and_needs_new_decision(self):
        old = self.preserve()
        self.candidate.write_text('final edit\n')
        refresh = ('recovery', 'refresh', *self.source, '--authorized-by', 'owner', '--reason', 'Reconciled late edit',
                   '--previous')
        self.cli(*refresh, '0' * 64, status=1, violation='invalid_recovery')
        held = self.cli(*refresh, old['digest'])
        self.assertEqual(held, self.cli(*refresh, old['digest']))
        self.assertEqual(held['state'], 'held')
        saved = self.cli('recovery', 'preserve', *self.source)
        self.assertNotEqual(saved['snapshot'], old['snapshot'])
        self.assertEqual(Path(old['archive'], 'candidate/candidate.py').read_text(), 'print(42)\n')
        self.cli('recovery', 'retire', *self.decide, *self.clear, status=1, violation='invalid_recovery')
        self.cli(*self.check, status=1, violation='ticket_not_eligible')

    def test_live_process_vetoes_inactivity_attestation(self):
        self.preserve()
        with subprocess.Popen([sys.executable, '-c', 'input()'], cwd=self.worktree, stdin=subprocess.PIPE) as active:
            try:
                self.cli('recovery', 'retire', *self.decide, *self.clear, status=1, violation='recovery_hold')
            finally:
                active.communicate(b'\n')
        self.assertEqual(self.cli(*self.status)['state'], 'preserved')
        # A lost checkout's retained outcome can still veto retirement after the process exits.
        quarantine = self.base / 'quarantine'
        quarantine.rename(self.old)
        record = self.old / layout.RUNS / 'lost/factory' / self.ticket / 'delivery.json'
        outcome = record.with_name('outcome-01.md')
        outcome.write_text('---\nstatus: COMPLETE\n---\nDelivered\n')
        _durable._append(self.old, 'lost', 'journal init', {record.parent.parent / 'factory-run.md': None})
        self.old.rename(quarantine)
        self.cli('recovery', 'retire', *self.decide, *self.clear, status=1, violation='invalid_recovery')
        quarantine.rename(self.old)
        _durable._append(self.old, 'lost', 'layout pin', {record: None})
        _durable._append(self.old, 'lost', 'assignment submit-ticket', {outcome: None})
        self.old.rename(quarantine)
        self.cli('recovery', 'retire', *self.decide, *self.clear, status=1, violation='recovery_hold')
        self.assertEqual(self.cli(*self.status)['state'], 'preserved')

    def test_missing_locator_never_clears_unknown_effect(self):
        held = self.cli('recovery', 'hold', *self.source)
        holds = self.worktree / layout.RUNS / 'lost/holds'
        holds.mkdir()
        (holds / 'event-000001.md').write_text('---\nsequence: 1\naction: record\nattempt: replay\neffects: [notify]\n---\n')
        item = dict(id='DEM-T-002', active=False, status='Ready', queue=None, confirmed=True,
                    planning_verified=True, pi_authorized=False, dependencies=[], writes=[], effects=['notify'])
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        hidden = holds.parent.rename(self.base / 'old-delivery')
        self.assertIn('DEM-T-002', self.cli('schedule', 'candidates', self.manifest)['held'])
        holds.parent.symlink_to(hidden)
        self.assertIn('DEM-T-002', self.cli('schedule', 'candidates', self.manifest)['held'])
        holds.parent.unlink()
        hidden.rename(holds.parent)
        self.assertIn('DEM-T-002', self.cli('schedule', 'candidates', self.manifest)['held'])
        self.cli('recovery', 'refresh', *self.source, '--authorized-by', 'owner', '--reason', 'Late effect hold',
                 '--previous', held['digest'])
        saved = self.preserve()
        self.cli('recovery', 'retire', *self.decide, *self.clear, status=1, violation='recovery_hold')
        evidence = holds.parent / 'round/evidence/status'
        evidence.parent.mkdir(parents=True)
        evidence.write_text('confirmed no effect')
        resolution = holds / 'event-000002.md'
        resolution.write_text('---\nsequence: 2\naction: resolve\nattempt: replay\nauthorized: true\n'
                              f'evidence: round/evidence/status\nsha256: {journal.digest(evidence)}\n---\n')
        self.assertIn('DEM-T-002', self.cli('schedule', 'candidates', self.manifest)['eligible'])
        # Older decisions bind the hold ledger through the snapshot, not a separate event list.
        del saved['source']['hold_events']
        self.assertEqual(recovery.surviving_holds(saved)[0]['state'], 'resolved')
        self.assertEqual(recovery.surviving_holds(dict(saved, snapshot='0' * 64)), [{'state': 'unknown'}])
        manifest = Path(saved['archive']) / 'manifest.json'
        original = manifest.rename(self.base / 'manifest.json')
        manifest.symlink_to(original)
        self.assertEqual(recovery.surviving_holds(saved), [{'state': 'unknown'}])
        original.replace(manifest)
        status = self.cli(*self.status)
        self.cli('recovery', 'refresh', *self.source, '--authorized-by', 'owner', '--reason', 'Checked evidence',
                 '--previous', status['digest'])
        evidence.write_text('different state')
        self.assertIn('DEM-T-002', self.cli('schedule', 'candidates', self.manifest)['held'])

    def test_hold_blocks_already_pinned_launch_and_ledger_tamper(self):
        record_grant(self.root, self.run_id, [self.ticket], 'next-ticket')
        self.save(self.prepared, *self.prepare)
        self.cli(*self.pin)
        self.cli('recovery', 'hold', *self.source)
        self.cli('assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1', '--launch',
                 status=1, violation='recovery_hold')
        event, = (self.root / '.git/software-factory/v1/recovery' / self.ticket).glob('*.json')
        ledger = event.parent
        held = ledger.rename(self.base / 'held')
        ledger.symlink_to(held)
        self.cli('recovery', 'status', self.ticket, status=1, violation='invalid_recovery')
        ledger.unlink()
        ledger.mkdir()
        self.cli('recovery', 'status', self.ticket, status=1, violation='invalid_recovery')
        entry = ledger / 'entry'
        entry.mkdir()
        self.cli('recovery', 'status', self.ticket, status=1, violation='invalid_recovery')
        entry.rmdir()
        ledger.rmdir()
        held.rename(ledger)
        event.chmod(0o600)
        event.write_bytes(event.read_bytes() + b' ')
        event.chmod(0o400)
        self.cli(*self.check, status=1, violation='invalid_recovery')
