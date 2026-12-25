import json
from operator import itemgetter
import os
from pathlib import Path
from unittest.mock import patch

from support import question
from support import run_layout as layout
from support.checkout_access import CheckoutAccessFixture
from support.permission_ledger import record_grant
from support.vault import INTAKE, TICKET, ticket_project


class CheckoutAccessTest(CheckoutAccessFixture):
    def test_dispatch_uses_only_the_assigned_pin_and_planning_checkout(self):
        self.record.parent.mkdir()
        dispatch = question.QuestionFixture.dispatch(self, 1)
        pin = self.paths('pin', layout.RUN, layout.TICKET, self.worktree, '--factory-run', self.factory)
        original = self.record.read_bytes()
        init = ('run', 'init', layout.RUN, layout.TICKET, '--owner', 'worker-1')
        self.cli(*init, status=1, violation='invalid_layout')  # even outside the launch session
        with patch.dict(os.environ, self.env):
            self.cli(*init, status=1, violation='dispatch_identity')
            self.cli(*init, '--record', self.factory, status=1, violation='dispatch_identity')
            self.cli('run', 'inspect', self.record, '--attempt', '2', status=1, violation='dispatch_identity')
            self.paths('pin', 'other', layout.TICKET, self.worktree, failure='already assigned')
            self.assertFalse(Path(pin['ticket_run']).exists())
            self.assertFalse((Path(pin['delivery_root']) / 'layout.json').exists())
            access = self.cli('run', 'inspect', self.record)['access']
            self.assertEqual(access['dispatch'], str(dispatch))
            self.assertEqual(access['planning']['root'], str(self.planning))
            self.assertEqual(access['delivery']['root'], str(self.worktree))
            self.assertIn('ticket transition', access['planning']['operations'])
            self.assertIn('assignment block-ticket', access['delivery']['operations'])
            self.assertEqual(access['planning']['writes']['outcome'], str(self.record.parent / 'outcome-01.md'))
            self.assertEqual(access['planning']['writes']['feedback'], str(self.factory.parent.parent / 'feedback/ticket-1.md'))
            self.assertEqual(self.cli(*init, '--record', self.record)['access'], access)
            self.assertEqual(self.record.read_bytes(), original)
            self.cli('ticket', 'validate', 'demo', layout.TICKET, status=1, violation='invalid_layout')
            self.root = self.planning
            self.cli('ticket', 'validate', 'demo', 'OTHER', status=1, violation='dispatch_identity')
            self.cli('project', 'init', 'other', '--name', 'Other', '--key', 'OTH', '--workspace', self.root,
                     status=1, violation='dispatch_identity')
            for domain, extra in [('ticket', ['--type', 'T']), ('intake', [])]:
                self.cli(domain, 'create', 'demo', 'Unassigned', '--authority', self.root, '--compatible',
                         *extra, status=1, violation='dispatch_identity')
            body = self.root / 'question.md'
            body.write_text('Which base?')
            scope = (self.factory, layout.RUN, layout.TICKET)
            args = ('--assignment', 'ticket-1', '--body', body)
            question.QuestionFixture.dispatch(self, 2)
            with patch.dict(os.environ, SOFTWARE_FACTORY_ASSIGNMENT_ID='ticket-2',
                            SOFTWARE_FACTORY_WORKER_NAME='worker-2', SOFTWARE_FACTORY_ATTEMPT='2'):
                self.cli('question', 'create', *scope, '--writer', 'worker-1', *args,
                         status=1, violation='dispatch_identity')
                self.assertFalse((self.record.parent / 'question-01.md').exists())
            self.cli('question', 'create', *scope, '--writer', 'worker-1', *args)
            self.cli('question', 'answer', *scope, '1', '--writer', 'factory', *args, status=1, violation='dispatch_identity')
            self.assertFalse((self.record.parent / 'answer-01.md').exists())

    def test_first_dispatch_uses_ready_original_and_only_linked_launchers(self):
        self.root = self.planning
        folder = ticket_project(self.root)
        (folder / 'intakes').mkdir()
        # Scheduling must resolve the same filename-only intake ID as ticket readiness.
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE.replace('Request Intake ID: DEM-R-001\n', ''))
        ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(TICKET)
        manifest = self.root / 'selection.json'
        selection = dict(id='DEM-T-001', project='demo', active=False, pi_authorized=False,
                         dependencies=[], writes=[], effects=[])
        manifest.write_text(json.dumps(dict(limit=1, tickets=[selection], holds=[])))
        body = self.root / 'scope.md'
        body.write_text('Implement the approved local summary and verify it offline.')
        args = ('assignment', 'prepare-ticket', 'demo', 'DEM-T-001', '--manifest', manifest, '--body', body,
                '--branch', 'delivery', '--base', 'HEAD')
        owner = dict(SOFTWARE_FACTORY_RUN_ID=layout.RUN, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                     HERDR_ENV='1', HERDR_WORKSPACE_ID='w1T', HERDR_PANE_ID='w1T:pA',
                     SOFTWARE_FACTORY_TICKET_ID='', SOFTWARE_FACTORY_WORKER_NAME='')
        with patch.dict(os.environ, owner):
            self.cli(*args, status=1, violation='schedule_owner')
            self.cli('schedule', 'acquire')
            ticket.write_text(TICKET.replace('status: Ready', 'status: Draft'))
            self.cli(*args, status=1, violation='invalid_ticket')
            ticket.write_text(TICKET)
            self.cli(*args, status=1, violation='ticket_not_eligible')
            self.git('add', 'obsidian-vault')
            self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'plan')
            self.assertEqual(self.cli('schedule', 'inspect', manifest)['eligible'], ['DEM-T-001'])
            ticket.write_text(TICKET + '\nNew scope')
            self.cli(*args, status=1, violation='ticket_not_eligible')
            ticket.write_text(TICKET)
            self.cli(*args, status=1, violation='permission_required')
            record_grant(self.root, layout.RUN, ['DEM-T-001'], 'next-ticket')
            prepared = self.cli(*args)
            self.assertEqual(prepared, self.cli(*args))
            # An earlier release's preparation replays under the names it recorded, never new ones (ADR-044).
            dispatch = Path(prepared['dispatch'])
            saved, mode = dispatch.read_bytes(), dispatch.stat().st_mode
            claim = Path(str(dispatch) + '.launch.json')
            claim.write_text('{}')
            self.cli(*args, status=1, violation='launch_conflict')
            claim.unlink()
            dispatch.chmod(0o600)
            dispatch.write_bytes(saved.replace(f"orchestrator: {prepared['orchestrator']}\n".encode(), b'orchestrator: original\n')
                                 .replace(f"assignment: {prepared['assignment']}\n".encode(), b'assignment: original-01\n'))
            self.assertEqual(itemgetter('orchestrator', 'assignment')(self.cli(*args)), ('original', 'original-01'))
            dispatch.write_bytes(saved)
            dispatch.chmod(mode)
            body.write_text('Different scope')
            self.cli(*args, status=1, violation='original_mismatch')
        self.root = self.worktree
        inspect = ('assignment', 'inspect-ticket', self.factory, layout.RUN, 'DEM-T-001', '--attempt', '1')
        self.cli(*inspect, status=1, violation='invalid_factory_run')
        with patch.dict(os.environ, owner):
            self.assertEqual(self.cli(*inspect, '--launch'), prepared)
            with patch.dict(os.environ, HERDR_PANE_ID='w1T:pB'):
                self.cli(*inspect, '--launch', status=1, violation='schedule_owner')
            self.root = self.planning
            self.cli('schedule', 'release')
            self.cli(*inspect, '--launch', status=1, violation='schedule_owner')
            self.assertEqual(self.cli(*inspect), prepared)
            dispatch.chmod(0o600)
            dispatch.write_bytes(saved.replace(b'---\n', b'---\nanswer_binding: {}\n', 1))
            self.cli(*inspect, status=1, violation='dispatch_identity')
            dispatch.write_bytes(saved.replace(f'repository: {self.planning}\n'.encode(), b'repository: null\n'))
            self.cli(*inspect, status=1, violation='dispatch_identity')
            dispatch.write_bytes(saved)
            dispatch.rename(dispatch.with_suffix('.saved'))
            self.cli(*inspect, status=1, violation='dispatch_missing')
        self.assertEqual(prepared['planning_root'], str(self.planning))
        self.assertEqual(prepared['outcome'], str(self.factory.parent / 'DEM-T-001/outcome-01.md'))
        self.root = self.base / 'unrelated'
        self.git('init', '-q', self.root)
        self.cli(*inspect, '--launch', status=1, violation='dispatch_identity')

    def test_standalone_pin_is_not_a_factory_locator(self):
        record = self.paths('pin', layout.RUN, layout.TICKET, self.worktree, '--planning-root', self.planning)['record']
        args = ('run', 'init', layout.RUN, layout.TICKET, '--record', record)
        with patch.dict(os.environ, {**self.env, 'SOFTWARE_FACTORY_DELIVERY_RECORD': record}):
            self.cli(*args, status=1, violation='invalid_layout')
            del os.environ['SOFTWARE_FACTORY_DELIVERY_RECORD']
            self.cli('run', 'init', 'another', layout.TICKET, status=1, violation='dispatch_identity')
        access = self.cli(*args)['access']
        self.assertEqual(access['planning']['root'], str(self.planning))
        self.assertNotIn('outcome', access['planning']['writes'])
