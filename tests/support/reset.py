"""Resets of a delivery with structured agents."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from support import journal
from support.continuity import StructuredHerdr, agent, bind
from support.handoff import digest, metadata
from support.retry import STRATEGY, UPGRADE, UPGRADE_REASON


class ResetFixture(StructuredHerdr, unittest.TestCase):
    fixture = journal.JournalFixture
    mode, gate = 'light', 'final'  # The decision whose author exhausts its budget, and the capability it spends.
    capability = ('upgraded', '--model', UPGRADE, *UPGRADE_REASON)
    cut = False  # Whether the strategy attempt loses its session before it publishes anything.
    works = False  # Whether the strategy attempt succeeds instead of stalling.
    handoff = True  # A case that publishes its own handoff stops on the exhausted, still In Progress objective.

    ticket = fixture.ticket

    git, cli, save = fixture.git, fixture.cli, fixture.save
    plan, first_dispatch, start = fixture.plan, fixture.first_dispatch, fixture.start

    def setUp(self):
        self.fixture.setUp(self)
        self.install_snapshot()
        prepared = self.start()
        pin = self.cli(*self.pin)
        self.record = Path(pin['record'])
        self.cli('assignment', 'reserve-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                 '--digest', prepared['sha256'])
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        self.session = self.base / 'owner.jsonl'
        self.session.write_text(json.dumps(dict(type='session', cwd=str(self.root), id='owner')) + '\n')
        self.owner = agent('w1:p1', 'owner', 'factory', 'working', self.root)
        self.owner['agent_session'].update(kind='path', value=str(self.session))
        self.ticket_owner = agent('w2:p1', 'ticket-session', 'original', 'done', self.worktree)
        self.observe(self.owner, self.ticket_owner)
        pin = self.delivery('run', 'init', self.run_id, self.ticket, '--factory-run', self.factory, '--owner', self.orchestrator)
        self.directory = Path(pin['delivery_root'])
        self.delivery('run', 'route', self.record, '--mode', self.mode, '--predecessor', 'present',
                      '--reason', 'Count records on the original baseline')
        self.transition('In Progress', '--preflight')
        self.round_file = self.new_round(1)
        self.log = self.directory / 'attempt.log'
        self.stall(1)
        self.stall(2)
        self.record_retry(3, *self.capability)
        self.stall(3)
        self.record_retry(4, 'strategy', *STRATEGY)
        self.stall(4)
        if self.handoff:
            self.hand_off()
        self.reason = self.base / 'reason'
        self.reason.write_text('Repeated count overflow at the offline boundary')
        self.plan = self.base / 'plan'
        self.plan.write_text('Stream integer counts instead of buffering the full history')
        self.request_args = ('retry', 'reset-request', self.record, 'counts', '--reason', self.reason,
                             '--recovery-plan', self.plan)

    def hand_off(self):
        self.transition('Blocked')
        self.delivery('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                      '--decision', 'Authorize one full round to try streaming counts?')
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)

    def observe(self, *agents, extra_panes=()):
        # A missing legacy host is not evidence of inactivity. Keep ordinary
        # retry cases bound to stopped sessions unless a case overrides them.
        refs = {a['agent_session']['value'] for a in agents}
        panes = {a['pane_id'] for a in agents}
        stopped = [agent(f'w2:p{i + 1}', f'worker-{i}', f'writer-{i}', 'done', self.worktree)
                   for i in range(1, 9) if f'worker-{i}' not in refs and f'w2:p{i + 1}' not in panes]
        super().observe(*agents, *stopped, extra_panes=extra_panes)

    def transition(self, target, *flags):
        self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--to', target,
                 '--reason', 'Missing baseline' if target == 'Blocked' else 'Verify the count', *flags)

    def delivery(self, *args, **kwargs):
        with patch.object(self, 'root', self.worktree):
            return self.cli(*args, **kwargs)

    def new_round(self, number):
        return self.delivery('round', 'create', self.record, self.gate, str(number), '--mode', self.mode,
                             '--binding', 'a' * 64, '--decision', 'Verify count implementation')['round']

    def record_retry(self, number, disposition, *options, **kwargs):
        return self.delivery('retry', 'record', self.record, 'counts', '--assignment', f'count-{number}',
                             '--attempt', str(number), '--disposition', disposition, *options, **kwargs)

    def stall(self, number):
        assignment = f'count-{number}'
        prepared = self.delivery('dispatch', 'prepare', self.round_file, 'author', '--prerequisite', 'counts',
                                 '--assignment', assignment, '--attempt', str(number), '--body', self.body)
        writer = prepared['writer']
        self.delivery('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        bind(prepared['dispatch'], f'w2:p{number + 1}', f'worker-{number}')
        if self.cut and number == 4:
            self.delivery('dispatch', 'settle', prepared['dispatch'], '--authorized', '--reason', 'Session lost its network')
            self.record_retry(number, 'resolved', '--actual-model', UPGRADE, '--reason', 'The outage is over',
                              '--expected', 'A fresh author can start')
            return
        self.log.write_text(f'Attempt {number}: count exceeded the limit')
        works = self.works and number == 4
        self.delivery('assignment', 'complete' if works else 'block', prepared['dispatch'], '--body', self.body,
                      '--evidence', self.log)
        self.delivery('handoff', 'accept', self.round_file, assignment, str(number), '--writer', writer,
                      '--digest', digest(Path(prepared['outcome'])))
        if number >= 3:
            self.assertEqual(metadata(Path(prepared['dispatch']))['model'], UPGRADE)
        self.record_retry(number, 'resolved' if works else 'stalled', *(['--actual-model', UPGRADE] if number >= 3 else []))

    def request(self):
        data = self.cli(*self.request_args)
        self.form = data['form']
        self.apply = ('retry', 'reset-apply', self.record, 'counts', '--request', data['request'])
        self.assertEqual(self.cli('retry', 'reset-form', self.ticket, '--request', data['request'])['form'], self.form)
        return data['request']

    def answer(self, approved=True, form=None):
        call = dict(type='toolCall', name='ask', id='call-1', arguments=dict(html=form or self.form))
        answer = dict(name='retry_reset', answer='Approve one round with the same scope and gates' if approved else 'Keep blocked')
        result = dict(role='toolResult', toolName='ask', toolCallId='call-1', isError=False, details=dict(answers=[answer]),
                      content=[dict(type='text', text='User answers:\n' + json.dumps({'retry_reset': 'approve' if approved else 'deny'}))])
        with self.session.open('a') as stream:
            for message in [dict(role='assistant', content=[call]), result]:
                print(json.dumps(dict(type='message', message=message)), file=stream)

    def objective(self):
        return self.delivery('objective', 'inspect', self.record, 'counts')['objectives'][0]

    def resume(self, number=2):
        saved = self.base / 'reconciliation.json'
        self.save(saved, *self.reconcile)
        item = dict(self.item, status='Blocked', queue=None, confirmed=True, planning_verified=True)
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        prepared = self.save(self.prepared, 'assignment', 'prepare-replacement', self.ticket, '--reconciliation', saved,
                             '--manifest', self.manifest, '--body', self.body)
        self.cli(*self.pin)
        self.delivery('run', 'handover', self.record, '--attempt', '2', '--owner', prepared['orchestrator'],
                      '--dispatch-sha256', prepared['sha256'], '--reserve')
        self.transition('In Progress', '--preflight')
        self.round_file = self.new_round(number)
