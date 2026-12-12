import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_factory_cli import FACTORY


class FactoryRoundTest(unittest.TestCase):
    def factory(self, *args, status=0, violation=None):
        if args[:2] == ('dispatch', 'prepare') and '--prerequisite' not in args:
            args += ('--prerequisite', 'ac1')
        result = subprocess.run([FACTORY, '--root', self.root, *args], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0, report)
        self.assertEqual(bool(report['violations']), status != 0, report)
        if violation:
            self.assertEqual(report['violations'][0]['code'], violation, report)
        return report['data']

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory round ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        (self.root / '.gitignore').write_text('.sdlc/orchestrations/\n')
        self.delivery = self.root / '.sdlc/orchestrations/run-1'
        self.record = self.delivery / 'layout.json'
        gate = getattr(self, 'initial_gate', 'code')
        self.round = self.delivery / gate / 'round-01/round.md'
        self.factory('run', 'init', 'run-1', 'DEM-T-001')
        self.factory('round', 'create', self.record, gate, '1', '--mode', 'light' if gate == 'final' else 'full',
                     '--decision', 'Does the change satisfy AC1?', '--binding', 'a' * 64)

    def test_brief_contains_pinned_identity_and_template_sections(self):
        body = (self.delivery / 'ticket-run.md').read_text().split('---\n', 2)[2]
        for text in ('Run ID: `run-1`', 'Ticket ID: `DEM-T-001`', str(self.record), 'Project slug:',
                     'Path and risk rationale:', 'Git authorization:', '## Checkpoint', '## Gate Rounds'):
            self.assertIn(text, body)

    def test_standalone_pin_and_round_cannot_be_replaced(self):
        original = self.record.read_bytes()
        pin = json.loads(original)
        self.assertEqual(pin['delivery_root'], str(self.delivery))
        self.assertIsNone(pin['factory_run'])
        self.assertEqual((pin['run'], pin['ticket']), ('run-1', 'DEM-T-001'))
        text = self.round.read_text()
        self.assertIn('Does the change satisfy AC1?', text)
        self.assertIn('a' * 64, text)
        self.factory('run', 'init', 'run-1', 'DEM-T-002', status=1)
        self.assertEqual(self.record.read_bytes(), original)
        self.factory('round', 'create', self.record, 'code', '1', '--mode', 'full',
                     '--decision', 'Replacement', '--binding', 'b' * 64, status=1)
        self.assertEqual(self.round.read_text(), text)

    def test_round_create_retry_repairs_interrupted_brief_update(self):
        brief = self.delivery / 'ticket-run.md'
        brief_before = brief.read_bytes()
        args = ('round', 'create', self.record, 'tests', '1', '--mode', 'full',
                '--decision', 'Does test coverage satisfy AC1?', '--binding', 'b' * 64)
        self.factory(*args)
        original = self.delivery / 'tests/round-01/round.md'
        original_bytes = original.read_bytes()
        original_inode = original.stat().st_ino

        brief.write_bytes(brief_before)
        mismatched = ('round', 'create', self.record, 'tests', '1', '--mode', 'full',
                      '--decision', 'Different decision', '--binding', 'c' * 64)
        self.factory(*mismatched, status=1)
        self.assertEqual(brief.read_bytes(), brief_before)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(original.stat().st_ino, original_inode)

        self.factory(*args)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(original.stat().st_ino, original_inode)
        repaired_brief = brief.read_bytes()
        self.assertIn(str(original).encode(), repaired_brief)
        self.factory(*args, status=1)
        self.assertEqual(brief.read_bytes(), repaired_brief)
        self.assertEqual(original.read_bytes(), original_bytes)

    def test_dispatch_retry_repairs_interrupted_round_ledger(self):
        self.round = Path(self.factory('round', 'create', self.record, 'architecture', '1',
                                       '--decision', 'Design AC1', '--binding', 'a' * 64)['round'])
        instructions = self.root / 'retry-instructions.md'
        instructions.write_text('Implement AC1.\\n')
        before = self.round.read_bytes()
        args = ('dispatch', 'prepare', self.round, 'author', '--assignment', 'code-01-author',
                '--attempt', '1', '--writer', 'implementer', '--body', instructions)
        build = 'sha256:' + '1' * 64
        revision = '1' * 40
        with patch.dict(os.environ, {'SOFTWARE_FACTORY_BUILD': build, 'SOFTWARE_FACTORY_SOURCE_REVISION': revision}):
            prepared = self.factory(*args)
        dispatch = Path(prepared['dispatch'])
        original = dispatch.read_bytes()
        inode = dispatch.stat().st_ino
        self.assertEqual(hashlib.sha256(original).hexdigest(), prepared['sha256'])
        self.assertIn(build.encode(), original)
        self.assertIn(revision.encode(), original)

        self.round.write_bytes(before)
        mismatched = ('dispatch', 'prepare', self.round, 'author', '--assignment', 'code-01-author',
                      '--attempt', '1', '--writer', 'different-writer', '--body', instructions)
        self.factory(*mismatched, status=1)
        self.assertEqual(self.round.read_bytes(), before)
        self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(dispatch.stat().st_ino, inode)

        with patch.dict(os.environ, {
            'SOFTWARE_FACTORY_BUILD': 'sha256:' + '2' * 64,
            'SOFTWARE_FACTORY_SOURCE_REVISION': '2' * 40,
        }):
            self.factory(*args)
        self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(dispatch.stat().st_ino, inode)
        repaired_round = self.round.read_bytes()
        self.assertIn(str(dispatch).encode(), repaired_round)
        self.assertIn(prepared['sha256'].encode(), repaired_round)
        self.factory(*args, status=1)
        self.assertEqual(self.round.read_bytes(), repaired_round)
        self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(dispatch.stat().st_ino, inode)

    def test_dispatch_preserves_both_seats_and_rejects_overwrite(self):
        body = self.root / 'instructions.md'
        body.write_text('Check AC1 against the supplied diff.\n')
        originals = {}
        for role in ('contextual-a', 'fresh-b'):
            args = ('dispatch', 'prepare', self.round, role, '--assignment', f'code-01-{role}',
                    '--attempt', '1', '--writer', f'reviewer-{role}', '--body', body)
            self.factory(*args)
            attempt = self.round.parent / 'review' / role / 'attempt-01'
            dispatch = attempt / 'dispatch.md'
            original = dispatch.read_bytes()
            self.assertIn(body.read_bytes().strip(), original)
            self.assertIn(str(attempt / 'verdict.md'), original.decode())
            originals[role] = (args, dispatch, original)
        text = self.round.read_text()
        body.write_text('Replacement instructions.\n')
        for role, (args, dispatch, original) in originals.items():
            self.assertIn(f'code-01-{role}', text)
            self.assertIn(hashlib.sha256(original).hexdigest(), text)
            self.factory(*args, status=1)
            self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(self.round.read_text(), text)

    def test_artifact_publish_requires_registered_review_writer_and_is_immutable(self):
        instructions = self.root / 'review.md'
        instructions.write_text('Review the bound artifact.\\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'contextual-a',
                                '--assignment', 'code-01-contextual-a', '--attempt', '1',
                                '--writer', 'reviewer-a', '--body', instructions)
        dispatch = Path(prepared['dispatch'])
        self.assertEqual(hashlib.sha256(dispatch.read_bytes()).hexdigest(), prepared['sha256'])
        destination = 'code/round-01/review/contextual-a/attempt-01/verdict.md'
        fields = self.root / 'artifact-fields.json'
        body = self.root / 'artifact.md'
        body.write_text('Approved on the bound revision.\\n')
        output = self.delivery / destination

        fields.write_text(json.dumps({'writer': 'someone-else'}))
        self.factory('artifact', 'publish', self.record, destination, '--fields', fields,
                     '--body', body, status=1)
        self.assertFalse(output.exists())

        fields.write_text(json.dumps({'writer': 'reviewer-a'}))
        result = self.factory('artifact', 'publish', self.record, destination,
                              '--fields', fields, '--body', body)
        self.assertEqual(result['path'], destination)
        original = output.read_bytes()
        self.assertIn(b'writer: reviewer-a', original)
        self.assertIn(b'Approved on the bound revision.', original)
        self.factory('artifact', 'publish', self.record, destination, '--fields', fields,
                     '--body', body, status=1)
        self.assertEqual(output.read_bytes(), original)

    def test_final_verification_report_is_published_by_orchestrator(self):
        fields = self.root / 'report-fields.json'
        body = self.root / 'report.md'
        fields.write_text(json.dumps({'writer': 'orchestrator', 'status': 'BLOCKED'}))
        body.write_text('Final checks passed.\\n')
        data = self.factory('artifact', 'publish', self.record, 'final-verification-report.md',
                            '--fields', fields, '--body', body)
        report = self.delivery / 'final-verification-report.md'
        self.assertEqual(data['path'], 'final-verification-report.md')
        self.assertIn(b'writer: orchestrator', report.read_bytes())
        self.assertIn(b'Final checks passed.', report.read_bytes())

    def test_capture_preserves_bytes_and_digest(self):
        source = self.root / 'output.bin'
        raw = b'\x00\xfftest\r\n'
        source.write_bytes(raw)
        relative = 'code/round-01/evidence/output.bin'
        args = ('evidence', 'capture', self.record, source, relative)
        data = self.factory(*args)
        self.assertEqual(data['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual((self.delivery / relative).read_bytes(), raw)
        source.write_bytes(b'replacement')
        self.factory(*args, status=1)
        self.assertEqual((self.delivery / relative).read_bytes(), raw)

    def test_capture_cannot_escape_through_path_or_symlink(self):
        source = self.root / 'output.bin'
        source.write_bytes(b'original')
        evidence = self.round.parent / 'evidence'
        evidence.mkdir(exist_ok=True)
        (evidence / 'link').symlink_to(self.root, target_is_directory=True)
        for destination in (self.root / 'escaped', 'code/round-01/evidence/../../../../../../escaped',
                            'code/round-01/evidence/link/escaped'):
            with self.subTest(destination=destination):
                self.factory('evidence', 'capture', self.record, source, destination, status=1)
                self.assertFalse((self.root / 'escaped').exists())
