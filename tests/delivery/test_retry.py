import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from support import rounds
from support.retry import STRATEGY, UPGRADE, upgrade_reason

# The author of the architecture gate runs on the `architecture` seat, already at its harness's upgrade target in the
# shipped map: its capability reservation retains that model (ADR-034).
UPGRADE_REASON = upgrade_reason('architecture')


with patch.object(sys, 'path', [str(rounds.FACTORY.parent), *sys.path]):
    from factorylib._layout import layout
    from factorylib.core import Failure
    from factorylib.cli import _lanes
    from factorylib.cli.retry import dispatch_slot, project


class FactoryRetryTest(unittest.TestCase):
    initial_gate = 'architecture'
    setUp = rounds.RoundFixture.setUp
    factory = rounds.RoundFixture.factory

    def inspect(self):
        return self.factory('retry', 'inspect', self.record, 'compile')

    def attempt(self, number, disposition, *options, prerequisite='compile', status=0, violation=None):
        return self.factory('retry', 'record', self.record, prerequisite,
                            '--assignment', f'worker-{number}', '--attempt', str(number),
                            '--disposition', disposition, *options, status=status, violation=violation)

    def prepare(self, number, *, status=0, assignment=None):
        body = self.root / 'instructions.md'
        body.write_text('Resolve compilation error')
        return self.factory('dispatch', 'prepare', self.round, 'author', '--prerequisite', 'compile',
                            '--assignment', assignment or f'worker-{number}', '--attempt', str(number),
                            '--writer', 'worker', '--body', body, status=status)

    def test_stalls_and_upgrade_survive_repairs_and_strategy_uses_retained_model(self):
        self.attempt(1, 'stalled')
        self.attempt(2, 'resolved', '--reason', 'Restored the input locator')
        self.attempt(3, 'strategy', *STRATEGY, status=1, violation='strategy_not_allowed')
        self.attempt(3, 'stalled')
        stopped = self.inspect()
        self.assertEqual((stopped['consecutiveStalls'], stopped['totalStalls']), (1, 2))
        self.assertTrue(stopped['haltEquivalent'])
        self.assertIn('upgrade', stopped['actions'])
        self.assertNotIn('continue', stopped['actions'])
        self.attempt(4, 'stalled', status=1, violation='retry_halted')
        self.prepare(4, status=1)
        for invalid in ('reasoner-a', 'local/\ufeffreasoner', 'local/unapproved'):
            self.attempt(4, 'upgraded', '--model', invalid, *UPGRADE_REASON, status=1)
            self.assertEqual(self.inspect(), stopped)
        self.attempt(4, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON, status=1, violation='upgrade_not_allowed')
        # The prior model is the one the seat's lane runs; the orchestrator cannot pick another (ADR-034).
        self.attempt(4, 'retained', '--model', 'openai-codex/gpt-6.1-terra', *UPGRADE_REASON[:5],
                     'openai-codex/gpt-6.1-terra', *UPGRADE_REASON[6:], status=1, violation='upgrade_not_allowed')
        self.assertEqual(self.inspect(), stopped)
        self.attempt(4, 'retained', '--model', UPGRADE, *UPGRADE_REASON)
        upgraded = self.inspect()
        self.attempt(5, 'stalled', prerequisite='documentation')
        self.assertEqual(self.inspect(), upgraded)
        dispatch = layout('paths', str(self.record), 'architecture', '1', '--role', 'author',
                          '--attempt', '4', '--worktree', str(self.root))['dispatch']
        # The seat moved to a harness that cannot run the reserved model: refused before a record is published,
        # when preparing and when reserving the launch (ADR-034).
        moved = {**_lanes.configured_models(), 'architecture': {'harness': 'claude', 'model': 'claude-sonnet-5-5'}}
        for preparing in (True, False):
            with self.subTest(preparing=preparing), patch.object(_lanes, 'configured_models', return_value=moved):
                with self.assertRaises(Failure) as refused:
                    with dispatch_slot(self.delivery, 'compile', 'worker-4', 4, dispatch, 'architecture',
                                       preparing=preparing):
                        self.fail('A moved seat was admitted')
                self.assertEqual(refused.exception.code, 'runtime_identity')
                self.assertEqual(self.inspect(), upgraded)
        # A continuation keeps its live session and model: it cannot spend a capability reservation, which starts a
        # fresh session, and nothing is recorded (ADR-035).
        for preparing in (True, False):
            with self.subTest(preparing=preparing), self.assertRaises(Failure) as refused:
                with dispatch_slot(self.delivery, 'compile', 'worker-4', 4, dispatch, 'architecture',
                                   preparing=preparing, continuation=True):
                    self.fail('A continuation took a capability reservation')
            self.assertEqual(refused.exception.code, 'model_mismatch')
            self.assertEqual(self.inspect(), upgraded)
        prepared = self.prepare(4)
        self.assertEqual(self.factory('dispatch', 'inspect', prepared['dispatch'])['model'], UPGRADE)
        self.attempt(4, 'unknown')
        self.attempt(6, 'resolved', '--actual-model', UPGRADE, status=1, violation='retry_held')
        self.factory('run', 'resume-check', self.record, status=1)
        self.attempt(4, 'resolved', '--reason', 'Restored the immutable test', status=1,
                     violation='upgrade_fields_required')
        self.attempt(4, 'resolved', '--actual-model', 'local/smaller', status=1, violation='actual_model_mismatch')
        self.attempt(4, 'resolved', '--actual-model', UPGRADE, '--reason', 'Restored the immutable test')
        resumed = self.inspect()
        self.assertEqual((resumed.pop('lanes'), resumed.pop('governs')), (['author'], [dict(gate='architecture', scope='ticket')]))
        self.assertEqual(resumed, project(self.delivery, 'compile'))
        self.assertEqual((resumed['upgradesUsed'], resumed['totalStalls'], resumed['retainedModel']),
                         (1, 2, UPGRADE))
        self.assertFalse(resumed['held'])
        self.assertTrue(resumed['haltEquivalent'])
        self.assertIn('narrow', resumed['actions'])
        self.assertNotIn('upgrade', resumed['actions'])
        self.attempt(7, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON, status=1, violation='upgrade_not_allowed')
        self.prepare(7, status=1)
        self.attempt(7, 'strategy', '--reason', 'Try again', status=1, violation='strategy_fields_required')
        self.attempt(7, 'strategy', *STRATEGY)
        self.prepare(7, assignment='different-worker', status=1)
        alternate = self.prepare(7)
        dispatch = alternate['dispatch']
        self.assertEqual(self.factory('dispatch', 'inspect', dispatch)['model'], UPGRADE)
        self.assertEqual(self.factory('dispatch', 'reserve', dispatch, '--digest', alternate['sha256'])['model'],
                         UPGRADE)
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive',
                     '--reason', 'Strategy writer exited without publishing')
        self.attempt(7, 'stalled', '--actual-model', 'local/smaller', status=1, violation='actual_model_mismatch')
        self.attempt(7, 'stalled', '--actual-model', UPGRADE)
        exhausted = self.inspect()
        self.assertTrue(exhausted['exhausted'])
        self.assertEqual((exhausted['totalStalls'], exhausted['upgradesUsed']), (3, 1))
        self.assertEqual(exhausted['actions'], ['ask', 'exhausted'])
        self.attempt(8, 'strategy', *STRATEGY, status=1, violation='strategy_not_allowed')
        self.prepare(8, status=1)
        dispatch = layout('paths', str(self.record), 'architecture', '1', '--role', 'author',
                          '--attempt', '8', '--worktree', str(self.root))['dispatch']
        with dispatch_slot(self.delivery, 'compile', 'worker-8', 8, dispatch, 'architecture', progress=True) as model:
            self.assertEqual(model, UPGRADE)
        resumed = self.prepare(8)
        self.assertEqual(self.factory('dispatch', 'inspect', dispatch)['model'], UPGRADE)
        self.assertEqual(self.factory('dispatch', 'reserve', dispatch, '--digest', resumed['sha256'])['model'],
                         UPGRADE)
        self.attempt(8, 'resolved', '--actual-model', UPGRADE, '--reason', 'Verified corrected input')
        after_progress = self.inspect()
        self.assertTrue(after_progress['exhausted'])
        self.assertEqual(after_progress['records'][:len(exhausted['records'])], exhausted['records'])
        self.assertEqual((after_progress['totalStalls'], after_progress['upgradesUsed'],
                          after_progress['strategiesUsed']), (3, 1, 1))
        self.prepare(9, status=1)

    def test_verified_progress_at_threshold_does_not_bypass_unknown_or_binding(self):
        self.attempt(1, 'stalled')
        self.attempt(2, 'stalled')
        self.attempt(3, 'unknown')
        slot = (self.delivery, 'compile', 'worker-4', 4, 'verified-dispatch', 'architecture')
        with self.assertRaisesRegex(Failure, 'ambiguous'), dispatch_slot(*slot, progress=True):
            self.fail('An unknown attempt must hold verified progress')
        self.attempt(3, 'stalled', status=1, violation='retry_halted')
        self.attempt(3, 'resolved')
        with self.assertRaisesRegex(Failure, 'halted'), dispatch_slot(*slot, preparing=False, progress=True):
            self.fail('Inspection cannot create the progress reservation')
        with dispatch_slot(*slot, progress=True) as model:
            self.assertIsNone(model)
        with self.assertRaisesRegex(Failure, 'different'), dispatch_slot(*slot[:-2], 'other', 'architecture', preparing=False):
            self.fail('Inspection must use the prepared dispatch')
        with dispatch_slot(*slot, preparing=False) as model:
            self.assertIsNone(model)
        self.attempt(4, 'stalled')
        self.assertEqual((self.inspect()['totalStalls'], self.inspect()['strategiesUsed']), (3, 0))

    def test_legacy_multiple_upgrades_remain_readable_but_do_not_replenish_budget(self):
        directory = self.delivery / 'retries' / 'compile'
        directory.mkdir(parents=True)
        originals = {}
        for sequence, (attempt, disposition, data) in enumerate((
            (1, 'stalled', {}), (2, 'stalled', {}),
            (3, 'upgraded', {'model': 'local/old-reasoner'}),
            (3, 'resolved', {'actual_model': 'local/old-reasoner'}),
            (4, 'stalled', {}), (5, 'stalled', {}),
            (6, 'upgraded', {'model': 'local/later-reasoner'}),
            (6, 'resolved', {'actual_model': 'local/later-reasoner'}),
        ), 1):
            record = dict(prerequisite='compile', sequence=sequence, assignment=f'worker-{attempt}',
                          attempt=attempt, disposition=disposition, **data)
            path = directory / f'record-{sequence:06}.md'
            originals[path] = f'---\n{json.dumps(record)}\n---\n# Legacy retry\n'
            path.write_text(originals[path])
        state = self.inspect()
        self.assertEqual((state['historicalUpgrades'], state['totalStalls'], state['retainedModel']),
                         (2, 4, 'local/later-reasoner'))
        self.assertTrue(state['haltEquivalent'])
        self.assertIn('narrow', state['actions'])
        self.attempt(7, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON, status=1, violation='upgrade_not_allowed')
        self.attempt(7, 'strategy', *STRATEGY)
        prepared = self.prepare(7)
        self.assertEqual(self.factory('dispatch', 'inspect', prepared['dispatch'])['model'], 'local/later-reasoner')
        self.assertEqual({path: path.read_text() for path in originals}, originals)

    def test_duplicate_attempt_cannot_replace_history_or_consume_second_stall(self):
        self.attempt(1, 'stalled')
        first = self.inspect()
        self.attempt(1, 'stalled', status=1)
        self.attempt(1, 'resolved', status=1)
        self.assertEqual(self.inspect(), first)
        self.attempt(2, 'stalled')
        self.attempt(3, 'stalled', status=1)

    def test_unknown_effects_hold_both_equivalent_and_upgraded_attempts(self):
        self.attempt(1, 'unknown')
        held = self.inspect()
        self.attempt(2, 'stalled', status=1)
        self.attempt(2, 'upgraded', '--model', 'reasoner', '--authorizer', 'orchestrator',
                     '--expected', 'AC1 compiles without errors', status=1)
        self.assertEqual(self.inspect(), held)
        self.factory('run', 'resume-check', self.record, status=1)
        self.attempt(1, 'resolved')
        self.factory('run', 'resume-check', self.record)

    def test_resume_requires_original_brief_and_linked_round(self):
        self.factory('run', 'resume-check', self.record)
        for path in (self.delivery / 'ticket-run.md', self.round):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.unlink()
                self.factory('run', 'resume-check', self.record, status=1)
                self.assertFalse(path.exists())
                path.write_bytes(original)

    def test_resume_rejects_reserved_dispatch_without_outcome_or_rewriting(self):
        instructions = self.root / 'reserved-instructions.md'
        instructions.write_text('Implement AC1 and report the compile result.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author',
                                '--assignment', 'worker-reserved', '--attempt', '1',
                                '--writer', 'implementer', '--body', instructions)
        dispatch = Path(prepared['dispatch'])
        outcome = Path(prepared['outcome'])
        launch = Path(f'{dispatch}.launch.json')
        launch.write_text(json.dumps({
            'dispatch': str(dispatch), 'outcome': str(outcome),
            'name': 'author-worker', 'assignment': 'worker-reserved',
        }))
        self.assertFalse(outcome.exists())
        originals = {path: path.read_bytes() for path in (self.round, dispatch, launch)}

        self.factory('run', 'resume-check', self.record, status=1)

        self.assertFalse(outcome.exists())
        self.assertTrue(launch.is_file())
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_resume_rejects_round_dispatch_hash_mismatch_without_rewriting(self):
        instructions = self.root / 'hash-instructions.md'
        instructions.write_text('Implement AC1 and report the compile result.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author',
                                '--assignment', 'worker-hash', '--attempt', '1',
                                '--writer', 'implementer', '--body', instructions)
        dispatch = Path(prepared['dispatch'])
        dispatch_bytes = dispatch.read_bytes()
        round_text = self.round.read_text()
        digest = prepared['sha256']
        self.assertIn(digest, round_text)
        self.round.write_text(round_text.replace(digest, '0' * 64, 1))
        changed_round = self.round.read_bytes()

        self.factory('run', 'resume-check', self.record, status=1)

        self.assertEqual(dispatch.read_bytes(), dispatch_bytes)
        self.assertEqual(self.round.read_bytes(), changed_round)

    def test_resume_rechecks_dispatch_and_accepted_original_without_repair(self):
        body = self.root / 'instructions.md'
        body.write_text('Implement AC1 and report the compile result.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author',
                                '--assignment', 'worker-1', '--attempt', '1',
                                '--writer', 'implementer', '--body', body)
        dispatch = Path(prepared['dispatch'])
        outcome = Path(prepared['outcome'])
        evidence = 'architecture/round-01/evidence/compile.txt'
        body.write_text('AC1 compiled successfully.\n')
        self.factory('evidence', 'capture', self.record, body, evidence)
        fields = self.root / 'fields.json'
        fields.write_text(json.dumps({
            'writer': 'implementer', 'status': 'COMPLETE',
            'evidence': [{'path': evidence, 'sha256': hashlib.sha256(body.read_bytes()).hexdigest()}],
        }))
        self.factory('artifact', 'publish', self.record, outcome.relative_to(self.delivery),
                     '--fields', fields, '--body', body)
        self.factory('handoff', 'accept', self.round, 'worker-1', '1', '--writer', 'implementer',
                     '--digest', hashlib.sha256(outcome.read_bytes()).hexdigest())
        ledger = self.round.read_bytes()
        self.factory('run', 'resume-check', self.record)
        for path in (dispatch, outcome):
            original = path.read_bytes()
            with self.subTest(path=path, change='missing'):
                path.unlink()
                self.factory('run', 'resume-check', self.record, status=1)
                self.assertFalse(path.exists())
            with self.subTest(path=path, change='changed body'):
                changed = original + b'Conflicting instructions or result.\n'
                path.write_bytes(changed)
                self.factory('run', 'resume-check', self.record, status=1)
                self.assertEqual(path.read_bytes(), changed)
            path.write_bytes(original)
        self.assertEqual(self.round.read_bytes(), ledger)
        self.factory('run', 'resume-check', self.record)
