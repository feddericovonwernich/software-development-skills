"""Controlled coordinator, original worker handoffs and native decision transcript."""

import os
import subprocess
import sys
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import cli
from support.continuity import agent
from support.handoff import digest
from support.reset import ResetFixture
from support.retry import STRATEGY, UPGRADE, UPGRADE_REASON, upgrade_reason


class ResetTest(ResetFixture):
    def test_only_the_owners_approval_of_the_exact_decision_opens_a_full_round(self):
        state = self.objective()
        self.assertEqual(state['resetAction'], 'request_reset')
        self.assertTrue(state['canBlock'])
        self.assertIn(self.request(), self.form)
        self.assertIn('Start retry round 2?', self.form)
        self.assertIn('Stream integer counts', self.form)
        self.assertIn('value="deny" checked', self.form)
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
        self.record_retry(7, 'retained', '--model', UPGRADE, '--prior-model', UPGRADE, '--seat', 'worker',
                          '--authorizer', 'owner', '--policy', 'ceiling', *STRATEGY)
        self.stall(7)
        self.record_retry(8, 'strategy', *STRATEGY)
        self.stall(8)
        self.assertTrue(self.objective()['resetAvailable'])
        self.assertEqual(self.objective()['retry']['totalStalls'], 8)

    def test_activity_effects_and_drift_refuse_an_approved_reset_which_then_applies_once(self):
        ticket = self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
        saved = ticket.rename(self.base / 'original.md')
        self.cli(*self.request_args, status=1, violation='reset_held')
        saved.rename(ticket)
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
        proc = subprocess.run([sys.executable, '-B', '-c', code, cli.FACTORY, '--root', self.root, *self.apply],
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


class ArchitectResetTest(ResetFixture):
    """ADR-048: the budget of an author of another gate is the owner's to renew, as an implementer's is."""
    mode, gate = 'full', 'architecture'
    capability = ('retained', '--model', UPGRADE, *upgrade_reason('architecture'))
    cut = True


    def test_the_owner_renews_an_architect_whose_strategy_was_cut_off(self):
        state = self.objective()
        self.assertEqual((state['gate'], state['attempts'][-1]['disposition'], state['actions'], state['canBlock'],
                          state['resetAction']), ('architecture', 'INTERRUPTED', ['exhausted'], True, 'request_reset'))
        self.request()
        self.cli(*self.apply, status=1, violation='approval_required')
        self.answer()
        self.cli(*self.apply)
        renewed = self.objective()
        self.assertEqual((renewed['resetAction'], renewed['resetAvailable']), ('resume_authorized', False))
        self.assertEqual([renewed['retry'][k] for k in ('round', 'roundStalls', 'totalStalls')], [2, 0, 3])
        self.resume()
        self.stall(5)
        self.assertEqual(self.objective()['retry']['totalStalls'], 4)


class CompletedResetTest(ResetFixture):
    """ADR-049: the owner can renew a completed author whose budget is spent, once its decision has more work for it."""
    mode, gate = 'full', 'architecture'
    capability = ('retained', '--model', UPGRADE, *upgrade_reason('architecture'))
    works, handoff = True, False

    def test_the_owner_renews_a_completed_author_that_nothing_admits(self):
        self.assertFalse(self.objective()['resetAvailable'])
        self.round_file = self.new_round(2)
        state = self.objective()
        self.assertEqual((state['attempts'][-1]['disposition'], state['actions'], state['resetAvailable']),
                         ('COMPLETE', ['review'], True))
        self.delivery('dispatch', 'prepare', self.round_file, 'author', '--prerequisite', 'counts', '--assignment',
                      'count-5', '--attempt', '5', '--body', self.body, status=1, violation='retry_halted')
        self.hand_off()
        self.request()
        self.answer()
        self.cli(*self.apply)
        renewed = self.objective()
        self.assertEqual((renewed['resetAvailable'], renewed['retry']['round'], renewed['retry']['totalStalls']), (False, 2, 3))
        self.resume(3)
        self.stall(5)
        self.assertEqual(self.objective()['retry']['totalStalls'], 4)
