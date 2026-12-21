"""Recovering a historical false NO_PROGRESS on a retained candidate (#71 EP-048): VF-125, through the CLI.

The incident's shape, recreated with the current CLI: ordinary authors on code/slice-02 found the behaviour
already present, changed nothing and were recorded NO_PROGRESS, settled as stalls, while the ticket owner was
unfinished and a question was pending. `objective inspect` projects `verifyRetained` from the same admission
preparation asks; blocking names its route; recovery reuses the retry budget's strategy and reset routes and
changes no counter or original.
"""
from pathlib import Path

from support.handoff import digest, metadata
from support.retained import RetainedFixture
from support.retry import STRATEGY, UPGRADE, UPGRADE_REASON

PREREQUISITE = 'implement-slice-02'


class HistoricalNoProgressTest(RetainedFixture):
    owned = True

    def setUp(self):
        super().setUp()
        self.originals = []

    def record_retry(self, assignment, number, disposition, *options, violation=None):
        return self.call('retry', 'record', self.f.record, PREREQUISITE, '--assignment', assignment,
                         '--attempt', str(number), '--disposition', disposition, *options,
                         status=int(bool(violation)), violation=violation)

    def stall(self, number, *settlement):
        """An ordinary author that changed nothing, recorded NO_PROGRESS and settled as a stall."""
        assignment, writer = f'implement-{number}', f'author-{number}'
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', PREREQUISITE,
                             '--assignment', assignment, '--attempt', str(number), '--writer', writer,
                             '--body', self.body)
        self.call('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        self.log.write_text(f'Attempt {number}: the approved test already passes; nothing to change.\n')
        self.call('assignment', 'block', prepared['dispatch'], '--body', self.body, '--disposition', 'NO_PROGRESS',
                  '--evidence', self.log)
        original = Path(prepared['outcome'])
        self.call('handoff', 'accept', self.f.round, assignment, str(number), '--writer', writer,
                  '--digest', digest(original))
        self.assertEqual((metadata(original)['disposition'], metadata(original)['progress']['changed_paths']),
                         ('NO_PROGRESS', {}))
        self.originals.append(original)
        self.record_retry(assignment, number, 'stalled', *settlement)

    def question(self):
        """A pending owner question; recovery neither needs nor closes it."""
        body = self.f.delivery / 'question.md'
        body.write_text('Should slice 02 be implemented again?\n')
        index = self.planning / '.sdlc/orchestrations/run-2/factory/factory-run.md'
        created = self.call('question', 'create', index, 'run-2', 'DEM-T-001', '--assignment', 'ticket-1',
                            '--writer', 'original', '--body', body)
        return Path(created['question'])

    def snapshot(self):
        """The bytes of every original and retry record, which recovery must leave as they are."""
        retries = sorted((self.f.delivery / 'retries' / PREREQUISITE).iterdir())
        return {path: digest(path) for path in [*self.originals, *retries,
                                                *(Path(str(p) + '.receipt.json') for p in self.originals)]}

    def route(self):
        objective = self.objective()
        verify = objective['verifyRetained']
        self.assertEqual((verify['revision'], verify['source']['scope']), (self.retained, 'slice-01'))
        return objective, verify

    def refused_block(self, action):
        found = self.violation(*self.f.block)
        self.assertEqual(found['code'], 'recovery_required', found)
        self.assertIn(f'objective {PREREQUISITE}: {action}', found['message'])
        return found

    def test_vf125_one_stall_verifies_directly(self):
        self.stall(1)
        objective, verify = self.route()
        self.assertEqual((verify['eligible'], verify['cause'], verify['requires']), (True, None, None), verify)
        self.assertNotIn('verify_retained', objective['actions'])  # The objective's own actions are unchanged.
        row = self.refused_block('verify_retained')['rows'][0]
        self.assertIn('--verify-retained', row['command'])
        self.verify(2)
        self.assertEqual(self.objective()['retry']['totalStalls'], 1)

    def test_vf125_halted_records_a_strategy_then_verifies(self):
        question = self.question()
        self.stall(1)
        self.stall(2)
        before = self.snapshot()
        objective, verify = self.route()
        self.assertEqual((verify['eligible'], verify['requires']), (True, 'strategy'))
        self.assertTrue(objective['retry']['haltEquivalent'])
        row = self.refused_block('strategy, verify_retained')['rows'][0]
        self.assertEqual((row['canBlock'], row['command'][:2]), (False, ['retry', 'record']))
        # The halted budget refuses a verification until the round's one strategy reserves its attempt.
        self.verify(3, violation='retry_halted')
        self.record_retry('verify-3', 3, 'strategy', *STRATEGY)
        self.assertEqual(self.route()[1]['requires'], None)
        self.verify(3)
        self.reserve()
        self.assertTrue(self.run_check()['passed'])
        self.assertEqual(self.complete()['disposition'], 'COMPLETE')
        self.accept()
        self.record_retry('verify-3', 3, 'resolved')
        objective = self.objective()
        retry = objective['retry']
        self.assertEqual((objective['actions'], retry['totalStalls'], retry['strategiesUsed'], retry['round']),
                         (['review'], 2, 1, 1))
        after = self.snapshot()
        self.assertEqual({path: after[path] for path in before}, before)  # Originals and records unchanged.
        self.assertTrue(question.is_file())
        self.assertFalse(question.with_name(question.name.replace('question', 'answer')).exists())

    def test_vf125_exhausted_holds_for_the_owner_reset_decision(self):
        self.question()
        self.stall(1)
        self.stall(2)
        self.record_retry('implement-3', 3, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON)
        self.stall(3, '--actual-model', UPGRADE)
        self.record_retry('implement-4', 4, 'strategy', *STRATEGY)
        self.stall(4, '--actual-model', UPGRADE)
        before = self.snapshot()
        objective, verify = self.route()
        self.assertEqual((verify['eligible'], verify['cause'], verify['requires']),
                         (False, 'objective_held', 'reset_decision'))
        self.assertEqual((objective['actions'], objective['canBlock'], objective['resetAction']),
                         (['exhausted'], True, 'request_reset'))
        self.verify(5, violation='objective_held')
        # The exact hold: the ticket may stop, naming the owner's decision.
        found = self.violation(*self.f.block)
        self.assertEqual(found['code'], 'decision_required', found)
        self.assertIn(f'objective {PREREQUISITE}: exhausted', found['message'])
        self.transition('Blocked')
        self.call(*self.f.block, '--decision', 'Approve one more retry round to verify the retained candidate?')
        self.assertEqual(metadata(self.outcome)['status'], 'BLOCKED')
        self.assertEqual(self.snapshot(), before)

    def test_vf125_a_renewed_budget_verifies_directly(self):
        # The owner's reset is replayed in memory: its approval path is the reset fixture's (test_reset).
        from factorylib._layout import layout
        from factorylib.cli._verification import route
        from factorylib.cli.objective import _decision
        from factorylib.cli.retry import _state
        self.stall(1)
        self.stall(2)
        self.record_retry('implement-3', 3, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON)
        self.stall(3, '--actual-model', UPGRADE)
        self.record_retry('implement-4', 4, 'strategy', *STRATEGY)
        self.stall(4, '--actual-model', UPGRADE)
        objective = self.objective()
        retry = objective['retry']
        event = dict(disposition='reset', sequence=len(retry['records']) + 1, round=retry['round'] + 1,
                     assignment='implement-4', attempt=4, objective_history=True)
        records = [*retry['records'], event]
        budget = dict(_state(records), records=records)
        opened = layout('open', self.f.record, '--worktree', self.f.root)
        brief = metadata(Path(opened['ticket_run']))
        decision = _decision(objective['attempts'], budget, opened, brief)
        self.assertEqual(decision['resetAction'], 'resume_authorized')
        renewed = route(opened, brief, objective, objective['attempts'], decision, budget)
        self.assertEqual((renewed['eligible'], renewed['requires']), (True, None))
