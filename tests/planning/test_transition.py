import json
import unittest

from support import factory_process
from support import vault
from support.cli import FACTORY


class FactoryTransitionTest(unittest.TestCase):
    setUp = vault.VaultFixture.setUp
    snapshot = vault.VaultFixture.snapshot
    validate = vault.VaultFixture.validate

    def transition(self, target, reason, *flags, error=None):
        before = self.snapshot()
        result = factory_process.run(
            [FACTORY, '--root', self.root, 'ticket', 'transition', 'demo', 'DEM-T-001',
             '--to', target, '--reason', reason, *flags],
            cwd=self.base, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 1 if error else 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], error is None, report)
        if error:
            self.assertIn(error, [v['code'] for v in report['violations']], report)
            self.assertEqual(self.snapshot(), before)
            return
        data = report['data']
        self.assertEqual((data['id'], data['to'], data['reason']), ('DEM-T-001', target, reason))
        original = before[self.ticket][1]
        expected = original.replace(f"status: {data['from']}".encode(), f'status: {target}'.encode(), 1)
        self.assertNotEqual(original, expected)
        self.assertEqual(self.ticket.read_bytes(), expected)
        if self.intake in before:
            self.assertEqual(self.intake.read_bytes(), before[self.intake][1])
        else:
            self.assertFalse(self.intake.exists())

    def test_missing_checklist_members_and_empty_steps_cannot_start(self):
        original = self.ticket.read_text()
        duplicate = original.split('- [x]', 1)[0] + '- [x] Traceability mode is set.\n' * 11
        for text in (duplicate, original.replace('Role: Delivery', 'Role: Delivery | Integration checklist'),
                     original.replace('Given two local runs', 'Given'),
                     original.replace('When the operator opens Summary', 'When \t'),
                     original.replace('Then the count is two', 'Then\n  Then the count is two')):
            with self.subTest(ticket=text):
                self.ticket.write_text(text)
                self.validate('ticket', 'DEM-T-001', 1)
                self.transition('In Progress', 'Start', '--authorize', '--preflight', error='invalid_ticket')
        self.ticket.write_text(original)
        self.validate('ticket', 'DEM-T-001')
        self.transition('In Progress', 'Start', '--authorize', '--preflight')

    def test_parent_must_be_a_canonical_project_epic_before_start(self):
        linked = self.ticket.read_text().replace('Traceability Mode: Standalone', 'Traceability Mode: Epic-Linked')
        linked = linked[:linked.index('- Standalone Rationale:')] + (
            '- Parent Epic Note: [[tickets-system/demo/epics/{stem}|Monitoring]]\n'
            '- Contribution to Epic Outcome: Show local progress.\n\n' + linked[linked.index('User Story:'):])
        valid = 'DEM-E-002'
        for identifier, key, filename, body in [
                ('DEM-T-002', 'DEM', None, None), ('OTHER-E-002', 'OTHER', None, None),
                ('DEM-X-002', 'DEM', None, None), ('DEM-E-000', 'DEM', None, None),
                ('DEM-E-02', 'DEM', None, None), (valid, 'OTHER', None, None),
                (valid, 'DEM', 'monitoring', None), (valid, 'DEM', None, 'DEM-E-003'),
                (valid, 'DEM', None, None)]:
            with self.subTest(identifier=identifier, key=key, filename=filename, body=body):
                stem = filename or identifier + '-monitoring'
                note = self.ticket.parents[1] / 'epics' / (stem + '.md')
                note.write_text(f'---\nentity: epic\nprojectKey: {key}\n---\nEpic ID: {body or identifier}\n')
                self.ticket.write_text(linked.replace('epic:', 'epic: ' + identifier).replace('{stem}', stem))
                ok = identifier == valid and key == 'DEM' and not filename and not body
                self.validate('ticket', 'DEM-T-001', int(not ok))
                self.transition('In Progress', 'Start', '--authorize', '--preflight',
                                error=None if ok else 'invalid_ticket')
                note.unlink()

    def test_invalid_status_returns_json_without_mutation(self):
        original = self.ticket.read_text()
        for status in ('[Ready]', '{state: Ready}', 'null', 'true', 'Unknown'):
            with self.subTest(status=status):
                self.ticket.write_text(original.replace('status: Ready', 'status: ' + status))
                self.validate('ticket', 'DEM-T-001', 1)
                self.transition('In Progress', 'Start', '--authorize', '--preflight', error='invalid_ticket')
        # A scalar shared with another field cannot be rewritten independently.
        for shared in ('status: &state Ready\nprevious: *state', 'previous: &state Ready\nstatus: *state',
                       'status: &state >-\n  Ready\nprevious: *state'):
            self.ticket.write_text(original.replace('status: Ready', shared))
            self.transition('In Progress', 'Start', '--authorize', '--preflight', error='invalid_ticket')
        self.ticket.write_text(original)
        self.transition('In Progress', 'Start', '--authorize', '--preflight')

    def test_scalar_transition_preserves_block_and_inline_comments(self):
        original = self.ticket.read_text()
        for value in ('|-\n  Ready', '>- # Ops\n  Ready', 'Ready  # Ops owns this transition'):
            with self.subTest(value=value):
                text = original.replace('status: Ready', 'status: ' + value)
                self.ticket.write_bytes(text.replace('\n', '\r\n').encode())
                result = factory_process.run([FACTORY, '--root', self.root, 'ticket', 'transition', 'demo',
                                         'DEM-T-001', '--to', 'In Progress', '--preflight', '--authorize',
                                         '--reason', 'Start'], capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout)
                expected = text.replace(value, value.replace('Ready', 'In Progress'), 1)
                self.assertEqual(self.ticket.read_bytes(), expected.replace('\n', '\r\n').encode())

    def test_start_requires_authority_reason_preflight_and_readiness(self):
        runs = self.root / '.sdlc'
        runs.symlink_to(self.base)
        self.transition('In Progress', 'Start delivery', '--authorize', '--preflight', error='unsafe_path')
        runs.unlink()
        self.transition('In Progress', 'Start delivery', '--preflight', error='authorization_required')
        self.transition('In Progress', '  ', '--authorize', '--preflight', error='authorization_required')
        self.transition('In Progress', 'Start delivery', '--authorize', error='preflight_required')
        self.ticket.write_text(self.ticket.read_text().replace('[x]', '[ ]', 1))
        self.transition('In Progress', 'Start delivery', '--authorize', '--preflight', error='invalid_ticket')

    def test_block_and_resume_preserve_existing_edits_and_recheck_readiness(self):
        edited = self.ticket.read_text().replace('epic:', 'epic:  # standalone\npriority: high')
        edited += '\n## Notes\nOperator’s local example:\nstatus: Ready\n'
        self.ticket.write_bytes(edited.replace('\n', '\r\n').encode())
        self.transition('In Progress', 'Start delivery', '--authorize', '--preflight')
        blocker = 'Waiting for sandbox access'
        self.transition('Blocked', blocker, '--authorize', error='blocker_missing')
        with self.ticket.open('ab') as note:
            note.write(f'- {blocker}\r\n'.encode())
        self.transition('Blocked', blocker, '--authorize')
        self.transition('In Progress', 'Sandbox granted', '--authorize', error='preflight_required')
        blocked = self.ticket.read_bytes()
        self.ticket.write_bytes(blocked.replace(b'[x]', b'[ ]', 1))
        self.transition('In Progress', 'Sandbox granted', '--authorize', '--preflight', error='invalid_ticket')
        self.ticket.write_bytes(blocked + b'- Sandbox granted by Sam\r\n')
        self.transition('In Progress', 'Sandbox granted', '--authorize', '--preflight')

    def test_patch_text_is_reported_by_readiness_and_refused_when_blocking(self):
        # #183: a blocker note written from a diff kept its markers, and the ticket still reached Done (ADR-039).
        self.ticket.write_text(self.ticket.read_text() + '\n## Notes\n+- Pasted from a diff\n+\n')
        checked = self.validate('ticket', 'DEM-T-001')
        self.assertTrue(any("'+- Pasted from a diff'" in text for text in checked['judgment_required']), checked)
        self.transition('In Progress', 'Start delivery', '--authorize', '--preflight')  # Read as recorded.
        blocker = 'Waiting for sandbox access'
        with self.ticket.open('a') as note:
            note.write(f'- {blocker}\n')
        self.transition('Blocked', blocker, '--authorize', error='patch_text')
        fenced = '```diff\n+- Pasted from a diff\n+\n```\n'  # A fence at the margin is no way out (ADR-039).
        self.ticket.write_text(self.ticket.read_text().replace('+- Pasted from a diff\n+\n', fenced))
        self.transition('Blocked', blocker, '--authorize', error='patch_text')
        indented = '- Pasted:\n\n  ```diff\n  +- Pasted from a diff\n  +\n  ```\n'
        self.ticket.write_text(self.ticket.read_text().replace(fenced, indented))
        self.transition('Blocked', blocker, '--authorize')

    def test_block_when_intake_is_unconfirmed_or_missing(self):
        self.transition('In Progress', 'Start delivery', '--authorize', '--preflight')
        original = self.intake.read_text()
        self.intake.write_text(original.replace('Interpretation status: Confirmed',
                                                'Interpretation status: Unconfirmed'))
        blocker = 'Intake confirmation is unavailable'
        with self.ticket.open('a') as note:
            note.write(f'\n## Blocker\n- {blocker}\n')
        self.transition('Blocked', blocker, '--authorize')
        self.transition('In Progress', 'Resume delivery', '--authorize', '--preflight', error='invalid_intake')
        self.intake.write_text(original)
        self.transition('In Progress', 'Resume delivery', '--authorize', '--preflight')
        self.intake.unlink()
        self.transition('Blocked', blocker, '--authorize')
        self.transition('In Progress', 'Resume delivery', '--authorize', '--preflight', error='invalid_ticket')

    def test_cannot_skip_start_repeat_it_or_close_without_verified_manifest(self):
        for target in ('Blocked', 'Done'):
            with self.subTest(target=target):
                self.transition(target, 'Skip start', '--authorize', error='invalid_transition')
        self.transition('In Progress', 'Start delivery', '--authorize', '--preflight')
        self.transition('In Progress', 'Restart', '--authorize', '--preflight', error='invalid_transition')
        self.transition('Done', 'Delivery complete', '--authorize', error='closure_required')
        manifest = self.base / 'closure.json'
        manifest.write_text('{"ticket": "DEM-T-001", "mode": "light"}')
        self.transition('Done', 'Delivery complete', '--authorize', '--manifest', manifest,
                        error='invalid_closure')
