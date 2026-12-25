import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import yaml

from guards.rules.tests import process_policy
from support import ROOT, factory_process
from support.cli import FACTORY, project


TYPES = {'E': {'name': 'Epic', 'level': 'epic'}, 'T': {'name': 'Task', 'level': 'ticket'}}
PI = {'name': 'Process Improvement', 'level': 'ticket'}

# Interrupt the real CLI only after staging, or let another writer win publication.
INTERRUPT = '''
from pathlib import Path
import runpy, sys

fault = sys.argv.pop(1)
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))

def interrupt(event, args):
    if event == 'os.link' and Path(args[1]).name == 'project.md':
        print('reached publication', file=sys.stderr)
        if fault == 'race':
            with Path(args[1]).open('x') as output:
                output.write('other writer')
        else:
            raise OSError('publication interrupted')

sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''


class FactoryBootstrapTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory bootstrap ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'planning'
        shutil.copytree(ROOT / 'resources/obsidian-vault', self.root / 'obsidian-vault')
        self.system = self.root / 'obsidian-vault/tickets-system'
        self.workspace = self.base / 'implementation'
        self.workspace.mkdir()
        self.folder = self.system / 'new-app'
        self.app = self.workspace / 'new-app'

    def snapshot(self, root):
        return {p: (p.lstat().st_ctime_ns, p.read_bytes() if p.is_file() else None)
                for p in (root, *root.rglob('*'))}

    def bootstrap(self, action, *options, slug='new-app', key='APP2', name='New App',
                  workspace=None, ok=True, fault=None):
        readonly = action == 'check' or (not ok and not fault)
        if readonly:
            before = self.snapshot(self.base)
        prefix = [sys.executable, '-c', INTERRUPT, fault] if fault else []
        location = [] if '--reuse-root' in options else ['--workspace', workspace or self.workspace]
        result = factory_process.run(
            [*prefix, FACTORY, '--root', self.root, 'project', action, slug, '--key', key,
             '--name', name, *location, *options],
            cwd=self.base, capture_output=True, text=True, timeout=10,
        )
        if readonly:
            self.assertEqual(self.snapshot(self.base), before)
        if fault:
            self.assertIn('reached publication', result.stderr)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], ok)
        self.assertEqual(bool(report['violations']), not ok)
        return report

    def test_check_is_read_only_and_init_seeds_every_custom_type(self):
        types = {'M': {'name': 'Milestone', 'level': 'epic'},
                 'BUG': {'name': 'Bug', 'level': 'ticket'}}
        name = 'Launch: #2'
        for action in ('check', 'init'):
            self.bootstrap(action, '--types', json.dumps(types), name=name)
        self.assertTrue(self.app.is_dir())
        self.assertEqual(set(self.folder.iterdir()), {
            self.folder / 'epics', self.folder / 'tickets', self.folder / 'project.md'})
        for directory in ('epics', 'tickets'):
            self.assertTrue((self.folder / directory).is_dir())
        metadata = yaml.safe_load((self.folder / 'project.md').read_text().split('---\n', 2)[1])
        self.assertTrue((self.folder / 'project.md').read_bytes().endswith(f'---\n\n# {name}\n'.encode()))
        self.assertEqual(metadata['name'], name)
        self.assertEqual(metadata['projectKey'], 'APP2')
        self.assertEqual(metadata['ticketTypes'], {**types, 'PI': PI})
        self.assertEqual(metadata['nextTicketNumbers'], {'M': 1, 'BUG': 1, 'PI': 1})
        self.assertEqual(metadata['nextIntakeNumber'], 1)
        self.assertNotIn('nextTicketNumber', metadata)

    def test_invalid_inputs_never_create_either_scaffold(self):
        for inputs in ({'slug': '../escape'}, {'slug': 'not--kebab'}, {'key': 'app'},
                       {'key': 'A-B'}, {'name': '   '}, {'workspace': 'implementation'},
                       {'workspace': self.base / 'missing'}, {'workspace': self.system}):
            with self.subTest(inputs=inputs):
                self.bootstrap('init', ok=False, **inputs)
        self.bootstrap('init', '--workspace-slug', '../escape', ok=False)

    def test_rejects_malformed_or_reserved_types(self):
        for types in ('{', '[]', json.dumps({'T': TYPES['T']}), json.dumps({'E': TYPES['E']}),
                      json.dumps({**TYPES, 'X': {'name': 'Extra', 'level': 'story'}}),
                      json.dumps({**TYPES, 'PI': {'name': 'Product Idea', 'level': 'ticket'}}),
                      json.dumps({**TYPES, 'R': {'name': 'Request Intake', 'level': 'ticket'}})):
            with self.subTest(types=types):
                self.bootstrap('init', '--types', types, ok=False)

    def test_key_collision_and_existing_vault_directory(self):
        project(self.root)
        self.bootstrap('check', key='DEM', ok=False)
        self.bootstrap('init', key='DEM', ok=False)
        self.folder.mkdir()
        self.bootstrap('init', ok=False)

    def test_preserved_incompatible_policies_block_bootstrap(self):
        for policy, field in (('TICKETS', 'nextTicketNumbers'), ('REQUIREMENTS', 'nextIntakeNumber')):
            with self.subTest(policy=policy):
                path = self.system / f'{policy}-CONSTITUTION.md'
                original = path.read_text()
                path.write_text(original.replace(field, 'nextTicketNumber'))
                self.bootstrap('init', ok=False)
                path.write_text(original)

    def test_undecodable_policy_is_refused_like_a_missing_one(self):
        # ADR-010: bootstrap reads its policies as allocation does, so a non-UTF-8 one is a refusal, not a crash.
        path = self.system / 'OBSIDIAN-USAGE.md'
        for damage in (lambda: path.write_bytes(b'\xff\xfe'), path.unlink):
            damage()
            report = self.bootstrap('check', ok=False)
            self.assertEqual(report['violations'][0]['code'], 'bootstrap_invalid')
            self.assertIn('Cannot read governing policies', report['violations'][0]['message'])

    def test_rejects_symlinks_including_broken_and_approved_destinations(self):
        for destination in (self.folder, self.app):
            for target in (self.base / 'missing', self.base / 'planning', destination.parent / 'other'):
                with self.subTest(destination=destination, target=target):
                    destination.symlink_to(target, target_is_directory=True)
                    options = ('--reuse', self.app) if destination == self.app else ()
                    self.bootstrap('init', *options, ok=False)
                    destination.unlink()
        self.app.write_text('not a directory')
        self.bootstrap('init', '--reuse', self.app, ok=False)

    def test_reuse_requires_exact_approval_and_preserves_existing_work(self):
        self.app.mkdir()
        (self.app / 'source').write_text('in progress')
        before = self.snapshot(self.app)
        self.bootstrap('check', ok=False)
        self.bootstrap('init', ok=False)
        self.bootstrap('init', '--reuse', self.workspace, ok=False)
        self.bootstrap('init', '--reuse', 'implementation/new-app', ok=False)
        self.bootstrap('check', '--reuse', self.app)
        self.bootstrap('init', '--reuse', self.app)
        self.assertEqual(self.snapshot(self.app), before)
        metadata = yaml.safe_load((self.folder / 'project.md').read_text().split('---\n', 2)[1])
        self.assertEqual(metadata['ticketTypes'], {**TYPES, 'PI': PI})

    def test_reuse_root_only_creates_the_ticket_scaffold(self):
        self.root = self.root.rename(self.base / 'My App_v2')
        self.folder = self.root / 'obsidian-vault/tickets-system/new-app'
        source = self.root / 'source'
        source.write_text('in progress')
        before = self.snapshot(source)
        for action in ('check', 'init'):
            data = self.bootstrap(action, '--reuse-root')['data']
            self.assertEqual(data['workspaceProject'], str(self.root))
            self.assertEqual(data['workspaceSlug'], self.root.name)
            self.assertEqual(data['ticketsProject'], str(self.folder))
        self.assertTrue((self.folder / 'project.md').is_file())
        self.assertEqual(self.snapshot(source), before)
        self.assertEqual(set(self.root.iterdir()), {source, self.root / 'obsidian-vault'})
        self.assertFalse((self.base / 'new-app').exists())
        self.bootstrap('init', '--reuse-root', ok=False)

    def test_reuse_root_requires_unambiguous_approval(self):
        self.bootstrap('init', '--workspace-slug', self.root.name, '--reuse', self.root,
                       workspace=self.base, ok=False)
        for option, value in (('--workspace', self.base), ('--workspace-slug', self.root.name),
                              ('--reuse', self.root)):
            with self.subTest(option=option):
                self.bootstrap('init', '--reuse-root', option, value, ok=False)
        self.bootstrap('init', '--reuse-root', slug='../escape', ok=False)

    def test_reuse_root_rejects_linked_ticket_paths(self):
        self.folder.symlink_to(self.workspace, target_is_directory=True)
        self.bootstrap('init', '--reuse-root', ok=False)
        self.folder.unlink()
        original = self.system.rename(self.base / 'tickets')
        self.system.symlink_to(original, target_is_directory=True)
        self.bootstrap('init', '--reuse-root', ok=False)

    @process_policy.real_processes('crash-injection')
    def test_publication_failure_removes_only_new_directories(self):
        self.bootstrap('init', ok=False, fault='interrupt')
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.app.exists())
        self.app.mkdir()
        before = self.snapshot(self.app)
        self.bootstrap('init', '--reuse', self.app, ok=False, fault='interrupt')
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.snapshot(self.app), before)

    @process_policy.real_processes('crash-injection')
    def test_publication_race_preserves_other_writer_and_cleans_staging(self):
        report = self.bootstrap('init', ok=False, fault='race')
        note = self.folder / 'project.md'
        self.assertEqual(note.read_text(), 'other writer')
        self.assertEqual(list(self.folder.iterdir()), [note])
        self.assertFalse(self.app.exists())
        self.assertIn('new-app', json.dumps(report))
