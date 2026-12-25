"""`factory permission`: the owner's form, the ledger, the project's record and the answer (ADR-045)."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from support.cli import FACTORY
from support.github import GitHubFixture
from support.permissions import CHECK, PermissionsFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _confirmations, _permissions


class PermissionTest(GitHubFixture, PermissionsFixture):
    def test_the_owners_approval_puts_the_set_in_force_and_commits_only_its_record(self):
        self.assertEqual(self.verdict('push'), 'ask')
        (self.root / 'staged.md').write_text('unrelated')
        self.git('add', 'staged.md')
        request = self.request('push', 'merge')
        self.assertEqual(self.verdict('push'), 'ask')
        self.apply(request, status=1, violation='approval_required')
        self.reply(request['form'])
        applied = self.apply(request)
        self.assertEqual(applied['record']['branch'], 'planning')
        self.assertEqual(self.verdict('push'), 'allowed')
        self.assertEqual(self.allowed('merge')['checks'], [CHECK])
        self.assertEqual(self.verdict('decide'), 'ask')
        self.assertEqual(self.verdict('new-credentials'), 'owner')
        self.assertEqual(self.git('show', '--format=', '--name-only', 'HEAD').stdout.decode().split('\n')[0],
                         'obsidian-vault/tickets-system/demo/standing-permissions.md')
        self.assertEqual(self.git('diff', '--cached', '--name-only').stdout, b'staged.md\n')
        commits = self.revisions()
        self.assertEqual(self.apply(request), applied)
        self.assertEqual(self.revisions(), commits)
        self.withdraw('push', ticket=self.ticket)
        self.assertEqual(self.apply(request), applied)
        self.withdraw('push')
        self.apply(request, status=1, violation='permission_stale')
        self.assertEqual(self.verdict('push'), 'ask')

    def test_a_denied_or_different_form_grants_nothing(self):
        self.cli('permission', 'record', 'demo', status=1, violation='record_missing')
        body = self.body.read_bytes()
        self.body.write_text(' \n')
        self.cli(*self.first_dispatch(), status=1, violation='invalid_source')
        self.body.write_bytes(body)
        self.manifest.write_text('{')
        self.cli(*self.first_dispatch(), status=1, violation='invalid_manifest')
        request = self.request('push')
        path = _permissions.directory(self.root, 'demo') / 'requests' / (request['request'] + '.json')
        original = path.read_bytes()
        path.chmod(0o600)
        path.write_bytes(original + b'\n')
        self.apply(request, status=1, violation='permission_request')
        path.write_bytes(original)
        self.reply(request['form'], approved=False)
        self.apply(request, status=1, violation='reset_denied')
        request = self.request('push')
        self.reply(request['form'].replace('Keep asking me', 'Approve'))
        self.apply(request, status=1, violation='approval_required')
        self.assertFalse(self.permissions_note.exists())
        self.assertEqual(self.verdict('push'), 'ask')
        self.permissions_note.symlink_to(self.session)
        self.request('push', status=1, violation='unsafe_path')
        self.permissions_note.unlink()
        self.permissions_note.mkdir()
        self.request('push', status=1, violation='unsafe_path')

    def test_only_the_scheduling_coordinator_grants(self):
        owner = self.factory.parent / 'owner.lock/owner.json'
        original = owner.read_bytes()
        owner.write_text('{')
        self.cli('continuity', 'factory', self.run_id, status=1, violation='continuity_owner')
        for change in (dict(pane='bad'), dict(session_id=''), dict(session='relative')):
            owner.write_text(json.dumps({**json.loads(original), **change}))
            self.cli('continuity', 'factory', self.run_id, status=1, violation='continuity_owner')
        owner.write_bytes(original)
        header = self.session.read_bytes()
        self.session.unlink()
        self.request('push', status=1, violation='reset_held')
        self.session.write_text('not JSON\n')
        self.request('push', status=1, violation='reset_held')
        self.session.write_bytes(header)
        request = self.request('push')
        self.reply(request['form'])
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='worker'):
            self.apply(request, status=1, violation='schedule_identity')
            self.request('push', status=1, violation='schedule_identity')

    def test_a_withdrawal_counts_at_once_and_an_old_approval_does_not_undo_it(self):
        earlier = self.request('push', 'commit')
        self.reply(earlier['form'])
        self.grant('push', 'commit', 'decide')
        withdrawn = self.withdraw('push')
        self.assertEqual(withdrawn['record']['state'], 'committed')
        self.assertEqual([self.verdict(name) for name in ('push', 'commit', 'decide')], ['ask', 'allowed', 'allowed'])
        self.apply(earlier, status=1, violation='permission_stale')
        self.git('checkout', '-q', 'HEAD~1', '--', self.permissions_note)
        self.assertEqual(self.verdict('push'), 'ask')

    def test_a_withdrawal_counts_even_where_the_record_cannot_be_committed(self):
        self.grant('push', 'commit')
        self.git('checkout', '-q', '--detach')
        withdrawn = self.withdraw('push')
        self.assertEqual(withdrawn['record']['state'], 'unchanged')
        self.assertEqual(self.verdict('push'), 'ask')
        self.git('checkout', '-q', 'planning')
        self.cli('permission', 'record', 'demo')
        self.assertNotIn('push', self.permissions_note.read_text().split('---')[1])
        self.assertEqual(self.verdict('commit'), 'allowed')

    def test_a_name_removed_by_hand_stops_counting_and_a_withdrawal_makes_it_last(self):
        self.grant('push', 'commit', 'decide')
        text = self.permissions_note.read_text()
        self.permissions_note.write_text(text.replace('  - "push"\n', '').replace('  - push\n', ''))
        self.assertNotEqual(self.permissions_note.read_text(), text)
        self.assertEqual([self.verdict('push'), self.verdict('commit')], ['ask', 'allowed'])
        self.cli('permission', 'record', 'demo', status=1, violation='record_edited')
        self.withdraw('decide')
        self.assertEqual([self.verdict(name) for name in ('push', 'commit', 'decide')], ['ask', 'allowed', 'ask'])

    def test_a_deleted_or_reverted_record_is_not_written_again(self):
        request = self.request('push')
        self.reply(request['form'])
        self.apply(request)
        self.git('rm', '-q', self.permissions_note)
        self.git('commit', '-qm', 'The owner removes it')
        self.apply(request, status=1, violation='record_edited')
        self.assertFalse(self.permissions_note.exists())
        self.assertEqual(self.verdict('push'), 'ask')
        self.grant('push')  # A new form shows the owner that the file is written.
        self.assertEqual(self.verdict('push'), 'allowed')

    def test_an_edit_between_the_form_and_its_answer_needs_a_new_form(self):
        self.grant('push')
        request = self.request('push', 'commit')
        self.reply(request['form'])
        self.permissions_note.write_text('Mine now')
        self.apply(request, status=1, violation='permission_stale')
        self.assertEqual(self.permissions_note.read_text(), 'Mine now')
        self.assertEqual(self.verdict('push'), 'ask')

    def test_an_interrupted_apply_is_finished_by_repeating_it(self):
        request = self.request('push')
        self.reply(request['form'])
        hook = self.root / '.git/hooks/pre-commit'
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        self.apply(request, status=1, violation='git_error')
        self.assertEqual(self.verdict('push'), 'ask')
        hook.unlink()
        self.apply(request)
        self.assertEqual(self.verdict('push'), 'allowed')

    def test_the_record_goes_only_on_a_dedicated_planning_branch(self):
        self.git('checkout', '-q', '-B', 'main')
        self.request('push', status=1, violation='base_branch')
        self.git('checkout', '-q', 'planning')
        self.request('push')

    def test_a_ticket_grant_and_limit_stay_in_the_ledger(self):
        self.request('push', tickets=[self.ticket, self.ticket], status=1, violation='invalid_permissions')
        self.cli('permission', 'check', 'push', 'delivery.json', '--ticket', self.ticket, status=2, violation='usage')
        self.request('push', tickets=['DEM-T-009'], status=1)
        self.cli('permission', 'withdraw', 'demo', 'push', '--ticket', 'DEM-T-009', '--reason', 'Stop', status=1)
        self.cli('permission', 'check', 'push', 'demo', '--ticket', '../other', status=1, violation='invalid_component')
        self.grant('push', tickets=[self.ticket])
        self.assertFalse(self.permissions_note.exists())
        self.assertEqual([self.verdict('push', ticket=self.ticket), self.verdict('push')], ['allowed', 'ask'])
        self.withdraw('push', ticket=self.ticket)
        self.assertEqual(self.verdict('push', ticket=self.ticket), 'ask')
        self.grant('push', 'next-ticket')
        self.assertEqual([self.verdict('push', ticket=self.ticket), self.verdict('push')], ['ask', 'allowed'])
        tickets = self.permissions_note.parent / 'tickets'
        other = tickets / 'DEM-T-002-other.md'
        other.write_text((tickets / 'DEM-T-001-run-summary.md').read_text().replace(self.ticket, 'DEM-T-002'))
        self.assertEqual(self.allowed('next-ticket', ticket='DEM-T-002')['scope'], 'project')

    def test_the_next_ticket_starts_only_from_an_intake_the_owner_confirmed(self):
        intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'
        original = intake.read_text()
        self.withdraw('next-ticket', ticket=self.ticket)  # Take back what the fixture granted.
        request = self.request('next-ticket', tickets=[self.ticket])
        self.assertIn('DEM-R-001', request['form'])
        self.reply(request['form'])
        intake.write_text(original + '\nMore scope.\n')
        self.apply(request)  # The form names the intake, not its text.
        found = self.allowed('next-ticket', ticket=self.ticket)
        self.assertEqual(found['answer'], 'ask')
        self.assertIn('intake confirm-request demo DEM-R-001', found['next'])
        self.grant('commit', tickets=[self.ticket])
        self.assertEqual(self.verdict('commit', ticket=self.ticket), 'allowed')  # Work under way does not depend on it.
        self.confirm()
        self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'allowed')
        intake.write_text(original)  # An older text does not come back by itself.
        self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'ask')
        self.confirm()
        self.withdraw_intake()
        self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'ask')
        self.confirm()
        self.grant('next-ticket')
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='another-run'):  # The project's permission needs no remote.
            self.assertEqual(self.allowed('next-ticket', ticket=self.ticket)['scope'], 'project')
            self.withdraw_intake()
            self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'ask')

    def test_a_ticket_grant_covers_only_the_intake_its_form_named(self):
        folder = self.root / 'obsidian-vault/tickets-system/demo'
        other = (folder / 'intakes/DEM-R-001-run-summary.md').read_text().replace('DEM-R-001', 'DEM-R-002')
        (folder / 'intakes/DEM-R-002-other.md').write_text(other)
        self.confirm('DEM-R-002')
        note = folder / 'tickets/DEM-T-001-run-summary.md'
        original = note.read_text()
        note.write_text(original.replace('DEM-R-001-run-summary', 'DEM-R-002-other'))
        found = self.allowed('next-ticket', ticket=self.ticket)
        self.assertEqual(found['answer'], 'ask')
        self.assertIn('DEM-R-002', found['reason'])
        note.write_text(original)
        self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'allowed')

    def test_the_planning_base_holds_an_intake_when_its_text_is_the_same(self):
        intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'
        original = intake.read_text()
        self.assertIs(_permissions.on_planning_base(self.base, _confirmations.seen(intake, original.encode())), False)
        self.install_github(self.root)
        for text, held in ((original, True), (original.replace('Sam and Jo', 'Sam'), True), (original + '\nMore scope.\n', False)):
            seen = _confirmations.seen(intake, text.encode())
            self.assertEqual(_permissions.on_planning_base(self.root, seen), held)

    def test_a_form_that_shows_an_earlier_grant_holds_only_while_that_grant_does(self):
        intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'
        original = intake.read_text()
        request = self.request('commit', tickets=[self.ticket])
        self.assertIn('Without asking: next-ticket', request['form'])
        self.reply(request['form'])
        intake.write_text(original + '\nMore scope.\n')
        self.apply(request, status=1, violation='permission_stale')
        intake.write_text(original)
        self.apply(request)

    def test_a_form_that_grants_the_start_itself_does_not_rest_on_an_earlier_grant(self):
        self.grant('next-ticket')
        self.withdraw_intake()
        request = self.request('next-ticket', tickets=[self.ticket])
        self.reply(request['form'])
        self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'ask')
        self.confirm()  # The project's grant now covers it too.
        self.assertEqual(self.verdict('next-ticket', ticket=self.ticket), 'allowed')
        self.apply(request)

    def test_a_tickets_lane_names_its_delivery_and_not_the_project(self):
        pin = self.cli(*self.pin)
        record = Path(pin['record'])
        record.write_text('{}')
        self.assertEqual(self.cli('continuity', 'factory', self.run_id)['tickets'][0]['state'], 'unknown')
        record.unlink()
        self.cli('assignment', 'reserve-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                 '--digest', pin['dispatch_sha256'])
        with patch.object(self, 'root', self.worktree):
            record = self.cli('run', 'init', self.run_id, self.ticket, '--factory-run', self.factory,
                              '--owner', self.orchestrator)['record']
        self.grant('push')
        self.assertEqual(self.allowed('push', target=record)['answer'], 'allowed')
        ticket = self.permissions_note.parent / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(ticket.read_text().replace('Role: Delivery', 'Role: Unknown'))
        self.cli('permission', 'check', 'push', record, status=1, violation='invalid_ticket')
        ticket.unlink()
        self.cli('permission', 'check', 'push', record, status=1, violation='invalid_ticket')
        for component in ('ticket_orchestrator', 'worker'):
            with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT=component):
                self.cli('permission', 'check', 'push', 'demo', status=1, violation='permission_target')
        self.assertEqual(self.verdict('push'), 'allowed')

    def test_a_new_clone_asks_the_owner_to_confirm(self):
        self.grant('push')
        clone = self.base / 'clone'
        self.git('clone', '-q', self.root, clone)
        with patch.object(self, 'root', clone.resolve()):
            found = self.allowed('push')
        self.assertEqual(found['answer'], 'ask')
        self.assertIn('not the approval', found['reason'])

    def test_a_damaged_ledger_allows_nothing(self):
        self.grant('push')
        event = self.root / '.git/software-factory/v1/permissions/demo/event-000001.json'
        misplaced = event.rename(event.with_name('event-999999.json'))
        self.cli('permission', 'check', 'push', 'demo', status=1, violation='invalid_permissions')
        misplaced.rename(event)
        event.chmod(0o600)
        event.write_text(json.dumps(dict(json.loads(event.read_text()), permissions=['new-credentials'])))
        self.cli('permission', 'check', 'push', 'demo', status=1, violation='invalid_permissions')

    def test_a_declined_offer_is_not_repeated(self):
        def offered():
            self.cli('schedule', 'release')
            return self.cli('schedule', 'acquire')['permissions']['demo']['state']
        self.assertEqual(offered(), 'unrecorded')
        self.assertEqual(self.cli('permission', 'decline', 'demo')['state'], 'declined')
        self.assertEqual(offered(), 'declined')
        self.grant('push')
        self.assertEqual(offered(), 'recorded')
        self.cli('permission', 'decline', 'demo', status=1, violation='invalid_permissions')

    def test_a_request_can_be_shown_again_exactly(self):
        request = self.request('push')
        shown = self.cli('permission', 'form', 'demo', '--request', request['request'])
        self.assertEqual(shown['form'], request['form'])
        self.cli('permission', 'form', 'demo', '--request', 'a' * 64, status=1, violation='permission_request')
        outside = self.base / 'outside'
        outside.mkdir()
        with patch.object(self, 'root', outside):
            self.cli('permission', 'form', 'demo', '--request', request['request'], status=1, violation='permission_request')
