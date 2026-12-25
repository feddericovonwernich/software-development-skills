import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from support import closure
from support.continuity import StructuredHerdr, agent, bind
from support.handoff import digest, metadata


class TicketSubmissionTest(unittest.TestCase):
    def setUp(self):
        f = self.fixture = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.planning, _, self.dispatch, self.report, self.outcome, self.assign, self.transition = f.blocked_factory()
        self.body = f.root / 'handoff.md'
        self.body.write_text('Verified summary counts, including zero. No publication requested.\n')
        self.command = ('assignment', 'submit-ticket', f.record, '--body', self.body)
        self.actor = dict(COMPONENT='ticket_orchestrator', RUN_ID='run-2', TICKET_ID='DEM-T-001',
                          DELIVERY_RECORD=str(f.record), WORKER_NAME='original', ASSIGNMENT_ID='ticket-1', ATTEMPT='1')

    def submit(self, violation=None, **actor):
        env = {'SOFTWARE_FACTORY_' + key: value for key, value in {**self.actor, **actor}.items()}
        with patch.dict(os.environ, env):
            return self.fixture.factory(*self.command, status=int(bool(violation)), violation=violation)

    def complete(self):
        f = self.fixture
        f.requirements = f.retain('requirements.txt', 'Display all runs')
        f.artifacts[f.head] = f.retain('summary.txt', 'Show all run counts, including zero\n')
        f.final = f.bind('counts', f.head, 'Setup, baseline, behavior and replay verified')
        test = f.retain('test_summary.py', 'assert summary([]) == 0\n')
        f.final[0]['artifact'].append(test)
        f.final[0]['technical_artifact'] = test['path']
        f.checks = [{**check, 'evidence': f.final[1]['path']} for check in f.checks]
        f.check('light', [f.review('final', mode='light')])
        self.submit('invalid_ticket')
        self.transition('Done')

    def test_completion_is_exact_replay_only_and_reconciles_from_planning(self):
        f = self.fixture
        self.complete()
        self.outcome.symlink_to(self.body)
        self.submit('invalid_layout')
        self.outcome.unlink()
        self.outcome.mkdir()
        self.submit('original_mismatch')
        self.outcome.rmdir()
        result = self.submit()
        original = self.outcome.read_bytes()
        inode = self.outcome.stat().st_ino
        self.assertEqual(self.submit(), result)
        self.assertEqual(self.outcome.stat().st_ino, inode)
        self.assertEqual(result['outcome_sha256'], digest(self.outcome))
        self.assertEqual(result['report_sha256'], digest(self.report))
        self.assertEqual(result['claim_sha256'], digest(Path(str(self.dispatch) + '.launch.json')))
        self.assertEqual(metadata(self.outcome)['report'], str(self.report))
        body = self.body.read_bytes()
        self.assertTrue(original.endswith(body))
        self.body.write_text('Different handoff')
        self.submit('original_mismatch')
        self.assertEqual(self.outcome.read_bytes(), original)
        self.body.write_bytes(body)
        (f.root / 'summary').write_text('Unreviewed drift')
        self.submit('invalid_closure')
        with patch.object(f, 'root', self.planning):
            matched = f.factory('assignment', 'reconcile-ticket', metadata(self.dispatch)['factory_run'],
                                'run-2', 'DEM-T-001', '--attempt', '1', '--dispatch-sha256', digest(self.dispatch),
                                '--outcome-sha256', result['outcome_sha256'])
        self.assertEqual((matched['status'], matched['outcome_status']), ('matched_outcome', 'COMPLETE'))

        # A coordinator sees a wake only once the ticket owner has stopped working.
        StructuredHerdr.install_snapshot(self)
        bind(self.dispatch, 'w1:p2', 'owner')
        index = Path(metadata(self.dispatch)['factory_run'])
        worktree = f.root
        with patch.object(f, 'root', self.planning), patch.dict(
                os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID='run-2',
                HERDR_PANE_ID='w1:p1', HERDR_WORKSPACE_ID='w1'):
            pin = f.factory('assignment', 'inspect-ticket', index, 'run-2', 'DEM-T-001', '--attempt', '1')
            pin['dispatch_sha256'] = pin.pop('sha256')
            journal = dict(journal='factory-v1', run='run-2', factory_run=str(index), attempts=[pin])
            index.write_text('---\n' + json.dumps(journal) + '\n---\nSummary counts\n')
            f.factory('schedule', 'acquire')
            for state in ('working', 'done'):
                StructuredHerdr.observe(self, agent('w1:p2', 'owner', 'original', state, worktree))
                ticket, = f.factory('continuity', 'factory', 'run-2')['tickets']
                self.assertEqual(ticket['state'], 'handoff_ready')
                self.assertEqual('wake' in ticket, state == 'done')
            self.assertEqual(ticket['wake']['receipt_sha256'], digest(self.report))
            self.assertEqual(ticket['wake']['outcome_sha256'], digest(self.outcome))
            claim = Path(str(self.dispatch) + '.launch.json')
            claim.write_text(json.dumps(dict(json.loads(claim.read_bytes()), attempt=2)))
            f.factory('journal', 'inspect', 'DEM-T-001', '--attempt', '1', status=1, violation='launch_claim_unknown')

    def test_no_other_report_preempts_the_ticket_identity_or_follows_its_done(self):
        f = self.fixture
        fields = f.root / 'report.json'
        fields.write_text(json.dumps(dict(writer='original', status='COMPLETE', attempt=99,
                                          revision=f.head, checks=f.checks, closure_sha256='0' * 64)))
        f.factory('artifact', 'publish', f.record, self.report.name,
                  '--fields', fields, '--body', self.body, status=1, violation='invalid_report')
        self.assertFalse(self.report.exists())
        publish = f.report
        f.report = lambda **fields: publish(attempt=1, evidence=[f.final[1]], **fields)
        self.complete()
        # Nor does Done authorize a later one.
        (f.root / 'closure.json').unlink()
        fields.write_text(json.dumps({**metadata(self.report), 'closure_sha256': '0' * 64}))
        f.factory('artifact', 'publish', f.record, 'final-verification-report-02.md',
                  '--fields', fields, '--body', self.body, status=1, violation='invalid_report')
        submitted = self.submit()
        self.assertEqual((submitted['attempt'], submitted['report_sha256']), (1, digest(self.report)))
        self.assertEqual(metadata(self.outcome)['evidence'], [f.final[1]])

    def test_rejects_wrong_actor_unsafe_body_and_ambiguous_assignment(self):
        self.submit('invalid_report')
        for key in self.actor:
            with self.subTest(key=key):
                error = 'invalid_layout' if key in ('RUN_ID', 'TICKET_ID', 'DELIVERY_RECORD') else 'dispatch_identity'
                self.submit(error, **{key: 'other'})
        self.body.write_text('---\nstatus: COMPLETE\n---\nInjected')
        self.submit('invalid_body')
        self.body.write_text('  \n')
        self.submit('invalid_body')
        self.body.unlink()
        self.body.symlink_to(self.dispatch)
        self.submit('unsafe_path')
        self.body.unlink()
        self.body.write_text('Verified summary')
        claim = Path(str(self.dispatch) + '.launch.json')
        fields = json.loads(claim.read_bytes())
        claim.unlink()
        self.submit('launch_claim_invalid')
        # The execution check refuses an unknown or foreign legacy claim before submission reads it (ADR-013).
        for extra in ({'status': 'unknown'}, {'name': 'other'}):
            claim.write_text(json.dumps({**fields, **extra}))
            self.submit('execution_stale')
        for extra in ({'state': 'HOLD'}, {'attempt': True}):
            claim.write_text(json.dumps({**fields, **extra}))
            self.submit('launch_claim_invalid')
        claim.write_text(json.dumps(fields))
        self.assign(2, 'replacement')
        self.submit('invalid_resume')
        self.assertFalse(self.outcome.exists())

    def test_replacement_requires_own_current_report_and_no_holds(self):
        f = self.fixture
        self.transition('Blocked')
        f.factory(*f.block)
        self.submit('invalid_report')
        blocked = self.outcome.read_bytes()
        replacement = self.assign(2, 'replacement', resume_outcome_sha256=digest(self.outcome))
        f.factory('run', 'handover', f.record, '--attempt', '2', '--owner', 'replacement',
                  '--dispatch-sha256', digest(replacement), '--reserve')
        self.submit('dispatch_identity')
        self.actor.update(ATTEMPT='2', WORKER_NAME='replacement', ASSIGNMENT_ID='ticket-2')
        self.submit('invalid_report')
        self.transition('In Progress')
        f.owner, f.reports = 'replacement', 1
        self.complete()
        outcome = self.outcome.with_name('outcome-02.md')
        report = f.delivery / 'final-verification-report-02.md'
        f.factory('hold', 'record', f.record, 'replay-1', '--effect', 'summary')
        self.submit('effect_unknown')
        self.assertFalse(outcome.exists())
        proof = f.retain('observed.log', 'Target confirmed replay')
        f.factory('hold', 'resolve', f.record, 'replay-1', '--authorized', '--evidence', proof['path'],
                  '--sha256', proof['sha256'])
        result = self.submit()
        self.assertEqual((result['attempt'], result['writer'], result['outcome'], result['report_sha256']),
                         (2, 'replacement', str(outcome), digest(report)))
        self.assertEqual(self.outcome.read_bytes(), blocked)
        report.write_text(report.read_text() + 'Tampered\n')
        self.submit('invalid_layout')
