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
from factorylib.cli import retry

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
    stall = record('stalled', 4, objective_history=True)  # as every record `retry record` writes today
    try:
        retry._state([*history, stall])
        replay = 'another stall accepted'
    except Failure as exc:
        replay = f'refused: {exc.code}'
    return dict(projection='halted' if projected['haltEquivalent'] else 'running',
                actions=projected['actions'], replay=replay)


class RetryBudgetDecisionTest(unittest.TestCase):
    def test_a_halted_budget_needs_a_different_action_on_a_current_or_a_legacy_ledger(self):
        for current in (True, False):
            with self.subTest(current=current):
                self.assertEqual(answers(current), dict(
                    projection='halted', actions=['repair', 'ask', 'narrow', 'replace'], replay='refused: retry_halted'))

    def test_records_an_earlier_release_wrote_replay_under_their_rules(self):
        # Old releases renewed the stalls and the upgrade after each repair, and an ambiguous attempt could turn out
        # a third stall. Their records stay valid (ADR-006).
        history, record = ledger(current=False)
        repaired = [*history, record('stalled', 4), record('stalled', 5)]
        state = retry._state([*repaired, record('upgraded', 6, model=MODEL)])
        self.assertEqual((state['historicalUpgrades'], state['totalStalls']), (2, 4))
        stalls = history[:2]
        self.assertEqual(retry._state([*stalls, record('unknown', 3), record('stalled', 3)])['totalStalls'], 3)
        strategy = [*stalls, record('strategy', 3, reason='r', expected='e'), record('prepared', 3, dispatch='d.md'),
                    record('resolved', 3)]
        for name, code, records in (
                ('a model retained before any reset', 'upgrade_not_allowed', [*repaired, record('retained', 6, model=MODEL)]),
                ('after a current record', 'retry_halted', [*ledger(current=True)[0], record('stalled', 4)]),
                ('after a strategy, which old releases did not know', 'retry_halted', [*strategy, record('stalled', 4)])):
            with self.subTest(name), self.assertRaises(Failure) as caught:
                retry._state(records)
            self.assertEqual(caught.exception.code, code)
