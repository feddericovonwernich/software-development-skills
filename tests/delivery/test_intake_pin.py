"""A delivery is built from the confirmed text that its brief pins, and does no work before (ADR-046)."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support import run_layout
from support.continuity import agent, bind
from support.delegation import NAME, Delegating
from support.handoff import digest, metadata
from support.permissions import PermissionsFixture
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _intake_pin, ticket
from factorylib.delivery import ticket as model

DIGEST = 'a' * 64


class BriefIntakeTest(unittest.TestCase):
    def test_a_brief_from_before_is_not_one_that_waits(self):
        pending, pinned = model.pending_intake('R'), model.pinned_intake('R', DIGEST)
        self.assertIsNone(model.brief_intake({}))
        self.assertIsNone(model.require_pinned_intake({}, 'work'))
        self.assertEqual(model.require_pinned_intake(dict(intake=pinned), 'work'), pinned)
        refuses(self, 'intake_pending', model.require_pinned_intake, dict(intake=pending), 'work')
        for damaged in (None, {}, 'R', dict(id='R'), dict(pending, id=''), dict(pending, sha256=DIGEST), dict(pinned, sha256='x'), model.pinned_intake('R', 'x'),
                        dict(pinned, text='other.md'), dict(pinned, state='pending')):
            refuses(self, 'invalid_brief', model.brief_intake, dict(intake=damaged))

    def test_only_a_waiting_delivery_without_rounds_is_pinned(self):
        self.assertEqual(model.require_pinnable(model.pending_intake('R'), {}), 'R')
        self.assertIsNone(model.require_pinnable(model.pinned_intake('R', DIGEST), {}))
        refuses(self, 'intake_unpinned', model.require_pinnable, None, {})
        refuses(self, 'invalid_brief', model.require_pinnable, model.pending_intake('R'), dict(rounds=['x']))

    def test_an_adoption_names_its_intake_and_an_older_one_pinned_its_bytes(self):
        now = dict(path='p', project='q', branch='b', intake='R')
        self.assertTrue(model.same_planning(now, now))
        self.assertFalse(model.same_planning(now, dict(now, intake='S')))
        older = dict(path='p', project='q', branch='b', source='bytes')
        self.assertTrue(model.same_planning(older, now))
        for key in ('path', 'project', 'branch'):
            self.assertFalse(model.same_planning(older, {**now, key: 'x'}))
        self.assertFalse(model.same_planning(older, dict(now, restart='r')))


class IntakePinTest(Delegating, PermissionsFixture):
    def prepare(self):
        self.prepared_ticket = self.start()
        self.pinned = self.cli(*self.pin)
        self.record = Path(self.pinned['record'])
        self.folder = self.root / 'obsidian-vault/tickets-system/demo'
        self.intake, self.note = self.folder / 'intakes/DEM-R-001-run-summary.md', self.folder / 'tickets/DEM-T-001-run-summary.md'
        self.claim = Path(self.pinned['dispatch'] + '.launch.json')
        self.claim.write_text(json.dumps(dict(dispatch=self.pinned['dispatch'], record=str(self.record), name=self.orchestrator,
                                              outcome=self.pinned['outcome'], dispatch_sha256=self.pinned['dispatch_sha256'])))
        bind(self.pinned['dispatch'], 'w2:p1', 'ticket-session')
        owner = json.loads(self.snapshot.read_text())['agents'][0]
        self.observe(owner, agent('w2:p1', 'ticket-session', 'original', 'done', self.worktree))

    def work(self, *args, **kwargs):
        with patch.object(self, 'root', self.worktree):
            return self.cli(*args, **kwargs)

    def begin(self, **kwargs):
        opened = self.work('run', 'init', self.run_id, self.ticket, '--factory-run', self.factory, '--owner', self.orchestrator, **kwargs)
        if not kwargs:
            self.delivery = Path(opened['delivery_root'])
        return opened

    def as_owner(self, attempt=1, name=None, assignment=None):
        return patch.dict(os.environ, {'SOFTWARE_FACTORY_' + key: value for key, value in dict(
            COMPONENT='ticket_orchestrator', RUN_ID=self.run_id, TICKET_ID=self.ticket, DELIVERY_RECORD=str(self.record),
            WORKER_NAME=name or self.orchestrator, ASSIGNMENT_ID=assignment or self.prepared_ticket['assignment'], ATTEMPT=str(attempt)).items()})

    def pin_intake(self, owner=(), **kwargs):
        with self.as_owner(*owner):
            return self.work('run', 'pin-intake', self.record, **kwargs)

    def round(self, **kwargs):
        return self.work('round', 'create', self.record, 'inputs', '1', '--binding', DIGEST, '--decision', 'Capture', **kwargs)

    def brief(self):
        return metadata(self.delivery / 'ticket-run.md')

    def test_a_confirmed_text_is_pinned_at_the_start_and_never_changes(self):
        opened = self.begin()
        pin = self.brief()['intake']
        self.assertEqual((pin['id'], pin['state'], opened['intake']['confirmation']['answer']), ('DEM-R-001', 'pinned', 'confirmed'))
        self.assertEqual(digest(self.delivery / pin['text']), pin['sha256'])
        self.assertIn('Local summary', (self.delivery / pin['text']).read_text())
        self.assertEqual(metadata(Path(self.pinned['dispatch']))['intake'], dict(id='DEM-R-001'))
        before = (self.delivery / 'ticket-run.md').read_bytes()  # A start that is repeated keeps the brief it has.
        self.work('run', 'init', self.run_id, self.ticket, '--record', self.record, '--owner', self.orchestrator, status=1)
        self.assertEqual((self.delivery / 'ticket-run.md').read_bytes(), before)
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[dict(self.item, project='other')], holds=[])))
        self.cli(*self.first_dispatch(), status=1, violation='invalid_manifest')
        self.round()
        self.intake.write_text(self.intake.read_text().replace('Local summary', 'Local summary and receipts'))
        self.confirm()
        self.pin_intake()
        self.assertEqual(self.brief()['intake'], pin)

    def by_delegate(self):
        self.name_delegate('intakes')
        request = self.ask_to_confirm('DEM-R-001')
        for ask in request['asks']:
            self.pick(ask['html'])
        self.confirm_apply(request)

    def names_the_delegate(self):
        """The brief says that a delegate confirmed the text, what that never allows, and not who it was."""
        text = (self.delivery / 'ticket-run.md').read_text()
        self.assertTrue(self.brief()['intake']['delegate'])
        self.assertIn("which the owner's delegate confirmed. A new account, key or live service", text)
        self.assertNotIn(NAME, text)
        self.round()

    def test_a_brief_says_when_a_delegate_confirmed_its_text(self):
        self.intake.write_text(self.intake.read_text().replace('Local summary', 'Local summary and receipts'))
        self.by_delegate()
        self.begin()
        self.names_the_delegate()

    def test_a_brief_that_waited_says_it_too(self):
        self.intake.write_text(self.intake.read_text().replace('Local summary', 'Local summary and receipts'))
        self.begin()
        self.assertEqual(self.brief()['intake']['state'], 'pending')
        self.by_delegate()
        self.pin_intake()
        self.names_the_delegate()

    def test_a_delivery_that_waits_does_no_work_until_the_owner_confirms_the_text(self):
        self.withdraw_intake()
        started = ('ticket', 'transition', 'demo', self.ticket, '--to', 'In Progress', '--preflight', '--authorize', '--reason', 'Start')
        run_layout.RunLayoutFixture.layout(self, 'pin', self.run_id, self.ticket, str(self.worktree), '--factory-run', str(self.factory))
        self.cli(*started, status=1, violation='brief_missing')  # Only the brief says what it is built from.
        opened = self.work('run', 'init', self.run_id, self.ticket, '--record', self.record, '--owner', self.orchestrator)
        self.delivery = Path(opened['delivery_root'])
        self.assertEqual(opened['intake']['confirmation']['answer'], 'withdrawn')
        self.assertEqual(self.brief()['intake'], dict(id='DEM-R-001', state='pending'))
        self.round(status=1, violation='intake_pending')
        self.grant('decide', tickets=[self.ticket])
        with self.as_owner():
            self.work('decision', 'record', self.record, '--question', 'Which', '--adr', 'docs/adr-1.md', status=1, violation='intake_pending')
        self.work('run', 'pin-intake', self.record, status=1, violation='dispatch_identity')  # Only the ticket's owner pins.
        self.cli(*started, status=1, violation='intake_pending')
        route = ('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Small')
        self.work(*route, status=1, violation='intake_pending')  # It would rest on requirements that can still change.
        self.pin_intake(status=1, violation='confirmation_required')
        # The owner corrects it, which can also name another replay owner; no round rests on the earlier one.
        self.intake.write_text(self.intake.read_text().replace('Local summary', 'Local summary and receipts')
                               .replace('decomposition): DEM-T-001', 'decomposition): DEM-T-009'))
        self.confirm()
        self.pin_intake()
        brief = self.brief()
        self.assertIn('receipts', (self.delivery / brief['intake']['text']).read_text())
        self.assertEqual(brief['planning']['replay_owner'], 'DEM-T-009')
        self.assertIn(digest(self.delivery / 'ticket-run.md'), json.dumps(self.cli('archive', 'inspect', self.run_id)))
        self.work(*route)
        self.round()
        self.cli(*started)

    def test_the_owners_no_ends_it_as_any_blocked_ticket_and_its_replacement_pins_later(self):
        self.withdraw_intake()
        self.begin()
        self.work('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                  '--decision', 'The owner has not confirmed the intake')
        self.confirm()
        self.pin_intake(status=1)  # The handoff is about the brief as it is.
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)
        saved = self.root / 'reconciled.json'
        self.save(saved, *self.reconcile)
        # The correction may also move the replay to another ticket: nothing rests on the first requirements.
        self.intake.write_text(self.intake.read_text().replace('decomposition): DEM-T-001', 'decomposition): DEM-T-009'))
        self.git('commit', '-qam', 'Correct the intake')
        replaced = self.save(self.prepared, 'assignment', 'prepare-replacement', self.ticket, '--reconciliation', saved,
                             '--manifest', self.manifest, '--body', self.body)
        self.cli(*self.pin)
        self.work('run', 'handover', self.record, '--owner', replaced['orchestrator'], '--attempt', '2',
                  '--dispatch-sha256', replaced['sha256'])
        self.assertEqual(self.brief()['intake']['state'], 'pending')
        self.pin_intake(status=1, violation='dispatch_identity')  # The first owner is not its owner any more.
        self.pin_intake(owner=(2, replaced['orchestrator'], replaced['assignment']))
        self.assertEqual(self.brief()['intake']['state'], 'pinned')

    def test_the_ticket_must_be_there_and_name_the_same_intake_until_the_pin(self):
        original = self.note.read_text()
        self.intake.with_name('DEM-R-002-other.md').write_text(self.intake.read_text().replace('DEM-R-001', 'DEM-R-002'))
        self.confirm('DEM-R-002')
        self.note.unlink()
        self.begin(status=1, violation='intake_unknown')
        self.note.write_text(original.replace('DEM-R-001-run-summary', 'DEM-R-002-other'))
        self.delivery = Path(self.work('run', 'init', self.run_id, self.ticket, '--record', self.record, '--owner', self.orchestrator)['delivery_root'])
        self.assertEqual(self.brief()['intake'], dict(id='DEM-R-001', state='pending'))
        self.pin_intake(status=1, violation='confirmation_required')  # Another intake is never pinned.
        self.note.write_text(original)
        moved = self.note.rename(self.note.with_name('DEM-T-001-another.md'))
        self.pin_intake(status=1, violation='invalid_route')
        moved.rename(self.note)
        self.pin_intake()
        self.assertEqual(self.brief()['intake']['state'], 'pinned')

    def test_a_start_that_cannot_wait_for_the_owner_needs_a_confirmed_intake_with_an_id(self):
        original = self.intake.read_text()
        opened = dict(factory_run=str(self.factory), planning_root=str(self.root), ticket=self.ticket, delivery_root=str(self.base))
        planning = ticket.planning_requirements(opened)
        with _intake_pin.settled(opened, planning, None, assigned=False) as (pin, _):
            self.assertEqual(pin['state'], 'pinned')
        self.withdraw_intake()
        refuses(self, 'confirmation_required', _intake_pin.settled(opened, planning, None, assigned=False).__enter__)
        self.confirm()
        # A dispatch of an earlier release does not name its intake.
        self.intake.rename(self.intake.with_name('other.md')).write_text(original.replace('ID: DEM-R-001', 'ID:'))
        self.note.write_text(self.note.read_text().replace('DEM-R-001-run-summary', 'other'))
        planning = ticket.planning_requirements(opened)
        for wrong in ('', ' XYZ-R-001', ' DEM-T-001'):  # The owner could confirm none of them for this project.
            self.intake.with_name('other.md').write_text(original.replace('ID: DEM-R-001', f'ID:{wrong}'))
            refuses(self, 'intake_unknown', _intake_pin.settled(opened, planning, None).__enter__)
        self.intake.with_name('other.md').write_text(original)
        with _intake_pin.settled(opened, planning, None) as (pin, _):
            self.assertEqual((pin['id'], pin['state']), ('DEM-R-001', 'pinned'))
        for moved in (dict(source=str(self.intake)), dict(replay_owner='DEM-T-009')):  # What was read before is no longer so.
            refuses(self, 'invalid_route', _intake_pin.settled(opened, {**planning, **moved}, None).__enter__)

    def test_the_requirements_that_match_the_brief_are_the_ones_that_are_kept(self):
        opened = dict(planning_root=str(self.root), ticket=self.ticket)
        seen, read = ticket.planning_requirements(opened), ticket.planning_requirements

        def moving(asked):
            found = read(asked)
            self.note.rename(self.note.with_name('DEM-T-001-another.md'))
            return found
        with patch.object(ticket, 'planning_requirements', moving):
            kept = ticket.check_planning(opened, dict(planning=seen, intake=model.pending_intake('DEM-R-001'), routes=[]))
        self.assertEqual(kept, seen)

    def test_an_interrupted_start_pins_nothing_until_its_brief_exists(self):
        publish = _intake_pin.publish

        def cut(path, text):
            publish(path, text)
            raise KeyboardInterrupt
        opened = dict(factory_run=str(self.factory), planning_root=str(self.root), ticket=self.ticket, delivery_root=str(self.base))
        planning = ticket.planning_requirements(opened)
        with patch.object(_intake_pin, 'publish', cut), self.assertRaises(KeyboardInterrupt), \
                _intake_pin.settled(opened, planning, 'DEM-R-001'):
            pass
        first, = self.base.glob('intake-*.md')
        with _intake_pin.settled(opened, planning, 'DEM-R-001') as (pin, _):  # The same text is there already.
            self.assertEqual(pin['text'], first.name)
        self.intake.write_text(self.intake.read_text().replace('Local summary', 'Local summary and receipts'))
        self.confirm()
        with _intake_pin.settled(opened, planning, 'DEM-R-001') as (pin, _):
            self.assertNotEqual(pin['text'], first.name)
        with patch.object(Path, 'read_text', side_effect=AssertionError('It judges the bytes it verified')):
            self.assertIn('receipts', _intake_pin.pinned_text(opened, pin))
        (self.base / pin['text']).chmod(0o600)
        (self.base / pin['text']).write_text('Another scope')
        refuses(self, 'intake_missing', _intake_pin.pinned_text, opened, pin)
        with self.assertRaises(Exception) as caught, _intake_pin.settled(opened, planning, 'DEM-R-001'):
            pass
        self.assertEqual(caught.exception.code, 'original_mismatch')


if __name__ == '__main__':
    unittest.main()
