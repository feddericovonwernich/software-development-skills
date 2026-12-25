import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from support.cli import FACTORY
from support.handoff import metadata
from support.rounds import RoundFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import round as rounds


class FactoryRoundTest(RoundFixture):
    def test_brief_contains_pinned_identity_and_template_sections(self):
        body = (self.delivery / 'ticket-run.md').read_text().split('---\n', 2)[2]
        for text in ('Run ID: `run-1`', 'Ticket ID: `DEM-T-001`', str(self.record), 'Project slug:',
                     'Path and risk rationale:', '`permission check` answers that', '## Checkpoint', '## Gate Rounds'):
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
        self.factory('decision', 'record', self.record, '--question', 'Which?', '--adr', 'docs/adr-1.md',
                     status=1, violation='permission_required')
        self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.round,
                     status=1, violation='dispatch_identity')
        body = self.root / 'handoff.md'
        body.write_text('Verified the summary.')
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_RUN_ID=pin['run'],
                        SOFTWARE_FACTORY_TICKET_ID=pin['ticket'], SOFTWARE_FACTORY_DELIVERY_RECORD=str(self.record)):
            self.factory('assignment', 'submit-ticket', self.record, '--body', body, status=1, violation='invalid_layout')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', ' ', status=1, violation='invalid_route')
        self.factory('round', 'create', self.record, 'code', '1', '--mode', 'full',
                     '--decision', 'Replacement', '--binding', 'b' * 64, status=1)
        self.assertEqual(self.round.read_text(), text)
        self.factory('run', 'init', 'run-1', 'DEM-T-001', '--record', self.record, '--planning-root', self.delivery,
                     status=1, violation='invalid_layout')
        for action in ('push', 'pull-request', 'merge'):
            args = ('publish', action, self.record)
            self.assertEqual(self.factory(*args, '--check')['answer'], 'ask')
            self.factory(*args, status=1, violation='permission_required')
        self.round.write_text(text.replace(str(self.record), str(self.delivery) + '//layout.json'))
        self.factory('run', 'resume-check', self.record, status=1, violation='round_identity')

    def test_round_create_retry_repairs_interrupted_brief_update(self):
        brief = self.delivery / 'ticket-run.md'
        brief_before = brief.read_bytes()
        args = ('round', 'create', self.record, 'tests', '1', '--mode', 'full',
                '--decision', 'Does test coverage satisfy AC1?', '--binding', 'b' * 64)
        self.factory(*args, '--manifest', self.root / 'outside.json', status=1, violation='invalid_manifest')
        brief.write_bytes(brief_before.replace(str(self.round).encode(), b'/outside/round.md'))
        self.factory(*args, status=1, violation='invalid_brief')
        brief.write_bytes(brief_before)
        self.factory(*args)
        original = self.delivery / 'tests/round-01/round.md'
        original_bytes = original.read_bytes()
        original_inode = original.stat().st_ino

        brief.write_bytes(brief_before)
        for damaged in (b'prefix' + original_bytes, original_bytes.replace(b'factoryBuild:', b'notBuild:')):
            original.write_bytes(damaged)
            self.factory(*args, status=1, violation='original_mismatch')
            self.assertEqual(brief.read_bytes(), brief_before)
        original.write_bytes(original_bytes)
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
        self.factory(*args, status=1, violation='round_exists')
        self.assertEqual(brief.read_bytes(), repaired_brief)
        self.assertEqual(original.read_bytes(), original_bytes)
        retained = original.with_name('binding.json')
        retained.mkdir()
        draft = self.root / 'draft.json'
        draft.write_text(json.dumps(dict(requirements=[], artifact=[], evidence=[])))
        brief.write_bytes(brief_before)
        self.factory(*args[:-2], '--inputs', draft, status=1, violation='original_mismatch')
        self.assertEqual(brief.read_bytes(), brief_before)
        brief.write_bytes(repaired_brief)
        siblings = set(self.delivery.iterdir())
        with patch.object(rounds.os, 'replace', side_effect=OSError('disk full')), self.assertRaises(OSError):
            rounds.replace(brief, {}, 'incomplete')
        self.assertEqual(set(self.delivery.iterdir()), siblings)
        self.assertEqual(brief.read_bytes(), repaired_brief)

    def test_dispatch_retry_repairs_interrupted_round_ledger(self):
        self.round = Path(self.factory('round', 'create', self.record, 'architecture', '1',
                                       '--decision', 'Design AC1', '--binding', 'a' * 64)['round'])
        instructions = self.root / 'retry-instructions.md'
        instructions.write_text('Implement AC1.\\n')
        different = self.root / 'different-instructions.md'
        different.write_text('Implement AC2.\\n')
        before = self.round.read_bytes()
        args = ('dispatch', 'prepare', self.round, 'author', '--assignment', 'code-01-author',
                '--attempt', '1', '--body', instructions)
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
        # A replay whose dispatch would differ (the writer no longer can: ADR-044) is refused.
        mismatched = ('dispatch', 'prepare', self.round, 'author', '--assignment', 'code-01-author',
                      '--attempt', '1', '--body', different)
        self.factory(*mismatched, status=1, violation='original_mismatch')
        self.assertEqual(self.round.read_bytes(), before)
        self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(dispatch.stat().st_ino, inode)

        with patch.dict(os.environ, {
            'SOFTWARE_FACTORY_BUILD': 'sha256:' + '2' * 64,
            'SOFTWARE_FACTORY_SOURCE_REVISION': '2' * 40,
        }):
            self.assertEqual(self.factory(*args)['writer'], prepared['writer'])
        self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(dispatch.stat().st_ino, inode)
        repaired_round = self.round.read_bytes()
        self.assertIn(str(dispatch).encode(), repaired_round)
        self.assertIn(prepared['sha256'].encode(), repaired_round)
        self.factory(*args, status=1)
        self.assertEqual(self.round.read_bytes(), repaired_round)
        self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(dispatch.stat().st_ino, inode)

    def test_final_verification_report_is_published_by_orchestrator(self):
        fields = self.root / 'report-fields.json'
        body = self.root / 'report.md'
        fields.write_text(json.dumps({'writer': 'orchestrator', 'status': 'BLOCKED'}))
        body.write_text('Final checks passed.\\n')
        for target, code in [('code/round-01', 'invalid_path'),
                             ('code/wrong/round-01/author/attempt-01/outcome.md', 'invalid_path'),
                             ('code/round-01/other/outcome.md', 'invalid_path'),
                             ('code/round-01/author/attempt-1/outcome.md', 'invalid_path'),
                             ('code/round-01/review/unknown/attempt-01/verdict.md', 'invalid_path'),
                             ('code/round-02/author/attempt-01/outcome.md', 'invalid_round'),
                             ('final-verification-report-02.md', 'invalid_report'),
                             ('code/round-01/author/attempt-01/verdict.md', 'invalid_artifact'),
                             ('code/round-01/review/contextual-a/attempt-01/outcome.md', 'invalid_artifact')]:
            self.factory('artifact', 'publish', self.record, target, '--fields', fields, '--body', body,
                         status=1, violation=code)
        args = ('artifact', 'publish', self.record, 'final-verification-report.md', '--fields', fields, '--body')
        self.factory(*args, self.root, status=1, violation='invalid_source')
        original = fields.read_bytes()
        fields.write_text('{')
        self.factory(*args, body, status=1, violation='invalid_source')
        for change in (dict(status='DRAFT'), dict(status='COMPLETE'),
                       dict(status='COMPLETE', checks=['passed'], revision='main', closure_sha256='a' * 64, dispatch='draft')):
            fields.write_text(json.dumps(dict(writer='orchestrator', **change)))
            self.factory(*args, body, status=1, violation='invalid_report')
        fields.write_bytes(original)
        data = self.factory(*args, body)
        report = self.delivery / 'final-verification-report.md'
        self.assertEqual(data['path'], 'final-verification-report.md')
        self.assertIn(b'writer: orchestrator', report.read_bytes())
        self.assertIn(b'Final checks passed.', report.read_bytes())
        report.with_name('final-verification-report-02.md').write_bytes(report.read_bytes())
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_report')

    def test_capture_preserves_bytes_and_digest(self):
        source = self.root / 'output.bin'
        raw = b'\x00\xfftest\r\n'
        source.write_bytes(raw)
        relative = 'code/round-01/evidence/output.bin'
        args = ('evidence', 'capture', self.record, source, relative)
        data = self.factory(*args)
        self.assertEqual(data['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual((self.delivery / relative).read_bytes(), raw)
        self.assertEqual(rounds.layout(*rounds.layout_args(self.record, 'code', 1, 'cumulative'))['round'], str(self.round))
        for scope in ('plan', 'slice-01'):
            directory = self.delivery / 'tests' / scope / 'round-01'
            directory.mkdir(parents=True)
            rounds.replace(directory / 'round.md', dict(metadata(self.round), gate='tests', scope=scope), '')
            capture = (directory / 'evidence/output.bin').relative_to(self.delivery)
            self.factory('evidence', 'capture', self.record, source, capture)
            self.assertEqual((self.delivery / capture).read_bytes(), raw)
            target = (directory / 'author/attempt-01/outcome.md').relative_to(self.delivery)
            self.factory('artifact', 'publish', self.record, target, '--fields', source, '--body', source,
                         status=1, violation='assignment_missing')
        source.write_bytes(b'replacement')
        self.factory(*args, status=1)
        self.assertEqual((self.delivery / relative).read_bytes(), raw)

    def test_capture_cannot_escape_through_path_or_symlink(self):
        source = self.root / 'output.bin'
        source.write_bytes(b'original')
        evidence = self.round.parent / 'evidence'
        evidence.mkdir(exist_ok=True)
        capture = ('evidence', 'capture', self.record)
        target = 'code/round-01/evidence/output.bin'
        for dest, code in (('code/wrong/round-01/evidence/file', 'invalid_path'),
                           ('code/round-001/evidence/file', 'invalid_path'), ('code/round-02/evidence/file', 'invalid_round')):
            self.factory(*capture, source, dest, status=1, violation=code)
        self.factory(*capture, self.root, target, status=1, violation='invalid_source')
        with patch.object(os, 'link', side_effect=OSError('disk full')):
            self.factory(*capture, source, target, status=1, violation='evidence_write')
        self.assertEqual(list(evidence.iterdir()), [])
        for name, code in (('../file', 'invalid_path'), ('missing', 'evidence_invalid')):
            self.factory('evidence', 'revision', 'HEAD', name, 'a' * 64, status=1, violation=code)
        raw = self.round.read_bytes()
        fields = metadata(self.round)
        for change in (dict(gate='tests'), dict(assignments=None)):
            rounds.replace(self.round, {**fields, **change}, '')
            self.factory(*capture, source, target, status=1, violation='invalid_round')
            self.factory('artifact', 'publish', self.record, 'code/round-01/author/attempt-01/outcome.md',
                         '--fields', source, '--body', source, status=1, violation='invalid_round')
        self.round.write_bytes(raw)
        (evidence / 'link').symlink_to(self.root, target_is_directory=True)
        for destination in (self.root / 'escaped', 'code/round-01/evidence/../../../../../../escaped',
                            'code/round-01/evidence/link/escaped'):
            with self.subTest(destination=destination):
                self.factory('evidence', 'capture', self.record, source, destination, status=1)
                self.assertFalse((self.root / 'escaped').exists())
