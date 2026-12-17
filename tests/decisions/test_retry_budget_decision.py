"""Is this retry budget halted?

`retry._state` answers twice over the same ledger: while replaying records, to
decide whether the next record is allowed, and in the projection that tells
the coordinator what to do. Records an earlier release wrote replay under the
rules they were written with; every record the current CLI writes carries
objective_history and is judged on the whole history, like the projection
(ADR-006).
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.recovery import retry

MODEL = 'anthropic/claude-opus-5-5'


def ledger(current):
    def record(disposition, attempt, **fields):
        if current:
            fields['objective_history'] = True
        return dict(disposition=disposition, assignment=f'fixer-{attempt}', attempt=attempt, **fields)

    settled = dict(actual_model=MODEL) if current else {}
    history = [record('stalled', 1), record('stalled', 2), record('upgraded', 3, model=MODEL),
               record('prepared', 3, dispatch='fixer-3.md'), record('resolved', 3, **settled)]
    return history, record


def answers(current, *, next_record_current=True):
    history, record = ledger(current)
    projected = retry._state(history)
    stall = record('stalled', 4)
    if next_record_current:
        stall['objective_history'] = True  # every record `retry record` writes today
    try:
        retry._state([*history, stall])
        replay = 'another stall accepted'
    except Failure as exc:
        replay = f'refused: {exc.code}'
    return dict(projection='halted' if projected['haltEquivalent'] else 'running',
                actions=projected['actions'], replay=replay)


class RetryBudgetDecisionTest(unittest.TestCase):
    def test_current_ledgers_agree_that_a_halted_budget_needs_a_different_action(self):
        self.assertEqual(answers(current=True), dict(
            projection='halted', actions=['repair', 'ask', 'narrow', 'replace'], replay='refused: retry_halted'))

    def test_a_new_stall_on_a_legacy_ledger_is_judged_on_the_whole_history(self):
        self.assertEqual(answers(current=False), dict(
            projection='halted', actions=['repair', 'ask', 'narrow', 'replace'], replay='refused: retry_halted'))

    def test_records_an_earlier_release_wrote_replay_under_their_rules(self):
        # Old releases reset the stall count after each repair. Their records stay valid (ADR-006).
        self.assertEqual(answers(current=False, next_record_current=False)['replay'], 'another stall accepted')
