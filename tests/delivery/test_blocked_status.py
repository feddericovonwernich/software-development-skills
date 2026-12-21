"""A released owner's BLOCKED handoff whose ticket stayed In Progress, repaired by the coordinator (ADR-036).

Builds before ADR-036 published a started ticket's BLOCKED handoff without its Blocked transition. These tests
rebuild that state from a current handoff, the way the earlier build left it: the originals are the same, only
the planning status still reads In Progress. The repair records the status the accepted handoff established and
nothing else; resumption then runs unchanged, keeping an already applied reset.
"""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support import factory_process
from support.cli import FACTORY
from support.continuity import agent
from support.handoff import digest, metadata
from support.reset import ResetFixture


class BlockedStatusRepairTest(ResetFixture):
    def setUp(self):
        super().setUp()
        self.note = self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
        self.repair = ('ticket', 'reconcile-blocked', 'demo', self.ticket, '--authorize', '--reason', 'Missing baseline')
        self.resume_check = ('schedule', 'check', self.manifest, '--ticket', self.ticket, '--resume-journal', self.ticket)

    def strand(self):
        """The state an earlier build left: the accepted BLOCKED handoff, its ticket still In Progress."""
        blocked = self.note.read_bytes()
        self.assertIn(b'status: Blocked', blocked)
        self.note.write_bytes(blocked.replace(b'status: Blocked', b'status: In Progress'))
        return blocked

    def report(self, *args):
        """The whole CLI report, for the message and judgments a refusal or repair returns."""
        result = factory_process.run([FACTORY, '--root', self.root, *args], cwd=self.root, capture_output=True,
                                     text=True, timeout=10)
        return json.loads(result.stdout)

    def schedule(self, status):
        item = dict(self.item, status=status, queue=None, confirmed=True, planning_verified=True)
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))

    def test_repair_after_an_applied_reset_resumes_the_same_delivery(self):
        self.request()
        self.answer()
        applied = self.cli(*self.apply)
        blocked = self.strand()
        self.schedule('In Progress')
        refused, = self.report(*self.resume_check)['violations']
        self.assertEqual(refused['code'], 'invalid_resume')
        self.assertIn('reconcile-blocked', refused['message'])
        self.schedule('Blocked')
        self.cli(*self.resume_check, status=1, violation='invalid_resume')
        transition = ('ticket', 'transition', 'demo', self.ticket, '--authorize', '--to', 'Blocked', '--reason', 'Missing baseline')
        self.cli(*transition, status=1, violation='recovery_required')  # The renewed objective cannot block again.
        before = {path: path.read_bytes() for path in (Path(self.record), self.factory)}

        repaired = self.cli(*self.repair)
        self.assertEqual((repaired['from'], repaired['to'], repaired['changed'], repaired['drift']),
                         ('In Progress', 'Blocked', True, []))
        self.assertEqual(self.note.read_bytes(), blocked)  # Only the status scalar changed.
        self.assertEqual((repaired['outcome_sha256'], repaired['report_sha256']),
                         (digest(Path(repaired['outcome'])), digest(Path(repaired['report']))))
        self.assertEqual({path: path.read_bytes() for path in before}, before)  # No journal or pin rewrite.
        again = self.cli(*self.repair)
        self.assertEqual((again['from'], again['changed']), ('Blocked', False))
        self.assertEqual(self.note.read_bytes(), blocked)

        replayed = self.cli(*self.apply)  # The approved reset is kept, never repeated.
        self.assertEqual((replayed['sequence'], replayed['request']), (applied['sequence'], applied['request']))
        self.resume()
        objective = self.objective()
        self.assertEqual((objective['retry']['round'], objective['resetAction']), (2, 'resume_authorized'))
        self.assertEqual(metadata(self.note)['status'], 'In Progress')
        self.assertEqual(self.cli(*self.apply)['sequence'], applied['sequence'])

    def test_a_reset_waits_for_the_planning_status(self):
        self.strand()
        held, = self.report(*self.request_args)['violations']
        self.assertEqual(held['code'], 'reset_held')
        self.assertIn('reconcile-blocked', held['message'])
        self.cli(*self.repair)
        self.request()
        self.answer()
        self.assertEqual(self.cli(*self.apply)['round'], 2)

    def test_repair_refuses_until_its_conditions_hold(self):
        self.strand()
        stranded = self.note.read_bytes()
        self.cli(*self.repair[:4], '--reason', 'Missing baseline', status=1, violation='authorization_required')
        self.cli(*self.repair[:-1], 'Unrecorded reason', status=1, violation='blocker_missing')
        with patch.dict(os.environ, HERDR_PANE_ID='w1:p2'):
            self.cli(*self.repair, status=1, violation='schedule_owner')
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_TICKET_ID=self.ticket,
                        SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record), SOFTWARE_FACTORY_WORKER_NAME='original'):
            self.cli(*self.repair, status=1, violation='dispatch_identity')
        worker = agent('w2:p2', 'worker-1', 'writer-1', 'working', self.worktree)
        for writers in ([{**self.ticket_owner, 'agent_status': 'working'}], [self.ticket_owner, worker]):
            self.observe(self.owner, *writers)
            self.cli(*self.repair, status=1, violation='execution_held')
        self.observe(self.owner, self.ticket_owner)
        self.delivery('hold', 'record', self.record, 'unknown-submit', '--effect', 'demo')
        self.cli(*self.repair, status=1, violation='execution_held')
        evidence = self.objective()['attempts'][0]['evidence'][0]
        self.delivery('hold', 'resolve', self.record, 'unknown-submit', '--authorized',
                      '--evidence', evidence['path'], '--sha256', evidence['sha256'])
        entry = metadata(self.factory)['attempts'][-1]
        report = Path(entry['handoff']['report'])
        for original, edited, deleted in ((Path(entry['outcome']), 'outcome_digest', 'outcome_missing'),
                                          (report, 'invalid_layout', 'invalid_layout')):
            saved = original.read_bytes()
            original.write_bytes(saved + b'\nEdited after publication\n')
            self.cli(*self.repair, status=1, violation=edited)
            original.unlink()
            self.cli(*self.repair, status=1, violation=deleted)
            original.write_bytes(saved)
        # A journal pin naming another delivery record is not this ticket's.
        journal, record = self.factory.read_bytes(), str(self.record).encode()
        self.assertIn(record, journal)
        self.factory.write_bytes(journal.replace(record, record.replace(b'delivery.json', b'other.json')))
        self.cli(*self.repair, status=1, violation='dispatch_identity')
        self.factory.write_bytes(journal)
        self.assertEqual(self.note.read_bytes(), stranded)
        self.note.write_bytes(stranded.replace(b'status: In Progress', b'status: Ready'))
        self.cli(*self.repair, status=1, violation='invalid_transition')
        # The same identity checks as ticket transition --to Blocked.
        self.note.write_bytes(stranded.replace(b'entity: ticket', b'entity: epic'))
        self.cli(*self.repair, status=1, violation='invalid_ticket')
        self.assertEqual(metadata(self.note)['status'], 'In Progress')
        self.note.write_bytes(stranded)
        self.assertTrue(self.cli(*self.repair)['changed'])

    def test_drift_outside_the_blocker_note_is_reported_not_refused(self):
        stranded = self.strand()
        self.note.write_bytes(stranded.replace(b'- Role: Delivery\n', b'- Role: Delivery\n- Also export CSV\n'))
        repaired = self.report(*self.repair)
        self.assertEqual(repaired['data']['drift'], ['section: Scope and ownership'])
        self.assertEqual(repaired['data']['note_additions'], [])
        self.assertTrue(any('Scope and ownership' in text for text in repaired['judgment_required']), repaired)
        self.assertEqual(metadata(self.note)['status'], 'Blocked')

    def test_a_blocker_note_may_only_grow(self):
        # The note may gain the blocker, and every line it gained is listed for the coordinator to confirm.
        # A changed line in it, or a heading only starting like it, is drift.
        stranded = self.strand()
        extended = 'Missing baseline; remote sync is now in scope'
        cases = ((b'Missing baseline\n', b'Missing baseline\nBlocker details: the offline fixture is absent\n', [],
                  ['Blocker details: the offline fixture is absent']),
                 (b'Missing baseline\n', extended.encode() + b'\n', [], [extended]),
                 (b'Missing baseline\n', b'Baseline missing\n', ['section: Notes (existing text changed)'], []),
                 (b'## Notes\n', b'## Notes on expanded scope\n', ['section: Notes (existing text changed)',
                                                                    'section: Notes on expanded scope'], []))
        for old, new, drift, added in cases:
            with self.subTest(new=new):
                self.note.write_bytes(stranded.replace(old, new))
                repaired = self.report(*self.repair)
                self.assertEqual((repaired['data']['drift'], repaired['data']['note_additions'][:len(added)]),
                                 (drift, added))
                self.assertTrue(any(line in text for line in added for text in repaired['judgment_required'])
                                or not added, repaired)
                self.note.write_bytes(stranded)

    def test_the_repair_refuses_patch_text_as_a_transition_does(self):
        # ADR-039: both ways a ticket reaches Blocked ask the same rule. Fixed, the line is still a note addition.
        self.strand()
        stranded = self.note.read_bytes()  # In Progress, as the earlier build left it.
        self.note.write_bytes(stranded.replace(b'Missing baseline\n', b'Missing baseline\n+- Fixture absent\n+\n'))
        refused, = self.report(*self.repair)['violations']
        self.assertEqual(refused['code'], 'patch_text')
        self.assertEqual(metadata(self.note)['status'], 'In Progress')
        self.note.write_bytes(stranded.replace(b'Missing baseline\n', b'Missing baseline\n- Fixture absent\n'))
        repaired = self.report(*self.repair)['data']
        self.assertEqual((repaired['drift'], repaired['note_additions']), ([], ['- Fixture absent']))
        self.assertEqual(metadata(self.note)['status'], 'Blocked')

    def test_drift_is_measured_from_the_attempt_start_not_the_last_commit(self):
        # Committing a scope change with the blocker note does not hide it (ADR-036).
        stranded = self.strand()
        self.note.write_bytes(stranded.replace(b'- Role: Delivery\n', b'- Role: Delivery\n- Also export CSV\n'))
        self.git('add', '-A')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'Blocker note')
        self.assertEqual(self.report(*self.repair)['data']['drift'], ['section: Scope and ownership'])
