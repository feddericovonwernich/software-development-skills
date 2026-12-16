"""Controlled coordinator, original worker handoffs and native decision transcript."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
import test_factory_cli
from test_factory_continuity import StructuredHerdr, agent, bind
from test_factory_handoff import digest, metadata
import test_factory_journal as journal
from test_factory_retry import STRATEGY, UPGRADE, UPGRADE_REASON
from test_factory_run_layout import RUN


class ResetTest(StructuredHerdr, unittest.TestCase):
    fixture = journal.CoordinatorJournalTest
    ticket = fixture.ticket
    git, cli, start, save = fixture.git, fixture.cli, fixture.start, fixture.save

    def setUp(self):
        self.fixture.setUp(self)
        self.install_snapshot()
        prepared = self.start()
        pin = self.cli(*self.pin)
        self.record = Path(pin['record'])
        self.cli('assignment', 'reserve-ticket', self.factory, RUN, self.ticket, '--attempt', '1',
                 '--digest', prepared['sha256'])
        bind(pin['dispatch'], 'w2:p1', 'ticket-session')
        self.session = self.base / 'owner.jsonl'
        self.session.write_text(json.dumps(dict(type='session', cwd=str(self.root), id='owner')) + '\n')
        self.owner = agent('w1:p1', 'owner', 'factory', 'working', self.root)
        self.owner['agent_session'].update(kind='path', value=str(self.session))
        self.ticket_owner = agent('w2:p1', 'ticket-session', 'original', 'done', self.worktree)
        self.observe(self.owner, self.ticket_owner)
        pin = self.delivery('run', 'init', RUN, self.ticket, '--factory-run', self.factory, '--owner', 'original')
        self.directory = Path(pin['delivery_root'])
        self.delivery('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present',
                      '--reason', 'Count records on the original baseline')
        self.transition('In Progress', '--preflight')
        self.round_file = self.new_round(1)
        self.log = self.directory / 'attempt.log'
        self.stall(1)
        self.stall(2)
        self.record_retry(3, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON)
        self.stall(3)
        self.record_retry(4, 'strategy', *STRATEGY)
        self.stall(4)
        self.delivery('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                      '--decision', 'Authorize one full round to try streaming counts?')
        self.transition('Blocked')
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)
        self.reason = self.base / 'reason'
        self.reason.write_text('Repeated count overflow at the offline boundary')
        self.plan = self.base / 'plan'
        self.plan.write_text('Stream integer counts instead of buffering the full history')
        self.request_args = ('retry', 'reset-request', self.record, 'counts', '--reason', self.reason,
                             '--recovery-plan', self.plan)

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
        return self.delivery('round', 'create', self.record, 'final', str(number), '--mode', 'light',
                             '--binding', 'a' * 64, '--decision', 'Verify count implementation')['round']

    def record_retry(self, number, disposition, *options, **kwargs):
        return self.delivery('retry', 'record', self.record, 'counts', '--assignment', f'count-{number}',
                             '--attempt', str(number), '--disposition', disposition, *options, **kwargs)

    def stall(self, number):
        assignment, writer = f'count-{number}', f'writer-{number}'
        prepared = self.delivery('dispatch', 'prepare', self.round_file, 'author', '--prerequisite', 'counts',
                                 '--assignment', assignment, '--writer', writer, '--attempt', str(number), '--body', self.body)
        self.delivery('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        bind(prepared['dispatch'], f'w2:p{number + 1}', f'worker-{number}')
        self.log.write_text(f'Attempt {number}: count exceeded the limit')
        self.delivery('assignment', 'block', prepared['dispatch'], '--body', self.body, '--evidence', self.log)
        self.delivery('handoff', 'accept', self.round_file, assignment, str(number), '--writer', writer,
                      '--digest', digest(Path(prepared['outcome'])))
        if number >= 3:
            self.assertEqual(metadata(Path(prepared['dispatch']))['model'], UPGRADE)
        self.record_retry(number, 'stalled', *(['--actual-model', UPGRADE] if number >= 3 else []))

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

    def test_unauthorized(self):
        self.request()
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='worker'):
            self.cli(*self.apply, status=1, violation='schedule_identity')
        self.answer(form=self.form.replace('Keep blocked', 'Approve'))
        self.cli(*self.apply, status=1, violation='approval_required')
        self.answer(False)
        self.cli(*self.apply, status=1, violation='reset_denied')
        self.request()
        self.answer()
        self.answer(False)
        self.cli(*self.apply, status=1, violation='reset_held')
        self.assertTrue(self.objective()['retry']['exhausted'])

    def test_full_round(self):
        self.request()
        self.answer()
        self.cli(*self.apply)
        obj = self.objective()
        self.assertEqual(obj['resetAction'], 'resume_authorized')
        self.assertEqual([obj['retry'][k] for k in ('round', 'roundStalls', 'totalStalls', 'strategiesUsed', 'upgradesUsed',
                                                   'historicalUpgrades', 'retainedModel')], [2, 0, 4, 0, 0, 1, UPGRADE])
        self.resume()
        self.stall(5)
        self.stall(6)
        self.record_retry(7, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON, status=1, violation='upgrade_not_allowed')
        self.record_retry(7, 'retained', '--model', UPGRADE, '--prior-model', UPGRADE,
                          '--authorizer', 'owner', '--policy', 'ceiling', *STRATEGY)
        self.stall(7)
        self.record_retry(8, 'strategy', *STRATEGY)
        self.stall(8)
        self.assertTrue(self.objective()['resetAvailable'])
        self.assertEqual(self.objective()['retry']['totalStalls'], 8)

    def resume(self):
        saved = self.base / 'reconciliation.json'
        self.save(saved, *self.reconcile)
        item = dict(self.item, status='Blocked', queue=None, confirmed=True, planning_verified=True)
        self.manifest.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
        prepared = self.save(self.prepared, 'assignment', 'prepare-replacement', self.ticket, '--reconciliation', saved,
                             '--manifest', self.manifest, '--orchestrator', 'second', '--body', self.body)
        self.cli(*self.pin)
        self.delivery('run', 'handover', self.record, '--attempt', '2', '--owner', 'second',
                      '--dispatch-sha256', prepared['sha256'], '--reserve')
        self.transition('In Progress', '--preflight')
        self.round_file = self.new_round(2)

    def test_stale_and_duplicate(self):
        self.request()
        self.answer()
        (self.worktree / 'changed.py').write_text('value = 42')
        self.cli(*self.apply, status=1, violation='reset_stale')
        self.request()
        self.cli(*self.apply, status=1, violation='approval_required')
        self.answer()
        result = self.cli(*self.apply)
        self.assertEqual(result['sequence'], self.cli(*self.apply)['sequence'])
        self.assertEqual(self.objective()['retry']['round'], 2)

    def test_holds(self):
        self.request()
        self.answer()
        worker = agent('w2:p2', 'worker-1', 'writer-1', 'done', self.worktree)
        for writers in [
            [{**self.ticket_owner, 'agent_status': 'working'}],
            [{**self.ticket_owner, 'pane_id': 'w2:p9', 'cwd': str(self.root)}],
            [self.ticket_owner, {**worker, 'agent_status': 'working'}],
            [self.ticket_owner, worker, {**worker, 'pane_id': 'w2:p7'}],
        ]:
            self.observe(self.owner, *writers)
            self.cli(*self.apply, status=1, violation='reset_held')
        self.observe(self.owner, self.ticket_owner)
        self.delivery('hold', 'record', self.record, 'unknown-submit', '--effect', 'demo')
        self.cli(*self.apply, status=1, violation='reset_held')
        evidence = self.objective()['attempts'][0]['evidence'][0]
        self.delivery('hold', 'resolve', self.record, 'unknown-submit', '--authorized',
                      '--evidence', evidence['path'], '--sha256', evidence['sha256'])
        self.cli(*self.apply, status=1, violation='reset_stale')
        self.assertEqual(self.objective()['retry']['round'], 1)

    @process_policy.real_processes('crash-injection')
    def test_interrupted(self):
        self.request()
        self.answer()
        # Simulate losing the response immediately after the atomic link, before directory sync returns.
        code = '''import os, runpy, sys
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
link = os.link
def interrupt(src, name, **kwargs):
    link(src, name, **kwargs)
    if str(name).startswith('record-'): os._exit(17)
os.link = interrupt
runpy.run_path(sys.argv[0], run_name='__main__')'''
        proc = subprocess.run([sys.executable, '-B', '-c', code, test_factory_cli.FACTORY, '--root', self.root, *self.apply],
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 17, proc.stdout + proc.stderr)
        self.assertEqual(self.cli(*self.apply)['round'], 2)
        self.assertEqual([e['disposition'] for e in self.objective()['retry']['records']].count('reset'), 1)

    def test_legacy(self):
        directory = self.directory / 'retries/counts'
        for path in directory.glob('record-00000[12].md'):
            path.write_text(path.read_text().replace('objective_history: true\n', ''))
        before = {path: digest(path) for path in directory.iterdir()}
        self.request()
        self.answer()
        self.cli(*self.apply)
        self.assertEqual(self.objective()['retry']['totalStalls'], 4)
        self.assertEqual({path: digest(path) for path in before}, before)

    def test_restart(self):
        self.owner['agent_session'].update(kind='id', value='wrong-session')
        self.observe(self.owner, self.ticket_owner)
        with patch.dict(os.environ, SOFTWARE_FACTORY_OWNER_SESSION=str(self.session)):
            self.cli(*self.request_args, status=1, violation='reset_held')
            self.owner['agent_session']['value'] = 'owner'
            self.observe(self.owner, self.ticket_owner)
            self.request()
            self.answer()
            self.cli(*self.apply)
        self.owner['agent_session'].update(kind='path', value=str(self.session))
        self.observe(self.owner, self.ticket_owner)
        self.cli('schedule', 'release')
        self.cli('schedule', 'acquire')
        resumed = self.delivery('run', 'resume-check', self.record)['retries'][0]
        self.assertEqual((resumed['round'], resumed['roundStalls'], resumed['totalStalls']), (2, 0, 4))
        self.assertEqual(resumed['retainedModel'], UPGRADE)
        self.assertFalse(resumed['exhausted'])
        self.cli(*self.request_args, status=1, violation='reset_held')

    def test_decision(self):
        state = self.objective()
        self.assertEqual(state['resetAction'], 'request_reset')
        self.assertTrue(state['canBlock'])
        self.assertIn(self.request(), self.form)
        self.assertIn('Start retry round 2?', self.form)
        self.assertIn('Stream integer counts', self.form)
        self.assertIn('value="deny" checked', self.form)
        self.assertTrue(self.objective()['retry']['exhausted'])
