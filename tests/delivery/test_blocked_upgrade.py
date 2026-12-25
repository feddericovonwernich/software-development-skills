"""A ticket an earlier build stranded, recovered after the supported update by a fresh coordinator (#178, ADR-036).

The planning checkout runs an installation of the build #178 was reported on. Under it the owner publishes the
started ticket's BLOCKED handoff without the Blocked transition, the coordinator accepts the handoff and applies
the reset the owner approved: the ticket stays In Progress and nothing can resume it. The operator updates that
installation in place and starts a fresh coordinator on the same run, which repairs the status and launches exactly
one replacement on the same pin and worktree. Every original, the applied reset, the candidate commit and its
uncommitted bytes survive, and each original keeps the build that wrote it.
"""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support import factory_process, journal, rounds, worktree
from support.cli import project
from support.continuity import agent
from support.handoff import digest, metadata
from support.install import start_factory
from support.reset import ResetFixture
from support.retry import UPGRADE, upgrade_reason
from verification.exercise import build, install_bundle
from verification.fixtures.legacy_fixture import upgrade

# The installed factory source #178 names: it let a started ticket's owner publish before the Blocked transition.
EARLIER = '8992f0b4bbc54aefe97cbee1b3b856949c9d3026'


class BlockedUpgradeTest(ResetFixture):
    handoff = False  # The earlier build publishes it, without the transition.
    run_id = '5f0c8e2a9d41b7364e2f1a0c9b8d7e65'  # The form lane launchers accept.
    chosen = True  # Until its update, the earlier build takes each session's name from its caller (before ADR-044).

    def start(self):
        home = self.base / 'home'
        self.enterContext(patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / 'state')))
        install_bundle(self.root, EARLIER)
        worker = json.loads((self.root / '.software-factory/bin/factory-models.json').read_text())['worker']
        self.capability = ('upgraded', '--model', UPGRADE, *upgrade_reason('worker', worker))  # On the earlier build's map.
        # Lanes record the build they run on in every original they write.
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_BUILD=build(self.root),
                                     SOFTWARE_FACTORY_SOURCE_REVISION=EARLIER))
        # Every command runs on the planning checkout's installation, before and after its update, and the
        # installation holds the vault's templates.
        self.factory_cli = self.root / '.software-factory/bin/factory'
        for module in (rounds, journal):
            self.enterContext(patch.object(module, 'FACTORY', self.factory_cli))
        self.enterContext(patch.object(journal, 'ticket_project', project))
        return super().start()

    def save(self, destination, *args):
        if self.chosen and args[:2] == ('assignment', 'prepare-ticket'):
            args += ('--writer', 'factory', '--orchestrator', 'original')
        return super().save(destination, *args)

    def delivery(self, *args, **kwargs):
        if self.chosen and args[:2] == ('dispatch', 'prepare'):  # Its result does not name the writer either.
            writer = 'writer-' + args[args.index('--attempt') + 1]
            return dict(super().delivery(*args, '--writer', writer, **kwargs), writer=writer)
        return super().delivery(*args, **kwargs)

    def report(self, *args):
        """The whole CLI report, for the message a refusal names."""
        result = factory_process.run([self.factory_cli, '--root', self.root, *args], cwd=self.root,
                                     capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def schedule(self, status):
        item = dict(self.item, status=status, queue=None, confirmed=True, planning_verified=True)
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))

    def originals(self):
        """The bytes of every run record in both checkouts but the scheduling lock, and of the candidate."""
        records = {path: digest(path) for root in (self.factory.parents[1], self.directory) for path in root.rglob('*')
                   if path.is_file() and 'owner.lock' not in path.parts}
        head = self.git('-C', self.worktree, 'rev-parse', 'HEAD').stdout
        return dict(records, candidate=self.candidate.read_bytes(), head=head)

    def test_a_fresh_coordinator_recovers_a_stranded_ticket_after_the_update(self):
        note = self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
        repair = ('ticket', 'reconcile-blocked', 'demo', self.ticket, '--authorize', '--reason', 'Missing baseline')
        resume = ('schedule', 'check', self.manifest, '--ticket', self.ticket, '--resume-journal', self.ticket)
        # The earlier build: the owner publishes before the Blocked transition; the owner's reset is applied.
        handoff = self.delivery('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                                '--decision', 'Authorize one full round to try streaming counts?')
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)
        self.request()
        self.answer()
        applied = self.cli(*self.apply)
        self.assertEqual((applied['round'], metadata(note)['status']), (2, 'In Progress'))
        # Stranded: the renewed objective cannot block again, and nothing resumes the In Progress ticket.
        self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--to', 'Blocked',
                 '--reason', 'Missing baseline', status=1, violation='recovery_required')
        self.schedule('Blocked')
        self.cli(*resume, status=1, violation='invalid_resume')
        # The candidate: an approved checkpoint commit and uncommitted bytes in the delivery worktree.
        self.candidate = self.worktree / 'counts.py'
        self.candidate.write_text('def count(records):\n    return sum(1 for _ in records)\n')
        self.git('-C', self.worktree, 'add', 'counts.py')
        self.git('-C', self.worktree, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                 'commit', '-qm', 'Checkpoint')
        self.candidate.write_text('def count(records):\n    return sum(1 for _ in iter(records))\n')
        earlier, before = build(self.root), self.originals()

        # The supported update, in place. The stopped coordinator has not yet released its scheduling lock.
        revision = worktree.revision()
        updated = upgrade(self.root, revision)
        self.chosen = False
        self.assertNotEqual(updated, earlier)
        self.assertEqual(self.originals(), before)
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_BUILD=updated,
                                     SOFTWARE_FACTORY_SOURCE_REVISION=revision))

        # A fresh coordinator on the same run, from the planning checkout.
        launcher = self.root / '.software-factory/bin/start-software-factory'
        started, calls = start_factory(launcher, self.base / 'operator', '--resume-run', self.run_id, cwd=self.root,
                                       env=dict(SOFTWARE_FACTORY_UPDATED='1'))
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        create, = [call for call in calls if call.startswith('workspace create')]
        self.assertIn(f'SOFTWARE_FACTORY_RUN_ID={self.run_id}', create)
        session = self.base / 'fresh.jsonl'
        session.write_text(json.dumps(dict(type='session', cwd=str(self.root), id='fresh')) + '\n')
        fresh = agent('w3:p1', 'fresh', 'factory', 'working', self.root)
        fresh['agent_session'].update(kind='path', value=str(session))
        self.observe(self.owner, fresh, self.ticket_owner)
        as_fresh = dict(HERDR_PANE_ID='w3:p1', HERDR_WORKSPACE_ID='w3')
        with patch.dict(os.environ, as_fresh):  # The old lock holds all this session would own: stop and inspect.
            self.cli('schedule', 'acquire', status=1, violation='schedule_locked')
            self.cli(*repair, status=1, violation='schedule_owner')
        self.assertEqual(metadata(note)['status'], 'In Progress')
        self.cli('schedule', 'release')  # In the old coordinator's pane, which then ends its session.
        self.observe(fresh, self.ticket_owner)
        self.enterContext(patch.dict(os.environ, as_fresh))
        self.cli('schedule', 'acquire')

        # The fresh session reconciles the original journal, whose handoff is already accepted.
        self.save(self.inspection, *self.inspect)
        self.assertEqual(self.cli(*self.accept)['outcome_sha256'], digest(Path(handoff['outcome'])))
        saved = self.base / 'reconciliation.json'
        self.save(saved, *self.reconcile)
        self.assertEqual(self.delivery('execution', 'reconcile', self.record)['action'], 'proceed')
        self.schedule('In Progress')
        refused, = self.report(*resume)['violations']
        self.assertEqual(refused['code'], 'invalid_resume')
        self.assertIn('reconcile-blocked', refused['message'])
        # A worker publication whose receipt is incomplete, cut short or without its outcome, holds the repair.
        outcome = Path(self.round_file).parent / 'author/attempt-04/outcome.md'  # The last stalled worker's.
        receipt = Path(f'{outcome}.receipt.json')
        raw, kept = receipt.read_bytes(), outcome.read_bytes()
        self.assertEqual(json.loads(raw)['identity']['writer'], 'writer-4')
        for incomplete in (lambda: receipt.write_bytes(raw[:len(raw) // 2]), outcome.unlink):
            incomplete()
            held, = self.report(*repair)['violations']
            self.assertEqual((held['code'], held['message']),
                             ('execution_held', 'Reconcile all originals, pending retries and external effects'))
            self.assertEqual(metadata(note)['status'], 'In Progress')
            receipt.write_bytes(raw)
            outcome.write_bytes(kept)

        repaired = self.cli(*repair)
        self.assertEqual((repaired['from'], repaired['changed'], repaired['drift'], repaired['report_sha256']),
                         ('In Progress', True, [], digest(Path(handoff['report']))))
        self.assertEqual(metadata(note)['status'], 'Blocked')
        self.assertFalse(self.cli(*repair)['changed'])
        self.schedule('Blocked')
        self.assertEqual(self.cli(*resume)['resumed'][self.ticket]['outcome'], handoff['outcome'])
        prepared = self.save(self.prepared, 'assignment', 'prepare-replacement', self.ticket, '--reconciliation', saved,
                             '--manifest', self.manifest, '--body', self.body)
        replacement = self.cli(*self.pin)
        self.assertEqual((replacement['attempt'], Path(replacement['record'])), (2, self.record))
        self.assertEqual(self.cli(*self.pin), replacement)
        # Exactly one launch: no second replacement, and one transfer that reserves its claim. The factory names the
        # owner (ADR-044), so asking again prepares the same one, and a different replacement is refused.
        replace = ('assignment', 'prepare-replacement', self.ticket, '--reconciliation', saved, '--manifest', self.manifest)
        self.assertEqual(self.cli(*replace, '--body', self.body), prepared)
        changed = self.base / 'changed-scope.md'
        changed.write_text('Resume with a different scope.\n')
        self.cli(*replace, '--body', changed, status=1, violation='original_mismatch')
        transfer = ('run', 'handover', self.record, '--attempt', '2', '--owner', prepared['orchestrator'],
                    '--dispatch-sha256', prepared['sha256'], '--reserve')
        self.delivery(*transfer)
        self.delivery(*transfer, status=1, violation='dispatch_identity')
        self.assertEqual([entry['attempt'] for entry in metadata(self.factory)['attempts']], [1, 2])
        # The new owner checks that it may resume, repeats preflight and starts the ticket.
        owner = dict(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_TICKET_ID=self.ticket,
                     SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), SOFTWARE_FACTORY_WORKER_NAME=prepared['orchestrator'])
        with patch.dict(os.environ, owner):
            self.delivery('run', 'resume-check', self.record)
            self.transition('In Progress', '--preflight')
        self.assertEqual(metadata(note)['status'], 'In Progress')

        # Retained: the applied reset, never repeated, every original and the candidate.
        objective = self.objective()
        self.assertEqual((objective['retry']['round'], objective['resetAction']), (2, 'resume_authorized'))
        replayed = self.cli(*self.apply)
        self.assertEqual((replayed['sequence'], replayed['request'], replayed['factoryBuild']),
                         (applied['sequence'], applied['request'], earlier))
        after = self.originals()
        dispatch = Path(prepared['dispatch'])
        self.assertEqual({path for path in before if after.get(path) != before[path]},
                         {self.factory, self.directory / 'ticket-run.md'})  # The journal and brief record attempt 2.
        self.assertEqual(after.keys() - before.keys(), {dispatch, Path(f'{dispatch}.launch.json')})
        self.assertEqual((metadata(Path(handoff['outcome']))['factoryBuild'], metadata(dispatch)['factoryBuild']),
                         (earlier, updated))
