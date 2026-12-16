"""Is this retry budget halted?

`retry._state` answers twice over the same ledger: while replaying records, to
decide whether the next record is allowed, and in the projection that tells
the coordinator what to do. Under current rules the two agree. On a legacy
ledger they do not.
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


def answers(current):
    history, record = ledger(current)
    projected = retry._state(history)
    try:
        retry._state([*history, record('stalled', 4)])
        replay = 'another stall accepted'
    except Failure as exc:
        replay = f'refused: {exc.code}'
    return dict(projection='halted' if projected['haltEquivalent'] else 'running',
                actions=projected['actions'], replay=replay)


class RetryBudgetDecisionTest(unittest.TestCase):
    def test_current_ledgers_agree_that_a_halted_budget_needs_a_different_action(self):
        self.assertEqual(answers(current=True), dict(
            projection='halted', actions=['repair', 'ask', 'narrow', 'replace'], replay='refused: retry_halted'))

    def test_legacy_ledgers_project_halted_but_replay_counts_consecutive_stalls(self):
        # A resolved attempt resets the consecutive count the replay uses, not the round count
        # the projection uses. Deciding which is right for old ledgers is part of the RetryBudget step.
        self.assertEqual(answers(current=False), dict(
            projection='halted', actions=['repair', 'ask', 'narrow', 'replace'], replay='another stall accepted'))
