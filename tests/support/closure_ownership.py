"""Replay owners: tracked tickets whose owner must replay, and blocked factory runs."""
import json
from pathlib import Path
import subprocess

import yaml

from support import factory_process
from support.cli import FACTORY
from support.closure_reviews import ClosureReviews
from support.handoff import digest, metadata
from support.permission_ledger import record_confirmation
from support.vault import TICKET, INTAKE, ticket_project


class ClosureOwnership(ClosureReviews):
    def owner_review(self, ticket, rounds, mode, role, **options):
        review = rounds[-1]
        path = Path(review['path'])
        brief = self.delivery / 'ticket-run.md'
        owner = metadata(brief)['owner']
        prepare = ('dispatch', 'prepare', path, role, '--assignment', 'owner',
                   '--attempt', '1', '--body', self.root / 'body.md')
        pending = self.factory(*prepare)
        self.assertNotEqual(pending['writer'], owner)  # ADR-044: the factory never names the owner as a writer.

        # A dispatch a former release prepared for the owner itself: name the brief's owner after its writer.
        pinned = brief.read_bytes()

        def conflicting(writer):
            brief.write_bytes(pinned.replace(f'owner: {owner}\n'.encode(), f'owner: {writer}\n'.encode()))
        conflicting(pending['writer'])
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'],
                     status=1, violation='review_independence')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        brief.write_bytes(pinned)
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--never-launched', '--reason', 'Conflict')
        original = self.publish(path, role, self.final[1], attempt=2, accept=False, reserve=True)
        writer = metadata(original.with_name('dispatch.md'))['writer']
        accept = ('handoff', 'accept', path, role + '-2', '2', '--writer', writer, '--digest', digest(original))
        conflicting(writer)
        self.factory(*accept, status=1, violation='review_independence')
        brief.write_bytes(pinned)
        self.factory(*accept)
        conflicting(writer)
        self.owner = writer  # Only the owner the brief names writes its report.
        self.factory('review', 'check', path, '--binding', review['binding'], status=1, violation='review_independence')
        self.gate(review, 1)
        self.check(mode, rounds, replay_required=False, status=1, **options)
        self.done(ticket, 1)

    def require_owner_replay(self, owner):
        ticket, intake = self.tracked('Delivery', owner)
        self.assertTrue(metadata(self.delivery / 'ticket-run.md')['planning']['replay_required'])
        route = ('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        self.factory(*route, '--checklist', status=1, violation='invalid_route')
        self.assertTrue(self.factory(*route)['route']['replay_required'])
        final = self.review('final', mode='light')
        self.gate(final)
        self.check('light', [final], replay_required=False, status=1)
        self.done(ticket, 1)
        self.check('light', [final], status=1)
        self.done(ticket, 1)
        pinned = intake.read_bytes()
        intake.write_text(INTAKE.replace('DEM-T-001', 'DEM-T-002'))
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_route')
        self.done(ticket, 1)
        intake.write_bytes(pinned)
        replay = self.retain('replay.log', f'{self.head} demo: empty run displayed zero\n')
        self.final[0]['evidence'].append(replay)
        self.checks.append(dict(name='replay', status='passed', revision=self.head, evidence=replay['path']))
        renewed = self.review('final', mode='light', number=3, role='verifier', reserve=True,
                              inputs=(self.final[0], replay), approve=False)
        self.approve_round(renewed['path'], replay, reserve=True)
        self.check('light', [renewed])
        self.done(ticket, 0)

    def blocked_factory(self, mode='light'):
        """A factory-owned ticket in progress. A light route opens final/1; a full one only captures inputs, and its
        first review records the route."""
        # A new delivery pin explicitly associates a different Git repository.
        planning = self.root / 'planning'
        folder = ticket_project(planning)
        subprocess.run(['git', 'init', '-q'], cwd=planning, check=True)
        (planning / '.gitignore').write_text('.sdlc/orchestrations/\n')
        index = planning / '.sdlc/orchestrations/run-2/factory/factory-run.md'
        index.parent.mkdir(parents=True)
        index.write_text('# Factory run\n')
        (folder / 'intakes').mkdir()
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
        ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(TICKET + '\n## Notes\nWaiting for verification\n')
        directory = index.parent / 'DEM-T-001'
        directory.mkdir()
        branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=self.root, text=True).strip()

        def assignment(attempt, owner, **extra):
            dispatch = directory / ('ticket-dispatch.md' if attempt == 1 else f'ticket-dispatch-{attempt:02}.md')
            fields = dict(run='run-2', ticket='DEM-T-001', assignment=f'ticket-{attempt}', attempt=attempt,
                          writer='factory', orchestrator=owner, factory_run=str(index), repository=str(self.root),
                          record=str(directory / 'delivery.json'), outcome=str(directory / f'outcome-{attempt:02}.md'),
                          branch=branch, base=self.base, **extra)
            dispatch.write_text('---\n' + yaml.safe_dump(fields) + '---\nDeliver summary counts.\n')
            return dispatch

        record_confirmation(planning, ['DEM-T-001'])
        original = assignment(1, 'original')
        self.owner = 'original'
        pin = self.factory('run', 'init', 'run-2', 'DEM-T-001', '--factory-run', index, '--owner', self.owner)
        self.record, self.delivery = Path(pin['record']), Path(pin['delivery_root'])
        if mode == 'light':
            self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present',
                         '--replay-required', '--reason', 'Replay owner')
            self.round = Path(self.factory('round', 'create', self.record, 'final', '1', '--mode', 'light',
                                           '--binding', 'a' * 64, '--decision', 'Capture baseline')['round'])
        else:
            self.round = Path(self.factory('round', 'create', self.record, 'inputs', '1',
                                           '--binding', 'a' * 64, '--decision', 'Capture inputs')['round'])
        def transition(target, status=0):
            flags = ['--preflight'] if target == 'In Progress' else ['--manifest', self.root / 'closure.json'] if target == 'Done' else []
            result = factory_process.run([FACTORY, '--root', planning, 'ticket', 'transition', 'demo', 'DEM-T-001',
                                     '--authorize', '--reason', 'Waiting for verification' if target == 'Blocked' else 'Verified',
                                     '--to', target, *flags], capture_output=True)
            self.assertEqual(result.returncode, status, result.stdout)
        transition('In Progress')
        blocked = self.delivery / 'final-verification-report.md'
        claim = Path(str(original) + '.launch.json')
        outcome = directory / 'outcome-01.md'
        claim.write_text(json.dumps(dict(dispatch=str(original), record=str(self.record),
                                         name=self.owner, outcome=str(outcome))))
        self.block_body = self.root / 'verification.md'
        self.block_body.write_text('Waiting for verification. Reconcile the missing baseline before retrying.\n')
        self.block = ('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.block_body)
        return planning, ticket, original, blocked, outcome, assignment, transition

    def block_for_unconfirmed_replay(self, transition):
        transition('Blocked', status=1)
        self.factory(*self.block, status=1, violation='recovery_required')
        self.factory('hold', 'record', self.record, 'unconfirmed-replay', '--effect', 'demo')
        transition('Blocked')
        handoff = self.factory(*self.block)
        proof = self.retain('replay-resolution.log', 'No submission occurred')
        self.factory('hold', 'resolve', self.record, 'unconfirmed-replay', '--authorized',
                     '--evidence', proof['path'], '--sha256', proof['sha256'])
        return handoff
