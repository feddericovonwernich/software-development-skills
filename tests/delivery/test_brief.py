from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import checkout_access as access
from support import question
from support import run_layout as layout
from support import vault
from support.handoff import digest, metadata
from support.permission_ledger import record_confirmation


JUDGMENTS = 'Preflight: local tests and reviewer available.\nAuthority: local only.\nProof: empty summary shows zero.'


class BriefTest(unittest.TestCase):
    git = layout.RunLayoutFixture.git
    paths = layout.RunLayoutFixture.layout
    cli = access.CheckoutAccessFixture.cli
    dispatch = question.QuestionFixture.dispatch

    def setUp(self):
        access.CheckoutAccessFixture.setUp(self)
        self.body = self.base / 'judgments.md'
        self.body.write_text(JUDGMENTS)

    @process_policy.real_processes('concurrency')
    def test_standalone_snapshot_and_serialized_followups(self):
        folder = vault.ticket_project(self.planning)
        (folder / 'intakes').mkdir()
        intake = folder / 'intakes/DEM-R-001-run-summary.md'
        intake.write_text(vault.INTAKE)
        ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(vault.TICKET)
        pin = self.cli('run', 'init', layout.RUN, 'DEM-T-001', '--planning-root', self.planning, '--owner', 'lead')
        brief = Path(pin['ticket_run'])
        original = brief.read_text()
        for fact in (pin['record'], pin['delivery_root'], str(self.planning), str(self.worktree),
                     self.git('rev-parse', 'HEAD').stdout.decode().strip(), 'branch `delivery`',
                     'Project slug: `demo`', str(ticket), str(intake), str(self.worktree / 'obsidian-vault/docs/demo'),
                     'Role: `Delivery`', 'Replay owner: `DEM-T-001`', 'Replay required by planning: `True`'):
            self.assertIn(fact, original)
        self.assertNotRegex(original, r'<[^>]+>|\{\w+\}')
        args = ('run', 'brief', pin['record'], '--body')
        first = self.cli(*args, self.body)
        self.assertEqual(first['owner'], 'lead')
        self.assertTrue(brief.read_text().startswith(original))
        self.cli('run', 'route', pin['record'], '--mode', 'full', '--predecessor', 'present',
                 '--reason', 'cross-cutting', '--replay-required')
        fields = metadata(brief)
        followup = self.base / 'changed.md'
        followup.write_text('Add independent replay before release.')
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda path: self.cli(*args, path), [self.body, followup]))
        updated = brief.read_bytes()
        self.assertEqual(metadata(brief), fields)
        self.assertEqual(updated.count(b'empty summary shows zero'), 1)
        self.assertIn(followup.read_bytes(), updated)
        self.assertEqual(self.cli(*args, self.body), first)
        self.assertEqual(brief.read_bytes(), updated)
        intake.write_text(vault.INTAKE.replace('DEM-T-001', 'DEM-T-002'))
        self.cli(*args, self.body, status=1, violation='invalid_route')
        self.assertEqual(brief.read_bytes(), updated)

    def test_invalid_body_foreign_owner_and_unsafe_brief_leave_original_intact(self):
        pin = self.cli('run', 'init', layout.RUN, layout.TICKET)
        brief = Path(pin['ticket_run'])
        original = brief.read_bytes()
        args = ('run', 'brief', pin['record'], '--body', self.body)
        self.cli('run', 'handover', pin['record'], '--attempt', '2', '--owner', 'other',
                 '--dispatch-sha256', '0' * 64, status=1, violation='dispatch_identity')
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_DISPATCH=str(self.body)):
            self.cli(*args, status=1, violation='execution_stale')
        brief.write_bytes(original.replace(b'renewals: []', b'renewals: [null]'))
        self.cli(*args, status=1, violation='invalid_route')
        brief.write_bytes(original)
        for env in ({'SOFTWARE_FACTORY_COMPONENT': 'worker'}, {'SOFTWARE_FACTORY_WORKER_NAME': 'other'},
                    {'SOFTWARE_FACTORY_DELIVERY_RECORD': str(self.record)}):
            with patch.dict(os.environ, env):
                self.cli(*args, status=1, violation='dispatch_identity')
        for bad in (b' \n', b'---\nowner: other\n---\nOverride', b'\xff', b'text\0'):
            self.body.write_bytes(bad)
            self.cli(*args, status=1)
        self.body.unlink()
        self.body.symlink_to(brief)
        self.cli(*args, status=1, violation='unsafe_path')
        self.body.unlink()
        self.body.write_text(JUDGMENTS)
        self.assertEqual(brief.read_bytes(), original)
        saved = brief.rename(self.base / 'original.md')
        brief.symlink_to(saved)
        self.cli(*args, status=1, violation='brief_missing')
        self.assertEqual(saved.read_bytes(), original)

    def test_a_factory_pin_needs_to_know_its_intake_and_still_requires_a_route(self):
        init = ('run', 'init', layout.RUN, 'DEM-T-001', '--factory-run', self.factory)
        self.cli(*init, status=1, violation='intake_unknown')  # Its brief would pass for one from before ADR-046.
        folder = vault.ticket_project(self.planning)
        (folder / 'intakes').mkdir()
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(vault.INTAKE)
        (folder / 'tickets/DEM-T-001-run-summary.md').write_text(vault.TICKET)
        # Nobody was assigned this delivery, so nobody could pin its intake later.
        again = ('run', 'init', layout.RUN, 'DEM-T-001', '--record', self.factory.parent / 'DEM-T-001/delivery.json')
        self.cli(*again, status=1, violation='confirmation_required')
        record_confirmation(self.planning, ['DEM-T-001'])
        pin = self.cli(*again)
        self.assertEqual(pin['intake']['state'], 'pinned')
        self.cli('round', 'create', pin['record'], 'final', '1', '--mode', 'light',
                 '--decision', 'Implement', '--binding', 'a' * 64, status=1, violation='invalid_route')
        route = self.cli('run', 'route', pin['record'], '--mode', 'full', '--predecessor', 'absent', '--replay-required',
                         '--reason', 'No executable or broader boundary')['route']
        self.assertTrue(route['staged'])

    def test_only_current_assignment_can_append_across_handover(self):
        self.record.parent.mkdir()
        self.dispatch(1)
        pin = self.paths('pin', layout.RUN, layout.TICKET, self.worktree, '--factory-run', self.factory)
        brief = Path(pin['ticket_run'])
        args = ('run', 'brief', self.record, '--body', self.body)
        with patch.dict(os.environ, self.env):
            self.cli('run', 'init', layout.RUN, layout.TICKET, '--record', self.record, '--owner', 'worker-1')
            self.assertIn(f'`{self.planning}` at `HEAD`', brief.read_text())
            self.cli(*args)
            before = brief.read_bytes()
            # The initial attempt cannot take over, even before a damaged history can be inspected.
            brief.write_bytes(before.replace(b'renewals: []', b'renewals: [null]'))
            self.cli('run', 'handover', self.record, '--attempt', '1', '--owner', 'worker-1',
                     '--dispatch-sha256', '0' * 64, status=1, violation='dispatch_identity')
            brief.write_bytes(before)
            replacement = self.dispatch(2)
            self.cli(*args, status=1, violation='invalid_resume')
            self.assertEqual(brief.read_bytes(), before)
        self.cli('run', 'handover', self.record, '--attempt', '2', '--owner', 'worker-2',
                 '--dispatch-sha256', digest(replacement))
        transferred = brief.read_bytes()
        current = dict(self.env, SOFTWARE_FACTORY_WORKER_NAME='worker-2', SOFTWARE_FACTORY_ATTEMPT='2',
                       SOFTWARE_FACTORY_ASSIGNMENT_ID='ticket-2')
        self.cli(*args, status=1, violation='dispatch_identity')
        for key in ('SOFTWARE_FACTORY_WORKER_NAME', 'SOFTWARE_FACTORY_ATTEMPT', 'SOFTWARE_FACTORY_ASSIGNMENT_ID'):
            with patch.dict(os.environ, {**current, key: self.env[key]}):
                self.cli(*args, status=1, violation='dispatch_identity')
        self.assertEqual(brief.read_bytes(), transferred)
        with patch.dict(os.environ, current):
            self.cli(*args)
            self.body.write_text('Proof changed: include the nonempty summary.')
            self.cli(*args)
            updated = brief.read_bytes()
            self.assertTrue(updated.startswith(transferred))
            self.assertEqual(updated.count(b'empty summary shows zero'), 2)
            self.assertIn(b'`worker-2` (attempt 2)', updated)
            self.assertIn(self.body.read_bytes(), updated)
            self.cli(*args)
            self.assertEqual(brief.read_bytes(), updated)
            self.assertEqual(self.cli('run', 'resume-check', self.record)['owner'], 'worker-2')
            replacement.write_bytes(replacement.read_bytes() + b'Changed assignment\n')
            self.cli(*args, status=1, violation='dispatch_digest')
            self.assertEqual(brief.read_bytes(), updated)
