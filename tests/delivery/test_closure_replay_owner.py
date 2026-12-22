"""Replay owners: who must replay a delivery, and who may not review or accept it."""
import json
from pathlib import Path
import subprocess

from support.closure import ClosureFixture
from support.handoff import digest, metadata
from support.vault import INTAKE


class ClosureReplayOwnerTest(ClosureFixture):
    def test_tracked_light_owner_cannot_accept_own_verdict(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        final = self.review('final', mode='light', approve=False, reserve=True)
        self.owner_review(ticket, [final], 'light', 'independent')

    def test_tracked_staged_owner_cannot_review_cumulative_evidence(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present',
                     '--staged', '--reason', 'Two boundaries')
        for revision in (self.base, self.first):
            text = subprocess.check_output(['git', 'show', revision + ':summary'], cwd=self.root, text=True)
            self.artifacts[revision] = self.retain(revision + '.txt', text)
        self.review('code', 'cumulative', number=1, violation='invalid_gate')
        rounds, staged = self.staged_rounds(self.review('architecture'))
        rounds.append(self.review('code', 'cumulative', number=3, approve=False))
        self.publish(Path(rounds[-1]['path']), 'fresh-b', self.final[1], reserve=True)
        self.owner_review(ticket, rounds, 'full', 'contextual-a', **staged)

    def test_delivery_owner_requires_implementation_and_replay_even_without_flag(self):
        self.require_owner_replay('DEM-T-001 (intake DEM-R-001)')

    def test_wiki_owner_with_intake_alias_requires_replay(self):
        self.require_owner_replay('[[tickets-system/demo/tickets/DEM-T-001-run-summary|Replay for DEM-R-001]]')

    def test_owner_identity_uses_registered_ticket_targets_not_aliases_or_epics(self):
        _, intake = self.tracked('Delivery', 'DEM-T-002')
        for n, (owner, required) in enumerate((
                ('[[tickets-system/demo/tickets/DEM-T-001-run-summary|Summary]]', True),
                ('[[DEM-T-001-run-summary#DEM-T-002|DEM-T-002]] (epic DEM-E-001)', True),
                ('[[DEM-T-002-other|DEM-T-001]]', False),
                ('[[DEM-R-001-intake|DEM-T-001]]', False),
                ('DEM-T-001 or [[DEM-T-002-other|DEM-R-001]]', False),
                ('DEM-T-0010', False))):
            with self.subTest(owner=owner):
                intake.write_text(INTAKE.replace('DEM-T-001', owner))
                pin = self.factory('run', 'init', f'owner-{n}', 'DEM-T-001')
                route = self.factory('run', 'route', pin['record'], '--mode', 'full', '--predecessor', 'present',
                                     '--staged', '--reason', 'Slices')
                self.assertIs(route['route']['replay_required'], required)

    def test_staged_owner_needs_replay_in_cumulative_review(self):
        ticket, _ = self.tracked('Delivery', '[[DEM-T-001-run-summary|DEM-T-002]] (intake DEM-R-001)')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'absent',
                     '--reason', 'No summary executable or broader entrypoint')
        for revision in (self.base, self.first):
            text = subprocess.check_output(['git', 'show', revision + ':summary'], cwd=self.root, text=True)
            self.artifacts[revision] = self.retain(revision + '.txt', text)
        rounds, staged = self.staged_rounds(self.review('architecture'))
        prior = staged['slice_proofs']['slice-01']['behavior_evidence']
        old_demo = self.retain('slice-demo.log', 'Only nonempty counts replayed')
        self.report(status='BLOCKED', evidence=[old_demo],
                    checks=[dict(name='replay', revision=self.first, status='passed', evidence=old_demo['path'])])
        self.final[0]['evidence'].append(old_demo)
        self.final[0]['evidence'].append(dict(path=prior, sha256=digest(self.delivery / prior)))
        rounds.append(self.review('code', 'cumulative', approve=False))
        cumulative = Path(rounds[-1]['path'])
        self.factory('dispatch', 'prepare', cumulative, 'independent', '--assignment', 'invalid',
                     '--attempt', '1', '--body', self.root / 'body.md',
                     status=1, violation='review_seats')
        self.approve_round(cumulative, self.final[1], reserve=True)
        self.gate(rounds[-1])
        self.check('full', rounds, status=1, **staged)
        self.done(ticket, 1)
        stale = dict(name='replay', status='passed', revision=self.head, evidence=prior)
        self.check('full', rounds, checks=[*self.checks, stale], status=1, **staged)
        self.done(ticket, 1)
        self.check('full', rounds, checks=[*self.checks, {**stale, 'evidence': old_demo['path']}], status=1, **staged)
        self.done(ticket, 1)
        replay = self.retain('replay.log', f'{self.head} demo: empty run displayed zero\n')
        self.checks.append(dict(name='replay', status='passed', revision=self.head, evidence=replay['path']))
        self.check('full', rounds, status=1, **staged)
        self.done(ticket, 1)
        self.final[0]['evidence'].append(replay)
        rounds[-1] = self.review('code', 'cumulative', number=3)
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        prepared = self.prepare_closure(self.checks)
        brief.write_bytes(before)  # interrupted after publishing, before linking
        self.factory('closure', 'check', prepared['manifest'], status=1)
        self.assertEqual(self.prepare_closure(self.checks), prepared)
        generated = json.loads(Path(prepared['manifest']).read_bytes())
        self.assertEqual(generated['slice_proofs'], staged['slice_proofs'])
        done = ('ticket', 'transition', 'demo', 'DEM-T-001', '--to', 'Done', '--authorize', '--reason', 'Verified',
                '--manifest', prepared['manifest'])
        recorded = ticket.read_bytes()
        ticket.write_bytes(recorded + b'\n+- Blocker: pasted from a diff\n+\n')  # #183, ADR-039.
        self.factory(*done, status=1, violation='patch_text')
        self.assertEqual(metadata(ticket)['status'], 'In Progress')
        ticket.write_bytes(recorded)
        self.factory(*done)
        self.assertEqual(metadata(ticket)['status'], 'Done')
        # Double-quoted, as Markdown formatters write it (#183).
        self.assertIn(f'verificationReportSha256: "{metadata(ticket)["verificationReportSha256"]}"\n', ticket.read_text())

    def test_preserved_light_author_cannot_review_full_code(self):
        self.review('final', mode='light', approve=False)
        light_author = metadata(self.originals['final', 'ticket'][-1])['writer']
        a, t = self.review('architecture'), self.review('tests')
        c = self.review('code', role='fixer', approve=False)
        path = Path(c['path'])
        # The factory never names Reviewer A after the light author (ADR-044); one an earlier release did is refused.
        carried = ('dispatch', 'prepare', path, 'contextual-a', '--assignment', 'carried', '--attempt', '1',
                   '--body', self.root / 'body.md')
        self.prepare_named(carried, light_author, status=1, violation='review_independence')
        self.publish(path, 'fresh-b', self.final[1])
        self.factory('review', 'check', path, '--binding', c['binding'], status=1)
        self.check('full', [a, t, c], status=1)
        self.publish(path, 'contextual-a', self.final[1], attempt=2)
        self.check('full', [a, t, c])

    def test_tracked_light_owner_cannot_accept_own_work_or_carry_it_into_full(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        path = Path(self.factory('round', 'create', self.record, 'final', '3', '--mode', 'light',
                                 '--decision', 'Implement', '--binding', 'a' * 64)['round'])
        brief = self.delivery / 'ticket-run.md'
        owner = metadata(brief)['owner']
        # The factory never names the owner as a writer (ADR-044); work an earlier release prepared for it is refused.
        for role in ('author', 'fixer', 'verifier'):
            self.prepare_named(('dispatch', 'prepare', path, role, '--assignment', role, '--attempt', '1',
                                '--body', self.root / 'summary'), owner, status=1, violation='review_independence')
        pinned = brief.read_bytes()
        alternate = pinned.replace(b'owner: orchestrator\n', b'owner: coordinator\n')
        brief.write_bytes(alternate)
        original = self.publish(path, 'author', self.final[1], accept=False, legacy_writer=owner)
        brief.write_bytes(pinned)
        dispatch = original.with_name('dispatch.md')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='review_independence')
        accept = ('handoff', 'accept', path, 'author-1', '1', '--writer', owner, '--digest', digest(original))
        self.factory(*accept, status=1, violation='review_independence')
        brief.write_bytes(alternate)
        self.factory(*accept)
        self.originals['final', 'ticket'] = [original]
        review = self.bound_review('final', 'ticket', 4, 'light', self.final[0], [original])
        self.approve_round(review, self.final[1], reserve=True)
        final = {key: metadata(review)[key] for key in ('binding', 'manifest')}
        final.update(path=str(review), revision=self.head)
        self.gate(final)
        brief.write_bytes(brief.read_bytes().replace(b'owner: coordinator\n', b'owner: orchestrator\n'))
        self.factory('run', 'resume-check', self.record, status=1)
        self.gate(final, 1)
        self.check('light', [final], replay_required=False, status=1)
        self.done(ticket, 1)
        self.bound_review('code', 'ticket', 4, 'full', self.final[0], [original], violation='review_independence')

    def test_rejected_producer_cannot_take_ownership(self):
        _, _, _, _, outcome, assignment, transition = self.blocked_factory()
        original = self.publish(self.round, 'author', self.capture_evidence(self.round), accept=False, reserve=True)
        self.factory('dispatch', 'settle', original.with_name('dispatch.md'), '--authorized', '--reject-incomplete',
                     '--writer-inactive', '--digest', digest(original), '--reason', 'Missing replay')
        self.block_for_unconfirmed_replay(transition)
        producer = metadata(original)['writer']
        replacement = assignment(2, producer, resume_outcome_sha256=digest(outcome))
        self.factory('run', 'handover', self.record, '--attempt', '2', '--owner', producer,
                     '--dispatch-sha256', digest(replacement), status=1, violation='review_independence')
