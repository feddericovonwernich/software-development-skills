from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

from guards.rules.tests import process_policy
from support import ROOT, factory_process
from support.cli import FACTORY, project


def frontmatter(path):
    return yaml.safe_load(path.read_text().split('---', 2)[1])


class FactoryAllocationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory allocation ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'planning'
        self.folder = project(self.root)
        self.note = self.folder / 'project.md'
        policies = ROOT / 'resources/obsidian-vault/tickets-system'
        for path in policies.glob('*.md'):
            shutil.copy(path, self.folder.parent)
        shutil.copytree(policies / 'templates', self.folder.parent / 'templates')
        self.authorized = ('--authority', self.root, '--compatible')

    def configure(self, metadata):
        self.note.write_text('---\n' + yaml.safe_dump(metadata) + '---\n# Demo\n[[Keep this link]]\n')

    def legacy(self, shared_r=False):
        metadata = frontmatter(self.note)
        del metadata['nextTicketNumbers']
        metadata['nextTicketNumber'] = 80
        if shared_r:
            del metadata['nextIntakeNumber']
            metadata['ticketTypes']['R'] = {'name': 'Request Intake', 'level': 'ticket'}
            metadata['intakeFilingLocation'] = 'requests'
            (self.folder / 'requests').mkdir()
        return metadata

    def snapshot(self):
        return {p: p.read_bytes() if p.is_file() else None for p in self.folder.rglob('*.md')}

    def create(self, code, name='show-results', *extra, flags=None, reject=False):
        args = ['intake'] if code is None else ['ticket']
        args.extend(['create', 'demo', name])
        if code is not None:
            args.extend(['--type', code])
        args.extend(self.authorized if flags is None else flags)
        if reject:
            before = self.snapshot()
        result = factory_process.run([FACTORY, '--root', self.root, *args, *extra], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], not reject, report)
        if reject:
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(report['violations'])
            self.assertEqual(self.snapshot(), before)
            return report['violations'][0]['code']
        self.assertEqual(result.returncode, 0, result.stderr)
        data = report['data']
        self.assertTrue((self.root / data['path']).is_file(), data)
        return data

    def test_requires_designated_checkout_and_compatibility(self):
        other = self.root.parent / 'other'
        project(other)
        for code in ('T', None):
            for flags in (('--compatible',), ('--authority', other, '--compatible'),
                          ('--authority', self.root)):
                with self.subTest(code=code, flags=flags):
                    self.create(code, flags=flags, reject=True)
        for name in ('TICKETS', 'REQUIREMENTS'):
            policy = self.folder.parent / f'{name}-CONSTITUTION.md'
            original = policy.read_bytes()
            policy.write_text('Legacy numbering only')
            self.assertEqual(self.create('T', reject=True), 'allocation_failed')
            policy.write_bytes(original)

    def test_drafts_use_their_own_templates_and_sequences(self):
        evidence = {
            'feedback_entry_ids': 'worker-1:1',
            'actor_role': 'reviewer',
            'run_ticket': 'run-1 DEM-T-001',
            'observation': 'The handoff omitted a required path',
            'impact': 'The reviewer could not locate the artifact',
            'affected_tool': 'dispatch instructions',
        }
        evidence_path = self.root / 'sanitized-evidence.json'
        evidence_path.write_text(json.dumps(evidence))
        self.create('PI', reject=True)
        for code, directory, entity, label, section in (
            ('T', 'tickets', 'ticket', 'Ticket', 'Traceability:'),
            ('E', 'epics', 'epic', 'Epic', 'Hypothesis:'),
            ('PI', 'tickets', 'ticket', 'Ticket', 'User Story:'),
            (None, 'intakes', 'request-intake', 'Request Intake', 'Conversation Evidence:'),
        ):
            with self.subTest(code=code):
                extra = ('--evidence', evidence_path) if code == 'PI' else ()
                data = self.create(code, 'show-results', *extra)
                identifier = f'DEM-{code or "R"}-001'
                self.assertEqual(data['id'], identifier)
                path = self.root / data['path']
                self.assertEqual(path, self.folder / directory / f'{identifier}-show-results.md')
                metadata = frontmatter(path)
                written = path.read_text().split('---', 2)[1]
                self.assertNotIn("'", written)  # The YAML style Markdown formatters keep (#183).
                self.assertIn(f'created: "{metadata["created"]}"', written)
                self.assertEqual(metadata['entity'], entity)
                self.assertEqual(metadata['status'], 'Draft')
                self.assertEqual(metadata['projectKey'], 'DEM')
                if code == 'PI':
                    self.assertEqual(metadata['queue'], 'process-improvement')
                    content = path.read_text()
                    for value in evidence.values():
                        self.assertIn(value, content)
                    self.assertIn('- [ ] Intake interpretation was explicitly confirmed', content)
                    self.assertNotIn('Confirmation Evidence:', content)
                body = path.read_text().splitlines()
                self.assertIn(f'{label} ID: {identifier}', body)
                self.assertIn(section, body)

    @process_policy.real_processes('concurrency')
    def test_pi_allocation_serializes_feedback_and_authorized_template_is_ready(self):
        from support.vault import INTAKE, SOURCE, TICKET
        evidence = self.root / 'pi.json'
        fields = dict(feedback_entry_ids='alice:1, bob:2', actor_role='alice/author', run_ticket='run DEM-T-001',
                      observation='Counts missing', impact='Cannot verify', affected_tool='summary')
        evidence.write_text(json.dumps(fields))
        command = [FACTORY, '--root', self.root, 'ticket', 'create', 'demo', 'Summary', '--type', 'PI',
                   *self.authorized, '--evidence', evidence]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: subprocess.run(command, capture_output=True), range(2)))
        self.assertCountEqual([r.returncode for r in results], [0, 1])
        for ids in ('bob:2, charlie:1', 'alice:1', 'new:1, new:1', 'invalid'):
            evidence.write_text(json.dumps(dict(fields, feedback_entry_ids=ids)))
            self.create('PI', 'Retry', '--evidence', evidence, reject=True)
        self.assertEqual(frontmatter(self.note)['nextTicketNumbers']['PI'], 2)
        (self.folder / 'intakes').mkdir()
        (self.folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE.replace('DEM-T-001', 'DEM-PI-001'))
        path = self.folder / 'tickets/DEM-PI-001-summary.md'
        draft = path.read_text()
        ready = draft.replace('status: Draft', 'status: Ready').replace('Epic-Linked | Standalone', 'Standalone')
        ready = ready.replace('Owner:\n', 'Owner: Sam\n').replace('Source intake:', SOURCE)
        ready = (ready.split('- Standalone Rationale:')[0] + TICKET[TICKET.index('- Standalone Rationale:'):].split('## Definition')[0]
                 + draft[draft.index('## Sanitized Evidence'):].replace('[ ]', '[x]'))
        validate = [FACTORY, '--root', self.root, 'ticket', 'validate', 'demo', 'DEM-PI-001']
        for text, flags, status in [(ready, [], 1), (ready, ['--allow-pi'], 0),
                                    (ready.replace('Counts missing', ''), ['--allow-pi'], 1),
                                    (ready.replace('[x]', '[ ]', 1), ['--allow-pi'], 1)]:
            path.write_text(text)
            result = factory_process.run([*validate, *flags], capture_output=True)
            self.assertEqual(result.returncode, status, result.stdout)

    def test_counter_patch_preserves_comments_flow_style_crlf_and_body(self):
        original = self.note.read_text().replace('  T: 1', '  T: 1  # assigned locally').replace(
            'name: Demo', 'name: "Demo"  # keep\nlocal: [one, two]')
        raw = original.replace('\n', '\r\n').encode()
        self.note.write_bytes(raw)
        self.note.chmod(0o640)
        self.create('T')
        self.assertEqual(self.note.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.note.read_bytes(), raw.replace(b'T: 1  #', b'T: 2  #'))

    @process_policy.real_processes('concurrency')
    def test_concurrent_allocations_do_not_lose_counter_updates(self):
        codes = ('T', 'E', None, 'T', None, 'E')
        with ThreadPoolExecutor(max_workers=len(codes)) as pool:
            results = list(pool.map(self.create, codes))
        self.assertCountEqual([item['id'] for item in results],
                              [f'DEM-{code}-{n:03}' for code in 'TER' for n in (1, 2)])
        metadata = frontmatter(self.note)
        self.assertEqual(metadata['nextTicketNumbers'], {'T': 3, 'E': 3, 'PI': 1})
        self.assertEqual(metadata['nextIntakeNumber'], 3)

    @process_policy.real_processes('crash-injection')
    def test_post_publication_counter_failure_recovers_from_inventory(self):
        interrupt = """
import runpy, sys
from pathlib import Path
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def fail_counter(event, args):
    if event == 'os.rename' and Path(args[1]).name == 'project.md':
        raise OSError('counter update interrupted')
sys.addaudithook(fail_counter)
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        before = self.note.read_bytes()
        result = subprocess.run([sys.executable, '-B', '-c', interrupt, FACTORY, '--root', self.root,
                                 'ticket', 'create', 'demo', 'first', '--type', 'T', *self.authorized],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['violations'][0]['code'], 'stale_counter')
        original = self.folder / 'tickets/DEM-T-001-first.md'
        saved = original.read_bytes()
        self.assertEqual(self.note.read_bytes(), before)
        self.assertEqual(self.create('T', 'second')['id'], 'DEM-T-002')
        self.assertEqual(original.read_bytes(), saved)
        self.assertEqual(frontmatter(self.note)['nextTicketNumbers']['T'], 3)

    def test_stale_counters_do_not_overwrite_published_notes_or_reuse_gaps(self):
        original = self.note.read_bytes()
        occupied = self.folder / 'tickets/DEM-T-001-show-results.md'
        occupied.mkdir(parents=True)
        self.assertEqual(self.create('T', reject=True), 'allocation_failed')
        occupied.rmdir()
        self.create('T')
        self.create(None)
        self.note.write_bytes(original)
        existing = self.snapshot()
        self.assertEqual(self.create('T')['id'], 'DEM-T-002')
        self.assertEqual(self.create(None)['id'], 'DEM-R-002')
        for path, content in existing.items():
            if path != self.note:
                self.assertEqual(path.read_bytes(), content)
        (self.folder / 'tickets/DEM-T-999-old.md').write_text('Ticket ID: DEM-T-999\n')
        (self.folder / 'tickets/DEM-T-1000-new.md').write_text('Ticket ID: DEM-T-1000\n')
        (self.folder / 'DEM-R-015-archived.md').write_text('Earlier filename-only intake\n')
        self.assertEqual(self.create('T')['id'], 'DEM-T-1001')
        self.assertEqual(self.create(None)['id'], 'DEM-R-016')

    def test_duplicate_issued_ids_block_publication(self):
        path = self.folder / 'unreadable.md'
        path.symlink_to(self.note)
        self.assertEqual(self.create('T', reject=True), 'allocation_failed')
        path.unlink()
        path.write_bytes(b'\xff')
        self.assertEqual(self.create(None, reject=True), 'allocation_failed')
        path.rename(path.with_suffix('.bin'))  # Non-note attachments do not enter the inventory.
        for code in ('T', None):
            with self.subTest(code=code):
                path = self.root / self.create(code)['path']
                duplicate = path.with_name(path.stem + '-copy.md')
                shutil.copy(path, duplicate)
                self.create(code, reject=True)
                duplicate.unlink()

    def test_mixed_metadata_blocks_both_allocators(self):
        metadata = self.legacy(shared_r=True)
        metadata['nextIntakeNumber'] = 1
        self.configure(metadata)
        for code in ('T', None):
            self.create(code, reject=True)
        del metadata['ticketTypes']['R']
        metadata['nextTicketNumbers'] = {'E': 1, 'T': 1, 'PI': 1}
        self.configure(metadata)
        for code in ('T', None):
            self.create(code, reject=True)

    def test_legacy_migration_seeds_each_type_from_inventory_and_preserves_unknown_data(self):
        metadata = self.legacy()
        metadata['custom'] = {'owners': ['Taylor', 'Lee']}
        metadata['nextIntakeNumber'] = 37
        self.configure(metadata)
        local = 'custom: {owners: [Taylor, Lee]}  # maintained by planning\n# counter history\n'
        self.note.write_text(self.note.read_text().replace('custom:\n  owners:\n  - Taylor\n  - Lee\n', local))
        epic = self.folder / 'epics/DEM-E-013-launch.md'
        epic.write_text('Epic ID: DEM-E-013\n')
        self.assertEqual(self.create('T')['id'], 'DEM-T-001')
        del metadata['nextTicketNumber']
        metadata['nextTicketNumbers'] = {'E': 14, 'T': 2, 'PI': 1}
        self.assertEqual(frontmatter(self.note), metadata)
        self.assertIn('# Demo\n[[Keep this link]]\n', self.note.read_text())
        self.assertEqual(epic.read_text(), 'Epic ID: DEM-E-013\n')
        self.assertIn(local, self.note.read_text())
        self.assertEqual(self.create(None)['id'], 'DEM-R-037')

    def test_legacy_removal_preserves_next_sibling_comments_and_spacing(self):
        self.configure(self.legacy(shared_r=True))
        comment = b'  # This type belongs to ops\n\n  # Keep the indentation\n'
        before = self.note.read_bytes().replace(b'  T:', comment + b'  T:').replace(b'\n', b'\r\n')
        self.note.write_bytes(before)
        sibling = before[before.index(b'  # This type'):]
        self.create(None)
        self.assertTrue(self.note.read_bytes().endswith(sibling))

    def test_reserved_r_separates_only_on_intake_allocation(self):
        self.create('R', reject=True)
        metadata = self.legacy(shared_r=True)
        self.configure(metadata)
        (self.folder / 'requests/DEM-R-007-prior.md').write_text('Request Intake ID: DEM-R-007\n')
        self.create('R', reject=True)
        self.assertEqual(self.create('T')['id'], 'DEM-T-080')
        metadata['nextTicketNumber'] = 81
        self.assertEqual(frontmatter(self.note), metadata)
        intake = self.create(None)
        self.assertEqual(intake['id'], 'DEM-R-008')
        self.assertEqual((self.root / intake['path']).parent, self.folder / 'requests')
        del metadata['ticketTypes']['R']
        metadata['nextIntakeNumber'] = 9
        self.assertEqual(frontmatter(self.note), metadata)
        self.assertEqual(self.create('E')['id'], 'DEM-E-001')
        self.assertEqual(frontmatter(self.note)['nextTicketNumbers'], {'T': 81, 'E': 2, 'PI': 1})

    def test_number_existing_intake_changes_only_unallocated_id_once(self):
        path = self.folder / 'prior-request.md'
        original = '''---
entity: request-intake
projectKey: DEM
status: Confirmed
custom: [one, two]
---
Request Intake ID: Unallocated
Title: Original title
Project Note: [[demo/project]]
Confirmation Evidence:
- Confirming phrase/event: "Yes, keep this scope."
'''
        path.write_text(original)
        outside = self.root / 'outside.md'
        outside.write_text(original)
        for bad in (outside, self.folder / '..' / self.folder.name / path.name):
            self.assertEqual(self.create(None, 'prior-request', '--existing', bad, reject=True), 'allocation_failed')
            self.assertEqual(outside.read_text(), original)
        data = self.create(None, 'prior-request', '--existing', path.relative_to(self.root))
        self.assertEqual(data['id'], 'DEM-R-001')
        self.assertEqual(self.root / data['path'], path)
        self.assertEqual(path.read_text(), original.replace('Unallocated', 'DEM-R-001'))
        self.assertEqual(frontmatter(self.note)['nextIntakeNumber'], 2)
        self.create(None, 'prior-request', '--existing', path, reject=True)
