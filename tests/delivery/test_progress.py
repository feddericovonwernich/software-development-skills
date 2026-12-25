import hashlib
import os
import subprocess
import sys
from unittest.mock import patch

from support.cli import FACTORY
from support.handoff import HandoffFixture, metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.cli import _progress


class FactoryProgressTest(HandoffFixture):
    initial_gate = 'final'

    def disposition(self, dispatch, fields):
        """The published disposition, or the code of the refusal."""
        try:
            _progress.publish_fields(self.root, dispatch, fields)
        except Failure as exc:
            return exc.code
        return fields['disposition']

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)

    def test_dirty_baseline_tracks_deletions_new_ignored_files_and_later_commits(self):
        (self.root / '.gitignore').write_text('.sdlc/\ngenerated/\nother-generated/\n')
        product = self.root / 'product.txt'
        product.write_text('original\n')
        removed = self.root / 'remove.txt'
        removed.write_text('retire this\n')
        outside = self.root / 'outside.txt'
        outside.write_text('preexisting unrelated addition\n')
        self.git('add', '.gitignore', 'product.txt', 'remove.txt')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Baseline')
        product.write_text('preexisting dirty change\n')
        (self.root / 'generated').mkdir()
        (self.root / 'other-generated').mkdir()
        dispatch = {'gate': 'code', 'role': 'author'}
        _progress.baseline(self.root, dispatch, ['generated/', 'product.txt', 'remove.txt'])
        (self.delivery / 'progress-noise').write_text('ignore')
        (self.root / 'other-generated/debug').write_text('ignore')
        (self.root / 'generated/current').symlink_to('../product.txt')
        added = self.root / 'generated/added.txt'
        added.write_text('generated product\n')
        product.write_text('revised\n')
        removed.unlink()
        self.git('add', '-u')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Product')
        progress = _progress.observe(self.root, dispatch, [])
        self.assertEqual(list(progress['changed_paths']), ['generated/added.txt', 'generated/current', 'product.txt', 'remove.txt'])
        self.assertEqual(progress['changed_paths']['generated/current'],
                         {'mode': '120000', 'sha256': hashlib.sha256(b'../product.txt').hexdigest()})
        self.assertEqual(progress['changed_paths']['product.txt'],
                         {'mode': '100644', 'sha256': hashlib.sha256(b'revised\n').hexdigest()})
        self.assertIsNone(progress['changed_paths']['remove.txt'])
        self.assertEqual(progress['outside_scope'], [])
        outside.write_text('new unrelated edit\n')
        self.assertEqual(_progress.observe(self.root, dispatch, [])['outside_scope'], ['outside.txt'])

        # Replace the regular file after inspection but before the kernel opens it.
        open_file = os.open

        def swap(path, *args, **kwargs):
            if path == product:
                product.unlink()
                os.mkfifo(product)
            return open_file(path, *args, **kwargs)

        with patch.object(os, 'open', swap):
            self.assertEqual(_progress.observe(self.root, dispatch, [])['error'], 'observation_failed')

    def test_publication_inputs_are_not_product_changes(self):
        log = self.root / 'check.log'
        log.write_text('old result\n')
        self.git('add', 'check.log')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Baseline')
        body = self.root / 'body.md'
        for writes in ([], ['check.log', 'body.md']):
            with self.subTest(writes=writes):
                dispatch = {'gate': 'code', 'role': 'author'}
                _progress.baseline(self.root, dispatch, writes)
                log.write_text(f'checked {writes}\n')
                body.write_text(f'completed {writes}\n')
                digest = hashlib.sha256(log.read_bytes()).hexdigest()
                fields = {'status': 'COMPLETE', 'evidence': [
                    {'path': f'final/round-01/evidence/worktree/{digest}/check.log', 'sha256': digest}]}
                with self.assertRaises(Failure) as refused:
                    _progress.publish_fields(self.root, dispatch, fields, [body])
                self.assertEqual(refused.exception.code, 'continuation_required')

    def test_captured_explicit_deliverable_with_separate_result_keeps_progress(self):
        product = self.root / 'count.py'
        dispatch = {'gate': 'code', 'role': 'fixer'}
        with self.assertRaises(Failure) as unsafe:
            _progress.baseline(self.root, dispatch, ['.git/config'])
        self.assertEqual(unsafe.exception.code, 'invalid_path')
        _progress.baseline(self.root, dispatch, ['count.py'])
        product.write_text('print(2)\n')
        digest = hashlib.sha256(product.read_bytes()).hexdigest()
        capture = {'path': f'code/round-01/evidence/worktree/{digest}/count.py', 'sha256': digest}
        for result, expected in ((digest, 'continuation_required'), ('a' * 64, 'COMPLETE')):
            fields = {'status': 'COMPLETE', 'evidence': [capture, {
                'path': f'code/round-01/evidence/authored/{result}/result.md', 'sha256': result}]}
            self.assertEqual(self.disposition(dispatch, fields), expected)
        self.assertEqual(fields['progress']['changed_paths']['count.py']['sha256'], digest)
        _progress.baseline(self.root, dispatch, ['count.py'])
        self.assertEqual(self.disposition(dispatch, fields), 'continuation_required')

    def test_duplicate_bytes_and_basename_do_not_hide_an_unrelated_product(self):
        dispatch = {'gate': 'code', 'role': 'author'}
        _progress.baseline(self.root, dispatch, [])
        for folder in ('src', 'scratch'):
            (self.root / folder).mkdir()
            (self.root / folder / 'result.txt').write_bytes(b'0\n')
        digest = hashlib.sha256(b'0\n').hexdigest()
        fields = {'status': 'COMPLETE', 'evidence': [
            {'path': f'final/round-01/evidence/worktree/scratch/{digest}/result.txt', 'sha256': digest}]}
        _progress.publish_fields(self.root, dispatch, fields)
        self.assertEqual(list(fields['progress']['changed_paths']), ['src/result.txt'])
        self.assertEqual(fields['progress']['publication_inputs'], ['scratch/result.txt'])

    def test_cosmetic_edits_match_both_committed_and_dirty_baselines(self):
        root = self.root / 'sha256'
        self.git('init', '--object-format=sha256', str(root))
        files = {'result.py': 'def count():\n    return "a b"\n', 'count.ts': 'const n = 1;', 'count.go': 'const n = 1'}
        for name, text in files.items():
            (root / name).write_text(text)
        self.git('-C', str(root), 'add', '.')
        self.git('-C', str(root), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Baseline')
        product = root / 'result.py'
        for note in ('first', 'second'):
            dispatch = {'gate': 'code', 'role': 'author', 'persistence': True}
            _progress.baseline(root, dispatch, files)
            product.write_text(f'# {note}\ndef count():\n    return  "a b"  # {note}\n')
            for name in ('count.ts', 'count.go'):
                (root / name).write_text(f'{files[name]} // {note}\n')
            pairs = _progress.observe(root, dispatch, [])['fingerprints']
            for name in files:
                self.assertEqual(pairs[name]['before'], pairs[name]['after'], name)
        product.write_text('def count():\n    return "ab"\n')
        pair = _progress.observe(root, dispatch, [])['fingerprints']['result.py']
        self.assertNotEqual(pair['before'], pair['after'])

    def test_progress_preserves_operators_indentation_and_preprocessor_directives(self):
        edits = {
            'floor.py': ('def rate(n): return n // 4\n', 'def rate(n): return n // 2\n'),
            'branch.py': ('def f(x):\n    if x:\n        x += 1\n    return x\n',
                          'def f(x):\n    if x:\n        x += 1\n        return x\n'),
            'limits.h': ('#define COUNT 1\n', '#define COUNT 2\n'),
            'config.yaml': ('mode:\n  enabled: true\n', 'mode:\nenabled: true\n'),
        }
        for name, (before, _) in edits.items():
            (self.root / name).write_text(before)
        dispatch = {'gate': 'code', 'role': 'author', 'persistence': True}
        _progress.baseline(self.root, dispatch, edits)
        for name, (_, after) in edits.items():
            (self.root / name).write_text(after)
        pairs = _progress.observe(self.root, dispatch, [])['fingerprints']
        for name in edits:
            self.assertNotEqual(pairs[name]['before'], pairs[name]['after'], name)

    def test_protected_checkout_and_retained_inputs_are_not_product_progress(self):
        review = self.review_round()
        verdicts = self.approve_round(review, self.evidence)
        decision = metadata(review)
        dispatch = {'record': str(self.record), 'role': 'author', 'gate': 'documentation',
                    'approved_inputs': {str(review): {'binding': decision['binding'],
                                                      'verdicts': [decision['assignments'][0]['outcome_sha256']]}}}
        _progress.baseline(self.root, dispatch, [])
        self.assertEqual(_progress.observe(self.root, dispatch, [])['protected_inputs'],
                         {'changed_paths': [], 'retained_intact': True})
        (self.root / 'design.md').write_text('Replace the approved design')
        verdicts['independent'].write_text('Replace the retained approval')
        progress = _progress.observe(self.root, dispatch, [])
        self.assertEqual(progress['changed_paths'], {})
        self.assertEqual(progress['protected_inputs'], {'changed_paths': ['design.md'], 'retained_intact': False})

    def test_repair_with_changed_code_still_needs_new_proof(self):
        dispatch = {'gate': 'code', 'role': 'fixer', 'fresh_after_repair': ['a' * 64]}
        _progress.baseline(self.root, dispatch, ['product.py'])
        (self.root / 'product.py').write_text('def run(): return True\n')
        for digest, expected in [('a', 'continuation_required'), ('b', 'COMPLETE')]:
            fields = {'status': 'COMPLETE', 'evidence': [{'path': 'proof.log', 'sha256': digest * 64}]}
            self.assertEqual(self.disposition(dispatch, fields), expected)

    def test_missing_deliverable_is_not_a_substantiated_blocker(self):
        dispatch = {'gate': 'code', 'role': 'author'}
        _progress.baseline(self.root, dispatch, [])
        for category, evidence, expected in (
                ('missing_deliverable', [{'path': 'proof.log'}], 'NO_PROGRESS'),
                ('dependency', [], 'NO_PROGRESS'),
                ('dependency', [{'path': 'proof.log'}], 'IMPEDIMENT'),
                ('authorization', [], 'IMPEDIMENT')):
            with self.subTest(category=category, evidence=evidence):
                fields = {'status': 'BLOCKED', 'evidence': evidence,
                          'impediment': dict(category=category, operation='Run candidate', observation='Unavailable',
                                             impact='Cannot verify result', resolution='Restore readiness')}
                _progress.publish_fields(self.root, dispatch, fields)
                self.assertEqual((fields['status'], fields['disposition']), ('BLOCKED', expected))
        fields = {'status': 'BLOCKED', 'disposition': 'PARTIAL'}
        (self.root / 'product.py').write_text('def progress(): return 1\n')
        _progress.publish_fields(self.root, dispatch, fields)
        self.assertEqual((fields['status'], fields['disposition']), ('BLOCKED', 'PARTIAL'))
        self.assertEqual(list(fields['progress']['changed_paths']), ['product.py'])
