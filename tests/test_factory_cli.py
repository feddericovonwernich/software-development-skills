import argparse
import ast
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from testkit.rules import process_policy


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


@process_policy.real_processes('entry-point')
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


def load_cli():
    with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
        loader = importlib.machinery.SourceFileLoader('factory_cli', str(FACTORY))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader('factory_cli', loader))
        loader.exec_module(module)
    return module


def describe(parser):
    """Everything argparse would act on: help, arguments, defaults and nested commands."""
    tree = {'help': parser.format_help(), 'defaults': dict(parser._defaults), 'args': []}
    for action in parser._actions:
        tree['args'].append((type(action).__name__, action.dest, action.option_strings, action.nargs,
                             action.required, action.default, action.type))
        if isinstance(action, argparse._SubParsersAction):
            tree[action.dest] = {name: describe(sub) for name, sub in action.choices.items()}
    return tree


class FactoryStartupTest(unittest.TestCase):
    """Each call loads only its command; the result must be what the full CLI gives."""

    def test_each_command_parses_as_in_the_full_cli(self):
        cli = load_cli()
        full = describe(cli.build_parser())
        for name in cli.COMMANDS:
            with self.subTest(command=name):
                narrow = describe(cli.build_parser(name))
                self.assertEqual(narrow['domain'][name], full['domain'][name])
                self.assertEqual(narrow['help'], full['help'])

    def test_requested_command_defers_to_the_full_parser_when_unsure(self):
        cli = load_cli()
        for argv, expected in ((['ticket', 'validate'], 'ticket'), (['--root', '/x', 'git', 'inspect'], 'git'),
                               (['--root=/x', 'run'], 'run'), (['--root', 'ticket', 'git'], 'git'),
                               ([], None), (['-h'], None), (['--', 'git'], None), (['nope'], None),
                               (['--root'], None), (['--verbose', 'git'], None)):
            with self.subTest(argv=argv):
                self.assertEqual(cli.requested(argv), expected)

    def test_narrow_parse_matches_full_parse_or_defers(self):
        cli = load_cli()
        for argv in (['--root', '/x', 'git', 'inspect'], ['ticket', 'validate', 'demo', 'DEM-T-1'],
                     ['git', 'bogus'], ['--root', 'git', 'ticket', 'validate', 'demo', 'DEM-T-1']):
            with self.subTest(argv=argv):
                try:
                    expected = vars(cli.build_parser().parse_args(argv))
                except cli.Failure as exc:
                    with self.assertRaises(cli.Failure) as narrow:
                        cli.parse(argv)
                    self.assertEqual((narrow.exception.code, str(narrow.exception)), (exc.code, str(exc)))
                else:
                    self.assertEqual(vars(cli.parse(argv)), expected)

    def test_authority_handler_references_resolve(self):
        source = FACTORY.parent / 'factorylib/delivery/_authority.py'
        calls = [node for node in ast.walk(ast.parse(source.read_text()))
                 if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == '_is']
        self.assertGreater(len(calls), 5)
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            for call in calls:
                module, *names = (arg.value for arg in call.args[1:])
                loaded = importlib.import_module(f'factorylib.{module}')
                for name in names:
                    with self.subTest(handler=f'{module}.{name}'):
                        self.assertTrue(callable(getattr(loaded, name, None)))


class FactoryValidationPassTest(unittest.TestCase):
    """A command shares Git membership observations; every lock holder takes them again."""

    # Locked sections here never resolve a run layout, so they have nothing to re-take.
    NO_LAYOUT_LOCKS = {'planning/_allocate.py', 'planning/_bootstrap.py'}

    def setUp(self):
        self.enterContext(patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]))
        from factorylib import _layout
        self.checked = _layout._helper['_checked_roots']
        self.validation_pass = _layout.validation_pass
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_each_command_runs_in_one_pass(self):
        cli = load_cli()
        seen = []

        def operate(args):
            seen.append(self.checked.get())
            return 0, cli.result({})

        with patch.object(cli, 'operate', operate), patch.object(sys, 'argv', ['factory', 'git', 'inspect']), \
                patch('builtins.print'):
            self.assertEqual(cli.main(), 0)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])

    def test_lock_holders_retake_observations(self):
        from factorylib.delivery import execution, round
        from factorylib.planning import question
        from factorylib.recovery import retry
        dispatch = self.directory / 'dispatch.md'
        dispatch.write_text('dispatch\n')
        locks = {
            'round.locked': lambda: round.locked(self.directory),
            'retry._lock': lambda: retry._lock(self.directory / 'retries' / 'ac1', create=True),
            'question._locked': lambda: question._locked(self.directory),
            'execution._locked': lambda: execution._locked(str(dispatch)),
        }
        for name, lock in locks.items():
            with self.subTest(lock=name), self.validation_pass():
                self.checked.get().add(('checkout', 'root'))
                with lock():
                    inside = self.checked.get()
                    self.assertIsNotNone(inside)
                    self.assertNotIn(('checkout', 'root'), inside)
                self.assertIn(('checkout', 'root'), self.checked.get())

    def test_every_lock_that_can_resolve_a_layout_opens_a_pass(self):
        lib = FACTORY.parent / 'factorylib'
        missing = []
        for path in sorted(lib.rglob('*.py')):
            relative = path.relative_to(lib).as_posix()
            for function in ast.walk(ast.parse(path.read_text())):
                if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                calls = {ast.unparse(node.func) for node in ast.walk(function) if isinstance(node, ast.Call)}
                if 'fcntl.flock' in calls and 'validation_pass' not in calls and relative not in self.NO_LAYOUT_LOCKS:
                    unlocks_only = all('LOCK_UN' in ast.unparse(node) for node in ast.walk(function)
                                       if isinstance(node, ast.Call) and ast.unparse(node.func) == 'fcntl.flock')
                    if not unlocks_only:
                        missing.append(f'{relative}:{function.lineno} {function.name}')
        self.assertEqual(missing, [], 'Open validation_pass() after acquiring the lock')
        for relative in self.NO_LAYOUT_LOCKS:
            source = (lib / relative).read_text()
            self.assertNotIn('layout', source, f'{relative} now resolves layouts; open a pass after its lock')
