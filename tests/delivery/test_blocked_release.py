"""A started ticket's BLOCKED handoff under the execution protocol, where release ends the owner's authority (ADR-036).

The owner publishes a BLOCKED handoff only once the planning ticket pairs with it: Blocked after start, or the
unchanged Ready ticket before production. After release nobody may transition for that owner, so a handoff an
earlier build published on an In Progress ticket is reconciled by the coordinator, never by reopening the owner.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import cli, factory_process, journal
from support.continuity import StructuredHerdr
from support.execution import authority
from support.handoff import digest, metadata
from support.run_layout import RUN


UNLINKED = '''
from pathlib import Path
import runpy, sys
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def interrupt(event, args):
    if event in ('os.rename', 'os.replace') and 'ticket-run' in str(args[1]):
        raise OSError('report link interrupted')
sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''
INTERRUPT = '''
from pathlib import Path
import runpy, sys
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def interrupt(event, args):
    if event == 'os.link' and Path(args[1]).name.startswith('outcome-'):
        raise OSError('outcome publication interrupted')
sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''


def digest_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


class BlockedReleaseTest(unittest.TestCase):
    def launch(self):
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1',
                                     SOFTWARE_FACTORY_COMPONENT='factory_orchestrator'))
        f = self.f = journal.JournalFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        StructuredHerdr.install_snapshot(f)
        StructuredHerdr.observe(f)
        session = f.base / 'owner.jsonl'
        session.write_text(json.dumps(dict(type='session', id='owner', cwd=str(f.root))) + '\n')
        f.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_OWNER_SESSION=str(session)))
        prepared = f.start()
        self.pin = f.cli(*f.pin)
        self.claim = f.cli('assignment', 'reserve-ticket', f.factory, RUN, f.ticket, '--attempt', '1',
                           '--digest', prepared['sha256'])
        subprocess.run([cli.FACTORY.with_name('factory-run-layout'), 'pin', RUN, f.ticket, f.worktree,
                        '--factory-run', f.factory], capture_output=True, check=True, timeout=10)
        self.record = self.pin['record']
        self.actor = dict(authority(self.claim), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                          SOFTWARE_FACTORY_TICKET_ID=f.ticket, SOFTWARE_FACTORY_DELIVERY_RECORD=self.record,
                          SOFTWARE_FACTORY_ASSIGNMENT_ID=self.pin['assignment'], SOFTWARE_FACTORY_WORKER_NAME=f.orchestrator)
        self.note = f.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
        self.block = ('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', f.body)
        self.repair = ('ticket', 'reconcile-blocked', 'demo', f.ticket, '--authorize', '--reason', 'Missing baseline')
        with patch.object(f, 'root', f.worktree), patch.dict(os.environ, authority(self.claim)):
            f.cli('execution', 'activate', self.claim['dispatch'])
        with patch.dict(os.environ, self.actor), patch.object(f, 'root', f.worktree):
            f.cli('run', 'init', RUN, f.ticket, '--record', self.record, '--owner', f.orchestrator)
            f.cli('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present',
                  '--replay-required', '--reason', 'Replay owner')
        return f

    def transition(self, target, *flags, env=None, **expected):
        with patch.dict(os.environ, env or {}):
            return self.f.cli('ticket', 'transition', 'demo', self.f.ticket, '--authorize', '--to', target,
                              '--reason', 'Missing baseline', *flags, **expected)

    def owner(self, *args, **expected):
        with patch.dict(os.environ, self.actor), patch.object(self.f, 'root', self.f.worktree):
            return self.f.cli(*args, **expected)

    def report(self, *args):
        result = factory_process.run([cli.FACTORY, '--root', self.f.root, *args], cwd=self.f.root,
                                     capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def release_and_accept(self):
        f = self.f
        self.owner('execution', 'release', self.claim['dispatch'])
        f.save(f.inspection, *f.inspect)
        f.cli(*f.accept)
        self.reconciled = f.root / 'reconciled.json'
        f.save(self.reconciled, *f.reconcile)

    def resume(self, status):
        f = self.f
        item = dict(f.item, status=status, queue=None, confirmed=True, planning_verified=True)
        f.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        f.cli('schedule', 'check', f.manifest, '--ticket', f.ticket, '--resume-journal', f.ticket)
        prepared = f.save(f.prepared, 'assignment', 'prepare-replacement', f.ticket, '--reconciliation',
                          self.reconciled, '--manifest', f.manifest, '--body', f.body)
        replacement = f.cli(*f.pin)
        self.assertEqual((replacement['attempt'], replacement['dispatch_sha256']), (2, prepared['sha256']))
        self.assertEqual(Path(replacement['record']), Path(self.record))  # The same pin and worktree.
        return prepared

    def test_publication_after_start_waits_for_the_blocked_transition(self):
        f = self.launch()
        brief = f.worktree / '.sdlc/orchestrations' / RUN / 'ticket-run.md'
        self.transition('In Progress', '--preflight', env=self.actor)
        before = brief.read_bytes()
        self.owner(*self.block, status=1, violation='blocked_status')
        self.assertEqual(brief.read_bytes(), before)  # Nothing published: no report, no outcome.
        self.assertFalse(Path(self.pin['outcome']).exists())
        self.assertFalse(list(brief.parent.glob('final-verification-report*.md')))
        self.transition('Blocked', env=self.actor)
        # A report published by hand cannot pass for the handoff: only block-ticket writes its fields.
        fields, body = f.root / 'report.json', f.root / 'report.md'
        body.write_text('Still blocked.\n')
        for extra in (dict(outcome=self.pin['outcome']), dict(dispatch=self.pin['dispatch'])):
            fields.write_text(json.dumps(dict(writer=f.orchestrator, status='BLOCKED', **extra)))
            self.owner('artifact', 'publish', self.record, 'final-verification-report.md', '--fields', fields,
                       '--body', body, status=1, violation='invalid_report')
        handoff = self.owner(*self.block)
        self.assertNotIn('preflight_ticket_sha256', metadata(Path(handoff['report'])))
        # The published handoff keeps its Blocked ticket: its owner may not resume it, only a replacement, and
        # publishes no later report revision that would hide the handoff (review of #179).
        self.transition('In Progress', env=self.actor, status=1, violation='blocked_status')
        fields.write_text(json.dumps(dict(writer=f.orchestrator, status='BLOCKED')))
        self.owner('artifact', 'publish', self.record, 'final-verification-report-02.md', '--fields', fields,
                   '--body', body, status=1, violation='blocked_status')
        rounds = brief.read_bytes()
        self.owner('round', 'create', self.record, 'final', '2', '--mode', 'light', '--binding', 'a' * 64,
                   '--decision', 'Verify the count', status=1, violation='blocked_status')
        self.assertEqual(brief.read_bytes(), rounds)  # A round would outdate the handoff's round boundary.
        self.transition('In Progress', env=self.actor, status=1, violation='blocked_status')
        self.release_and_accept()
        self.resume('Blocked')

    def test_a_released_owner_s_handoff_is_reconciled_by_the_coordinator(self):
        f = self.launch()
        self.transition('In Progress', '--preflight', env=self.actor)
        self.transition('Blocked', env=self.actor)
        self.owner(*self.block)
        # What an earlier build left: the same originals, the ticket never transitioned.
        blocked = self.note.read_bytes()
        self.note.write_bytes(blocked.replace(b'status: Blocked', b'status: In Progress'))
        self.owner('execution', 'release', self.claim['dispatch'])
        # Authority stays with the released owner: the coordinator may not transition, nor may the owner.
        refusal, = self.report('ticket', 'transition', 'demo', f.ticket, '--authorize', '--to', 'Blocked',
                               '--reason', 'Missing baseline')['violations']
        self.assertEqual(refusal['code'], 'execution_stale')
        self.assertIn('ticket reconcile-blocked', refusal['message'])
        self.transition('Blocked', env=self.actor, status=1, violation='execution_stale')
        with patch.object(f, 'root', f.worktree):
            f.cli('assignment', 'submit-ticket', self.record, '--body', f.body, status=1, violation='execution_stale')
        self.f.cli(*self.repair, status=1, violation='execution_held')  # Accept the handoff first.
        with patch.object(f, 'root', f.worktree):
            pending = f.cli('execution', 'reconcile', self.record)
        self.assertEqual(pending['action'], 'hold')
        history = ('archive', 'inspect', RUN)
        before = f.cli(*history)
        f.save(f.inspection, *f.inspect)
        self.assertEqual(f.cli(*history), before)
        f.cli(*f.accept)
        release = Path(self.claim['dispatch'] + '.execution.released.json')
        original = release.read_bytes()
        release.unlink()
        f.cli(*self.repair, status=1, violation='launch_claim_unknown')
        closed = Path(self.claim['dispatch'] + '.execution.closed.json')
        commitment = closed.read_bytes()
        closed.unlink()
        refused, = self.report(*self.repair)['violations']
        self.assertEqual(refused['code'], 'execution_held')
        self.assertIn(self.claim['dispatch'], refused['message'])
        closed.write_bytes(commitment)
        release.write_bytes(original)
        self.reconciled = f.root / 'reconciled.json'
        f.save(self.reconciled, *f.reconcile)
        with patch.dict(os.environ, self.actor):  # Never the released owner, even from the planning checkout.
            f.cli(*self.repair, status=1, violation='dispatch_identity')
        repaired = f.cli(*self.repair)
        self.assertEqual((repaired['from'], repaired['changed'], repaired['attempt']), ('In Progress', True, 1))
        self.assertEqual(self.note.read_bytes(), blocked)
        self.assertEqual(f.cli(*self.repair)['changed'], False)
        self.resume('Blocked')
        f.cli(*self.repair, status=1, violation='execution_held')  # The attempt it reconciled is no longer current.

    def test_a_handoff_blocked_before_production_keeps_its_ready_ticket(self):
        f = self.launch()
        # ADR-039: the handoff binds the Ready bytes as they are, patch text included, so resuming reads them as
        # recorded; the replacement owner fixes the note before it may block or finish.
        self.note.write_bytes(self.note.read_bytes() + b'+- Pasted from a diff\n+\n')
        ready = self.note.read_bytes()
        copy = f.worktree / '.sdlc/orchestrations' / RUN / f'preflight-ticket-{digest(self.note)}.md'
        copy.mkdir()
        self.owner(*self.block, status=1, violation='original_mismatch')
        self.assertFalse(Path(self.pin['outcome']).exists())
        copy.rmdir()
        copy.write_bytes(ready + b'\n')
        self.owner(*self.block, status=1, violation='original_mismatch')
        self.assertEqual(copy.read_bytes(), ready + b'\n')
        copy.write_bytes(ready)
        handoff = self.owner(*self.block)
        self.assertEqual(metadata(Path(handoff['report']))['preflight_ticket_sha256'], digest(self.note))
        self.assertEqual(copy.read_bytes(), ready)  # Retained before the report binds it.
        self.transition('In Progress', '--preflight', env=self.actor, status=1, violation='blocked_status')
        self.release_and_accept()
        f.cli(*self.repair, status=1, violation='invalid_resume')
        self.assertEqual(self.note.read_bytes(), ready)
        prepared = self.resume('Ready')
        self.assertEqual(self.note.read_bytes(), ready)
        with patch.object(f, 'root', f.worktree):
            launch = f.cli('run', 'handover', self.record, '--attempt', '2', '--owner', prepared['orchestrator'],
                           '--dispatch-sha256', prepared['sha256'], '--reserve')
        second = dict(authority(launch), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_TICKET_ID=f.ticket,
                      SOFTWARE_FACTORY_DELIVERY_RECORD=self.record, SOFTWARE_FACTORY_WORKER_NAME=prepared['orchestrator'],
                      SOFTWARE_FACTORY_ASSIGNMENT_ID=metadata(Path(launch['dispatch']))['assignment'])
        with patch.dict(os.environ, second), patch.object(f, 'root', f.worktree):
            f.cli('execution', 'activate', launch['dispatch'])
            f.cli('run', 'resume-check', self.record)
        self.transition('In Progress', '--preflight', env=second)
        self.transition('Blocked', env=second, status=1, violation='patch_text')
        self.note.write_bytes(self.note.read_bytes().replace(b'+- Pasted from a diff\n+\n', b'- Pasted from a diff\n'))
        self.transition('Blocked', env=second)

    @process_policy.real_processes('crash-injection')
    def test_an_interrupted_preflight_handoff_keeps_its_ready_ticket(self):
        f = self.launch()
        ready, outcome = self.note.read_bytes(), Path(self.pin['outcome'])
        brief = f.worktree / '.sdlc/orchestrations' / RUN / 'ticket-run.md'
        linked = brief.read_bytes()

        def interrupted(script, message):
            result = subprocess.run([sys.executable, '-c', script, cli.FACTORY, '--root', f.worktree, *self.block],
                                    text=True, capture_output=True, timeout=30, env={**os.environ, **self.actor})
            self.assertIn(message, result.stdout, result.stderr)
            self.assertFalse(outcome.exists())
        interrupted(UNLINKED, 'report link interrupted')
        self.assertEqual(brief.read_bytes(), linked)
        self.assertTrue(list(brief.parent.glob('final-verification-report*.md')))
        # Nothing is linked yet, but the published revision already pairs with the Ready ticket, and its recovery
        # asks the same pairing a linked one does.
        self.transition('In Progress', '--preflight', env=self.actor, status=1, violation='invalid_report')
        self.note.write_bytes(ready + b'\nUncommitted edit\n')
        self.owner(*self.block, status=1, violation='blocked_status')
        copy, = brief.parent.glob('preflight-ticket-*.md')
        self.assertEqual(copy.name, f'preflight-ticket-{digest_bytes(ready)}.md')
        self.note.write_bytes(copy.read_bytes())
        interrupted(INTERRUPT, 'outcome publication interrupted')
        self.assertNotEqual(brief.read_bytes(), linked)
        # The linked report binds the Ready ticket, so its still-active owner may not start the ticket now.
        self.transition('In Progress', '--preflight', env=self.actor, status=1, violation='blocked_status')
        # A status an earlier build let it change refuses the replay until the ticket is restored from the
        # bytes block-ticket retained before it published the report.
        self.note.write_bytes(ready.replace(b'status: Ready', b'status: In Progress') + b'\nUncommitted edit\n')
        self.owner(*self.block, status=1, violation='blocked_status')
        self.assertFalse(outcome.exists())
        self.note.write_bytes(copy.read_bytes())
        handoff = self.owner(*self.block)
        self.assertEqual(metadata(Path(handoff['report']))['preflight_ticket_sha256'], digest(self.note))
        self.release_and_accept()
        self.resume('Ready')
