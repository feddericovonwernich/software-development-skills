"""One answer about an intake's text, whichever command asks (ADR-046).

tests/planning/test_confirmation_model.py covers which text counts. Here a few states pass through all the commands that act on the
answer, so that none of them reads the ledger or the note in its own way.
"""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.permissions import PermissionsFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _confirmations, _intake_pin, _planning_merge, publish
from factorylib.core import Failure


class IntakeSurfacesTest(PermissionsFixture):
    def prepare(self):
        self.start()
        self.intake = self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'
        self.ledger = self.root / '.git/software-factory/v1/intakes/demo'
        self.opened = dict(factory_run=str(self.factory), planning_root=str(self.root), ticket=self.ticket, delivery_root=str(self.base),
                           ticket_run='brief')

    def started(self):
        """Whether a delivery that begins now would be pinned."""
        with _intake_pin.settled(self.opened, dict(path='note'), 'DEM-R-001') as (pin, _):
            return pin['state'] == 'pinned'

    def merged(self):
        """Whether a delivery pinned to the text of the note as it is may be merged."""
        raw = self.intake.read_bytes()
        text = _confirmations.seen(self.intake, raw)
        pin = dict(id='DEM-R-001', state='pinned', sha256=text['text_sha256'], text=f"intake-{text['text_sha256']}.md")
        with patch.object(publish, 'read_brief', return_value=(dict(intake=pin), '')), \
                patch.object(publish, 'pinned_text', return_value=text['text']):
            return publish._intake(SimpleNamespace(opened=self.opened, planning=self.root)) == []

    def surfaces(self):
        yield 'permission check', lambda: self.verdict('next-ticket', ticket=self.ticket) == 'allowed'
        yield 'start', self.started
        yield 'ticket merge', self.merged
        yield 'planning merge', lambda: _planning_merge._intake(
            self.root, 'demo', self.intake, self.intake.read_bytes())['answer'] == 'confirmed'

    def expect(self, answer):
        self.assertEqual(self.cli('intake', 'validate', 'demo', 'DEM-R-001')['confirmation']['answer'], answer)
        for name, holds in self.surfaces():
            with self.subTest(surface=name, answer=answer):
                self.assertEqual(holds(), answer == 'confirmed')

    def test_every_command_gives_the_same_answer(self):
        original = self.intake.read_text()
        self.expect('confirmed')
        for before, after, answer in (
                ('planning chat 17', 'planning chat 18', 'confirmed'), ('decomposition): DEM-T-001', 'decomposition): DEM-T-002', 'confirmed'),
                ('Sam and Jo', 'Sam', 'confirmed'), ('Local summary', 'Local summary and receipts', 'changed'),
                ('Traceability Plan:', 'Traceability Plan: also receipts', 'changed'),
                ('Readiness for Decomposition:', 'Security:\n- None.\n\nReadiness for Decomposition:', 'changed')):
            self.assertIn(before, original)
            self.intake.write_text(original.replace(before, after, 1))
            self.expect(answer)
        self.intake.write_text(original.replace('Local summary', 'Local summary and receipts', 1))
        self.confirm()
        self.expect('confirmed')
        self.intake.write_text(original)  # The text confirmed before does not come back by itself.
        self.expect('changed')
        self.confirm()
        self.withdraw_intake()
        self.expect('withdrawn')
        for event in self.ledger.glob('event-*'):
            event.unlink()
        self.expect('unconfirmed')

    def test_a_note_that_cannot_be_read_is_confirmed_for_nobody(self):
        self.intake.write_text(self.intake.read_text().replace('entity: request-intake', 'entity: [request-intake'))
        for name, holds in self.surfaces():
            with self.subTest(surface=name):
                if name == 'planning merge':
                    self.assertEqual(_planning_merge._intake(self.root, 'demo', self.intake, self.intake.read_bytes()), 'unreadable')
                    continue
                with self.assertRaises((Failure, AssertionError)):
                    holds()

    def test_a_damaged_ledger_stops_every_command(self):
        event = self.ledger / 'event-000001.json'
        event.chmod(0o600)
        event.write_text('{}')
        for command in (('intake', 'validate', 'demo', 'DEM-R-001'), ('permission', 'check', 'next-ticket', 'demo', '--ticket', self.ticket)):
            self.cli(*command, status=1, violation='invalid_confirmations')
        for name, holds in list(self.surfaces())[1:]:
            with self.subTest(surface=name), self.assertRaises(Failure) as caught:
                holds()
            self.assertEqual(caught.exception.code, 'invalid_confirmations')


if __name__ == '__main__':
    unittest.main()
