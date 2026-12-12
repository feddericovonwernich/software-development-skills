import json
import subprocess
import unittest

from test_factory_cli import FACTORY
import test_factory_vault


class FactoryTransitionTest(unittest.TestCase):
    setUp = test_factory_vault.FactoryVaultTest.setUp
    snapshot = test_factory_vault.FactoryVaultTest.snapshot

    def transition(self, target, reason, *flags, error=None):
        before = self.snapshot()
        result = subprocess.run(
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

    def test_start_requires_authority_reason_preflight_and_readiness(self):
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
