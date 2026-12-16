import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml


FACTORY = Path(__file__).resolve().parents[1] / 'bin/factory'
PROJECT = '''---
name: Demo
projectKey: DEM
ticketTypes:
  E: {name: Epic, level: epic}
  T: {name: Task, level: ticket}
  PI: {name: Process Improvement, level: ticket}
nextTicketNumbers:
  E: 1
  T: 1
  PI: 1
nextIntakeNumber: 1
---
# Demo
'''


def project(root: Path, slug='demo') -> Path:
    folder = root / 'obsidian-vault/tickets-system' / slug
    (folder / 'epics').mkdir(parents=True)
    (folder / 'tickets').mkdir()
    (folder / 'project.md').write_text(PROJECT)
    return folder


class FactoryCliTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory cli ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'planning checkout'
        self.root.mkdir()

    def snapshot(self):
        return {p: (p.lstat().st_ctime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.base.rglob('*')}

    def inspect(self, *args, status=0):
        before = self.snapshot()
        result = subprocess.run(
            [FACTORY, '--root', self.root, 'project', 'inspect', *args],
            cwd=self.base, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0)
        self.assertIsInstance(report['data'], dict)
        self.assertIsInstance(report['judgment_required'], list)
        for item in report['judgment_required']:
            self.assertIsInstance(item, str)
        violations = report['violations']
        self.assertIsInstance(violations, list)
        self.assertEqual(bool(violations), status != 0)
        for violation in violations:
            self.assertIsInstance(violation['code'], str)
            self.assertTrue(violation['code'].strip())
        return report

    def test_missing_slug_is_usage_error(self):
        self.inspect(status=2)

    def test_missing_project(self):
        self.inspect('demo', status=1)

    def test_rejects_traversal_even_to_existing_project(self):
        folder = project(self.root)
        for slug in ('../tickets-system/demo', str(folder)):
            with self.subTest(slug=slug):
                self.inspect(slug, status=1)

    def test_valid_project(self):
        project(self.root)
        self.assertEqual(self.inspect('demo')['data']['projectKey'], 'DEM')

    def test_nonfinite_metadata_is_a_failure(self):
        note = project(self.root) / 'project.md'
        note.write_text(PROJECT.replace('name: Demo', 'name: Demo\nextra: .nan'))
        report = self.inspect('demo', status=1)
        self.assertEqual(report['violations'][0]['code'], 'invalid_output')

    def test_incomplete_lifecycle_requires_judgment(self):
        note = project(self.root) / 'project.md'
        note.write_text(PROJECT + '\n## Application Lifecycle\nStage: POC\n')
        report = self.inspect('demo')
        self.assertIn('Stage: POC', report['data']['lifecycle'])
        self.assertTrue(report['judgment_required'])

    def test_custom_ticket_code_requires_matching_counter(self):
        note = project(self.root, 'demo-2') / 'project.md'
        custom = PROJECT.replace('nextTicketNumbers:',
                                 '  BUG: {name: Bug, level: ticket}\nnextTicketNumbers:')
        note.write_text(custom)
        self.inspect('demo-2', status=1)
        note.write_text(custom.replace('  PI: 1', '  PI: 1\n  BUG: 7'))
        self.assertEqual(self.inspect('demo-2')['data']['projectKey'], 'DEM')

    def test_invalid_frontmatter(self):
        note = project(self.root) / 'project.md'
        for old, new in (
            ('name: Demo', 'name: [Demo'),
            ('name: Demo', 'name: Demo\ndate: 2024-99-99'),
            ('projectKey: DEM', 'projectKey: ALT\nprojectKey: DEM'),
            ('  T: 1', '  T: 2\n  T: 1'),
            ('projectKey: DEM', 'projectKey: demo'),
            ('projectKey: DEM', ''),
            ('level: epic', 'level: milestone'),
            ('Process Improvement', 'Product Idea'),
            ('  T: 1', '  T: 0'),
            ('nextIntakeNumber: 1', 'nextIntakeNumber: true'),
        ):
            with self.subTest(old=old, new=new):
                note.write_text(PROJECT.replace(old, new))
                self.inspect('demo', status=1)


class FactoryRecordsTest(unittest.TestCase):
    def test_session_provenance_and_exclusive_publication(self):
        spec = importlib.util.spec_from_file_location(
            'factory_records', FACTORY.parent / 'factorylib/_records.py')
        records = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(records)
        build = 'sha256:' + 'a' * 64
        revision = 'b' * 40
        with patch.dict('os.environ', {
            'SOFTWARE_FACTORY_BUILD': build,
            'SOFTWARE_FACTORY_SOURCE_REVISION': revision,
            'SOFTWARE_FACTORY_PARENT_BUILD': 'sha256:' + 'c' * 64,
            'SOFTWARE_FACTORY_PARENT_SOURCE_REVISION': 'd' * 40,
        }):
            text = records.render({'run': 'run-1', 'factoryBuild': 'stale',
                                   'factorySourceRevision': 'stale'}, 'Outcome\n')
        metadata = yaml.safe_load(text.split('---\n', 2)[1])
        self.assertEqual(metadata['factoryBuild'], build)
        self.assertEqual(metadata['factorySourceRevision'], revision)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nested' / 'outcome.md'
            records.publish(path, text)
            self.assertEqual(path.read_text(), text)
            with self.assertRaises(FileExistsError):
                records.publish(path, 'replacement')
            self.assertEqual(path.read_text(), text)
        with patch.dict('os.environ', {'SOFTWARE_FACTORY_BUILD': '',
                                      'SOFTWARE_FACTORY_SOURCE_REVISION': revision}):
            self.assertEqual(records.producer(), {
                'factoryBuild': 'unknown', 'factorySourceRevision': revision})


class FactoryLayoutTest(unittest.TestCase):
    """Keep factorylib navigable: shared foundations at the top, commands in domain packages."""

    LIB = FACTORY.parent / 'factorylib'
    FOUNDATIONS = {'__init__', 'commands', 'core', '_layout', '_records'}

    def test_top_level_holds_only_shared_foundations(self):
        self.assertEqual({path.stem for path in self.LIB.glob('*.py')}, self.FOUNDATIONS)

    def test_every_public_domain_module_is_a_command_named_after_it(self):
        modules = {f'{path.parent.name}.{path.stem}' for path in self.LIB.glob('*/*.py')
                   if not path.stem.startswith('_')}
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            from factorylib.commands import COMMANDS
        self.assertEqual(set(COMMANDS.values()), modules)
        for name, module in COMMANDS.items():
            self.assertEqual(module.rpartition('.')[2], name)

    def test_factory_files_resolve_from_core_home(self):
        # Module depth changes when code moves between packages; only core may anchor HOME.
        anchored = [path.relative_to(self.LIB).as_posix() for path in self.LIB.rglob('*.py')
                    if '__file__' in path.read_text() and path.name != 'core.py']
        self.assertEqual(anchored, [])
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            from factorylib.core import HOME
            from factorylib.recovery.retry import _upgrade_model
        self.assertEqual(HOME, FACTORY.parent.parent)
        models = json.loads((FACTORY.parent / 'factory-models.json').read_text())
        self.assertEqual(_upgrade_model(), models['retryUpgradeModel'])
