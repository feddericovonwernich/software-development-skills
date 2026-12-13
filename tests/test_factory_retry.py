import hashlib
import json
from pathlib import Path
import unittest

import test_factory_round


class FactoryRetryTest(unittest.TestCase):
    initial_gate = 'architecture'
    setUp = test_factory_round.FactoryRoundTest.setUp
    factory = test_factory_round.FactoryRoundTest.factory

    def inspect(self):
        return self.factory('retry', 'inspect', self.record, 'compile')

    def attempt(self, number, disposition, *options, prerequisite='compile', status=0):
        self.factory('retry', 'record', self.record, prerequisite,
                     '--assignment', f'worker-{number}', '--attempt', str(number),
                     '--disposition', disposition, *options, status=status)

    def test_stalls_survive_replacement_and_allow_only_one_targeted_upgrade(self):
        self.attempt(1, 'stalled')
        first = self.inspect()
        self.attempt(2, 'stalled')
        stopped = self.inspect()
        self.assertNotEqual(first, stopped)
        self.attempt(3, 'stalled', status=1)
        self.attempt(3, 'upgraded', status=1)
        self.assertEqual(self.inspect(), stopped)
        body = self.root / 'instructions.md'
        body.write_text('Resolve compilation error')
        dispatch = ('dispatch', 'prepare', self.round, 'author', '--prerequisite', 'compile',
                    '--assignment', 'worker-3', '--attempt', '3', '--writer', 'worker', '--body', body)
        self.factory(*dispatch, status=1)
        self.assertEqual(self.factory('retry', 'inspect', self.record, 'documentation')['records'], [])
        target = ('--authorizer', 'orchestrator', '--expected', 'AC1 compiles without errors',
                  '--prior-model', 'small', '--reason', 'Diagnosis stalled', '--policy', 'approved')
        for invalid in ('reasoner-a', 'local/\ufeffreasoner'):
            self.attempt(3, 'upgraded', '--model', invalid, *target, status=1)
            self.assertEqual(self.inspect(), stopped)
        self.attempt(3, 'upgraded', '--model', 'local/reasoner-a', *target)
        upgraded = self.inspect()
        self.assertNotEqual(upgraded, stopped)
        self.attempt(4, 'upgraded', '--model', 'local/reasoner-b', *target, status=1)
        self.attempt(5, 'stalled', prerequisite='documentation')
        self.assertEqual(self.inspect(), upgraded)
        prepared = self.factory(*dispatch)
        self.assertEqual(self.factory('dispatch', 'inspect', prepared['dispatch'])['model'], 'local/reasoner-a')
        self.attempt(3, 'unknown')
        self.attempt(6, 'resolved', '--actual-model', 'local/reasoner-a', status=1)
        self.factory('run', 'resume-check', self.record, status=1)
        self.attempt(3, 'resolved', '--actual-model', 'local/reasoner-a')
        self.assertFalse(self.inspect()['held'])
        self.attempt(7, 'stalled')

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
