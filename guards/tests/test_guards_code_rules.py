"""The factory code rules, on a copy of src/bin/factorylib with one defect introduced at a time."""
import ast
from pathlib import Path
import shutil
import tempfile
import textwrap
import unittest
import unittest.mock

from guards import rules
from guards.rules.code import boundaries, layout, locks, registrations, repository, size, verifier, vocabulary

SOURCE = rules.ROOT / 'src/bin/factorylib'


class CodeRulesTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(SOURCE, root / 'src/bin/factorylib', ignore=shutil.ignore_patterns('__pycache__'))
        # Boundary rules read the native sources beside factorylib.
        shutil.copytree(rules.ROOT / boundaries.EXTENSION, root / boundaries.EXTENSION,
                        ignore=shutil.ignore_patterns('node_modules', '__pycache__'))
        for script in boundaries.SCRIPTS:
            shutil.copy2(rules.ROOT / script, root / script)
        self.context = rules.Context(root=root)
        self.lib = self.context.factorylib

    def breaches(self, rule):
        return [(Path(path).relative_to(self.lib).as_posix(), message) for path, _, message in rule(self.context)]

    def test_the_factory_follows_every_code_rule(self):
        for rule in rules.registry():
            if rule.scope == 'code':
                with self.subTest(rule=rule.id):
                    self.assertEqual(list(rule.check(self.context)), [])

    def test_foundations_only_at_top(self):
        (self.lib / 'helpers.py').write_text('')
        self.assertEqual([path for path, _ in self.breaches(layout.foundations_only_at_top)], ['helpers.py'])

    def test_public_modules_are_commands(self):
        (self.lib / 'delivery/stray.py').write_text('')
        (self.lib / 'delivery/_private.py').write_text('')
        (self.lib / 'cli/records.py').write_text('')  # a record repository, not a command
        (self.lib / 'cli/model.py').write_text('')  # an aggregate model, not a command
        found = self.breaches(layout.public_modules_are_commands)
        self.assertEqual([path for path, _ in found], ['delivery/stray.py'])
        self.assertIn('register it in COMMANDS', found[0][1])
        commands = self.lib / 'commands.py'
        commands.write_text(commands.read_text().replace("'ticket': 'cli.ticket'", "'tickets': 'cli.ticket'"))
        messages = [message for _, message in self.breaches(layout.public_modules_are_commands)]
        self.assertIn("command 'tickets' must live in a module named tickets.py, not cli.ticket", messages)

    def test_home_from_core(self):
        module = self.lib / 'cli/gate.py'
        module.write_text(module.read_text() + '\nHERE = __file__\n')
        self.assertEqual([path for path, _ in self.breaches(layout.home_from_core)], ['cli/gate.py'])

    def test_authority_handlers_resolve(self):
        authority = self.lib / 'cli/_authority.py'
        call = next(node for node in ast.walk(ast.parse(authority.read_text()))
                    if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == '_is')
        module, name = call.args[1].value, call.args[2].value
        target = self.lib / (module.replace('.', '/') + '.py')
        target.write_text(target.read_text().replace(f'def {name}(', f'def {name}_renamed('))
        messages = [message for _, message in self.breaches(layout.authority_handlers_resolve)]
        self.assertIn(f'_is names {module}.{name}, which {module} does not define', messages)

    def test_locks_open_validation_pass(self):
        (self.lib / 'delivery/_locking.py').write_text(textwrap.dedent('''
            import fcntl
            from .._layout import validation_pass

            def stale(handle):
                fcntl.flock(handle, fcntl.LOCK_EX)

            def fresh(handle):
                fcntl.flock(handle, fcntl.LOCK_EX)
                with validation_pass():
                    pass

            def release(handle):
                fcntl.flock(handle, fcntl.LOCK_UN)
        '''))
        found = self.breaches(locks.locks_open_validation_pass)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], 'delivery/_locking.py')
        self.assertIn('stale takes a lock', found[0][1])
        exempt = self.lib / sorted(locks.NO_LAYOUT_LOCKS)[0]
        exempt.write_text(exempt.read_text() + '\n# resolves a layout now\n')
        self.assertIn(exempt.relative_to(self.lib).as_posix(),
                      [path for path, _ in self.breaches(locks.locks_open_validation_pass)])



class RepositoryRulesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.context = rules.Context(root=self.root)
        (self.root / 'src/bin/factorylib').mkdir(parents=True)
        for name in ('src/bin/factory', 'src/bin/install-software-factory'):
            shutil.copy2(rules.ROOT / name, self.root / name)
        for name in ('src/extensions/factory-trace', 'src/verification', 'resources/skills/software-development',
                     'resources/deploy', 'resources/obsidian-vault', 'resources/docs', 'tests', 'guards', '.agent/skills'):
            (self.root / name).mkdir(parents=True)
        for name in ('resources/factory-models.json', 'README.md', 'AGENTS.md'):
            (self.root / name).write_text('{}')
        for guide in ('factory-closure.md', 'factory-records.md'):
            (self.root / 'resources/docs' / guide).write_text('# Guide\n')

    def breaches(self, rule):
        return [Path(path).relative_to(self.root).as_posix() for path, _, _ in rule(self.context)]

    def test_the_repository_follows_every_repository_rule(self):
        for rule in repository.RULES:
            with self.subTest(rule=rule.id):
                self.assertEqual(list(rule.check(rules.Context())), [])
                self.assertEqual(self.breaches(rule.check), [])

    def test_source_layout(self):
        for name in ('bin', 'skills', 'src/scripts', 'resources/notes.md', 'resources/skills/factory-maintenance'):
            (self.root / name).mkdir(parents=True)
        (self.root / 'NOTES.md').write_text('')
        (self.root / '.omp').mkdir()
        self.assertEqual(self.breaches(repository.source_layout), [
            'NOTES.md', 'bin', 'skills', 'src/scripts', 'resources/notes.md', 'resources/skills/factory-maintenance'])
        installer = self.root / 'src/bin/install-software-factory'
        installer.write_text(installer.read_text().replace('SOURCE_FILES = {', 'MAPPED = {', 1))
        self.assertIn('src/bin/install-software-factory', self.breaches(repository.source_layout))

    def test_resources_through_resolver(self):
        files = {
            'src/bin/factorylib/run.py': "template = HOME / 'skills/x.md'\npolicy = resource('skills/x.md')\n",
            'src/bin/start-software-factory': 'compose=$root/deploy/x.yml\nresources=$root\nwrapper=$root/bin/omp\n',
            'src/bin/software-factory-omp': 'models=$root/bin/factory-models.json\njq . "$root/bin/factory-models.json"\n',
            'src/extensions/factory-trace/index.ts': 'const skill = `${root}skills/x`;\nconst resources = root;\n',
            'src/extensions/factory-trace/index.test.ts': 'const skill = `${root}skills/x`;\n',
        }
        for name, source in files.items():
            (self.root / name).write_text(source)
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.resources_through_resolver(self.context)]
        self.assertEqual(sorted(found), [('src/bin/factorylib/run.py', 1), ('src/bin/software-factory-omp', 2),
                                         ('src/bin/start-software-factory', 1),
                                         ('src/extensions/factory-trace/index.ts', 1)])

    def test_agent_skills_discoverable(self):
        for name in ('linked', 'unlinked', 'empty'):
            (self.root / '.agent/skills' / name).mkdir()
        for name in ('linked', 'unlinked'):
            (self.root / '.agent/skills' / name / 'SKILL.md').write_text('# Skill\n')
        (self.root / '.omp/skills').mkdir(parents=True)
        (self.root / '.omp/skills/linked').symlink_to('../../.agent/skills/linked')
        (self.root / '.omp/skills/empty').symlink_to('../../.agent/skills/empty')
        (self.root / '.omp/skills/moved').symlink_to('../../resources/skills/moved')
        (self.root / '.claude/skills').mkdir(parents=True)
        for name in ('linked', 'unlinked', 'empty'):
            (self.root / '.claude/skills' / name).symlink_to(f'../../.agent/skills/{name}')
        self.assertEqual(self.breaches(repository.agent_skills_discoverable),
                         ['.agent/skills/empty', '.omp/skills/unlinked', '.omp/skills/moved'])
        (self.root / '.claude/skills/linked').unlink()
        self.assertIn('.claude/skills/linked', self.breaches(repository.agent_skills_discoverable))

    def test_relative_links_resolve(self):
        (self.root / 'AGENTS.md').write_text('See [guide](resources/docs/factory-closure.md#checks), [web](https://x.dev)'
                                             ' and [anchor](#top).\nThen [old](skills/factory-maintenance/a/SKILL.md).\n')
        (self.root / '.agent/skills/a').mkdir()
        (self.root / '.agent/skills/a/SKILL.md').write_text('[up](../../../resources/skills/software-development)'
                                                            ' [gone](../../software-development/x.md)\n')
        (self.root / '.sdlc').mkdir()
        (self.root / '.sdlc/evidence.md').write_text('[local](missing.md)\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.relative_links_resolve(self.context)]
        self.assertEqual(found, [('.agent/skills/a/SKILL.md', 1), ('AGENTS.md', 2)])

    def test_link_anchors_resolve(self):
        (self.root / 'resources/docs/factory-records.md').write_text(
            '---\nname: records\n---\n# Factory records\n\n## Owner decisions, through the `ask`\n\n'
            '```sh\n# Not a heading\n```\n\n~~~\n# Ghost\n~~~\n\n````md\n```\n# Inner\n```\n````\n\n'
            '## CLI\n## CLI\n## [Run](guide.md) ##\n## _Lanes_ and snake_case\n\nSetext title\n---\n')
        (self.root / 'AGENTS.md').write_text(
            'See [ask](resources/docs/factory-records.md#owner-decisions-through-the-ask), [again](resources/docs/'
            'factory-records.md#cli-1), [run](resources/docs/factory-records.md#run "Run it"), [lanes](resources/docs/'
            'factory-records.md#lanes-and-snake_case), [setext](resources/docs/factory-records.md#setext-title) and'
            ' [here](#map).\n'
            '[fenced](resources/docs/factory-records.md#not-a-heading) [ghost](resources/docs/factory-records.md#ghost)'
            ' [inner](resources/docs/factory-records.md#inner) [titled](resources/docs/factory-records.md#gone "Gone")'
            ' [web](https://x.dev/a.md#b) [folder](resources/docs#x)\n'
            'An example: `[old](#removed)`.\n```md\n[old](#removed)\n```\n## Map\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.link_anchors_resolve(self.context)]
        self.assertEqual(found, [('AGENTS.md', 2)] * 4)

    def test_links_in_code_are_examples(self):
        (self.root / 'AGENTS.md').write_text('Write `[x](gone.md)`.\n~~~\n[y](gone.md)\n~~~\n[z](gone.md "t")\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.relative_links_resolve(self.context)]
        self.assertEqual(found, [('AGENTS.md', 5)])

    def test_programs_by_current_path(self):
        shutil.copy2(rules.ROOT / 'src/bin/factory-verify', self.root / 'src/bin/factory-verify')
        (self.root / 'AGENTS.md').write_text('Run `src/bin/factory-verify`, `./.software-factory/bin/factory`.\n'
                                             'Then `bin/factory-verify controlled` and ./bin/factory --root x.\n'
                                             'Keep `bin/factorylib/` and `bin/factory-models.json` history.\n')
        (self.root / '.agent/skills/a').mkdir()
        (self.root / '.agent/skills/a/SKILL.md').write_text('v=bin/factory-verify\n')
        (self.root / 'resources/skills/software-development/b.md').write_text('`bin/factory` in an installation\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.programs_by_current_path(self.context)]
        self.assertEqual(found, [('.agent/skills/a/SKILL.md', 1), ('AGENTS.md', 2), ('AGENTS.md', 2),
                                 ('resources/skills/software-development/b.md', 1)])

    def test_bin_holds_programs(self):
        (self.root / 'src/bin/omp-fresh.yml').write_text('')
        (self.root / 'src/bin/helpers').mkdir()
        tool = self.root / 'src/bin/factory-tool'
        tool.write_text('#!/bin/sh\n')
        tool.chmod(0o755)
        self.assertEqual(self.breaches(repository.bin_holds_programs), ['src/bin/helpers', 'src/bin/omp-fresh.yml'])

    def test_docs_are_installed_guides(self):
        (self.root / 'resources/docs/implementation-plan.md').write_text('# Plan\n')
        (self.root / 'resources/docs/internal').mkdir()
        (self.root / 'resources/docs/internal/audit.md').write_text('# Audit\n')
        self.assertEqual(self.breaches(repository.docs_are_installed_guides),
                         ['resources/docs/implementation-plan.md', 'resources/docs/internal/audit.md'])
        installer = self.root / 'src/bin/install-software-factory'
        installer.write_text(installer.read_text().replace('GUIDES = {', 'SHIPPED = {', 1))
        self.assertEqual(self.breaches(repository.docs_are_installed_guides), ['src/bin/install-software-factory'])


class VerifierRulesTest(unittest.TestCase):
    def test_the_verifier_follows_the_rule(self):
        self.assertEqual(list(verifier.verifier_private_helpers(rules.Context())), [])

    def test_verifier_private_helpers(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'src/verification').mkdir(parents=True)
        (root / 'src/bin').mkdir(parents=True)
        files = {
            'src/verification/live.py': 'def _pin(): pass\ndef recorded_launch(): return _pin()\n',
            'src/verification/scenario.py': textwrap.dedent('''
                from verification import live, live as runtime
                from verification.live import _pin, recorded_launch
                import verification.live as direct

                class Run:
                    def _own(self):
                        return self._own, live.recorded_launch(), live.__name__

                def check():
                    return live._pin(), runtime._pin(), direct._pin()
            '''),
            'src/bin/factory-verify': 'from verification import live\nlive._pin()\n',
        }
        for name, source in files.items():
            (root / name).write_text(source)
        found = sorted((Path(path).relative_to(root).as_posix(), line)
                       for path, line, _ in verifier.verifier_private_helpers(rules.Context(root=root)))
        self.assertEqual(found, [('src/bin/factory-verify', 2), ('src/verification/scenario.py', 3),
                                 ('src/verification/scenario.py', 11), ('src/verification/scenario.py', 11),
                                 ('src/verification/scenario.py', 11)])


    def test_private_helpers_through_packages(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'src/verification/scenarios').mkdir(parents=True)
        (root / 'src/verification/scenarios/__init__.py').write_text('')
        (root / 'src/verification/scenarios/ledger.py').write_text('def _git(): pass\n')
        (root / 'src/verification/scenarios/reset.py').write_text(
            'from verification.scenarios import ledger\nfrom verification.scenarios.ledger import _git\nledger._git()\n')
        found = sorted((Path(path).name, line)
                       for path, line, _ in verifier.verifier_private_helpers(rules.Context(root=root)))
        self.assertEqual(found, [('reset.py', 2), ('reset.py', 3)])

    def test_verifier_layout(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = {
            'src/verification/exercise.py': 'from verification import acceptance\nfrom verification.scenarios import wordcount\n',
            'src/verification/acceptance.py': 'def accept():\n    from verification.scenarios import ledger\n',
            'src/verification/live.py': 'from verification.fixtures import history\n',
            'src/verification/scenarios/__init__.py': '',
            'src/verification/scenarios/wordcount.py': '',
            'src/verification/scenarios/ledger.py': '',
            'src/verification/scenarios/helpers.py': '',
            'src/verification/fixtures/history.py': 'from verification.scenarios import ledger\n',
            'src/verification/misc/__init__.py': '',
            'src/verification/scenarios/deep/case.py': '',
        }
        for name, source in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(source)
        found = sorted((Path(path).relative_to(root / 'src/verification').as_posix(), message.split('.')[0].split(';')[0])
                       for path, _, message in verifier.verifier_layout(rules.Context(root=root)))
        self.assertEqual([path for path, _ in found], [
            'fixtures', 'live.py', 'misc', 'scenarios/deep/case.py', 'scenarios/deep/case.py',
            'scenarios/helpers.py', 'scenarios/ledger.py'])


if __name__ == '__main__':
    unittest.main()


class BoundaryRulesTest(unittest.TestCase):
    """Boundary rules (guards/rules/code/boundaries.py)."""
    setUp = CodeRulesTest.setUp

    def crossings(self, rule_id):
        return [(Path(path).relative_to(self.context.root).as_posix(), message)
                for path, _, message in dict((r.id, r) for r in rules.registry())[rule_id].check(self.context)]

    def test_aggregate_privacy(self):
        module = self.lib / 'planning/records.py'
        module.write_text(module.read_text() + '\nfrom ..cli.run import inspect_run\nfrom .._layout import layout\n')
        self.assertEqual(self.crossings('aggregate-privacy'), [])  # the kernel's _ modules are its API
        module.write_text(module.read_text() + 'from ..cli._durable import _read\n'
                          'def later():\n    from ..cli._durable import _read\n')
        found = self.crossings('aggregate-privacy')
        self.assertEqual({path for path, _ in found}, {'src/bin/factorylib/planning/records.py'})
        self.assertIn('cli/_durable.py', found[0][1])
        (self.lib / 'delivery/gate').mkdir(exist_ok=True)
        (self.lib / 'delivery/gate/__init__.py').write_text('from .model import approved\n')
        (self.lib / 'delivery/gate/model.py').write_text('def approved(): pass\n')
        (self.lib / 'delivery/ticket').mkdir(exist_ok=True)
        (self.lib / 'delivery/ticket/__init__.py').write_text('from ..gate import approved\nfrom ..gate.model import approved\n')
        found = self.crossings('aggregate-privacy')
        ticket = [message for path, message in found if path == 'src/bin/factorylib/delivery/ticket/__init__.py']
        self.assertEqual(len(ticket), 1)
        self.assertIn('use the API of the delivery/gate package', ticket[0])

    def test_layer_direction(self):
        (self.lib / 'delivery/gate').mkdir(exist_ok=True)
        (self.lib / 'delivery/gate/__init__.py').write_text('from ...core import Failure\n')
        self.assertEqual(self.crossings('layer-direction'), [])
        (self.lib / 'delivery/gate/model.py').write_text('from ..ticket import model\nfrom ...cli import gate\n')
        (self.lib / 'delivery/ticket').mkdir(exist_ok=True)
        (self.lib / 'delivery/ticket/__init__.py').write_text('')
        (self.lib / 'delivery/ticket/model.py').write_text('from ..gate import model\n')
        self.assertEqual(sorted(m.split(': follow')[0] for _, m in self.crossings('layer-direction')), [
            'imports cli/gate.py from cli, not below delivery/gate',
            'imports delivery/ticket/model.py from delivery/ticket, not below delivery/gate'])
        (self.lib / 'runtime').mkdir(exist_ok=True)
        (self.lib / 'runtime/herdr.py').write_text('from ..delivery.ticket import model\n')
        self.assertIn('adapter imports delivery/ticket/model.py; adapters use only the kernel',
                      [m.split(': follow')[0] for _, m in self.crossings('layer-direction')][-1])

    def test_records_through_repositories(self):
        (self.lib / 'delivery/gate').mkdir(exist_ok=True)
        (self.lib / 'delivery/gate/records.py').write_text('import json\njson.loads("{}")\n')
        self.assertEqual(self.crossings('records-through-repositories'), [])
        (self.lib / 'delivery/gate/model.py').write_text('from ...core import load_note\nload_note(None)\n')
        self.assertEqual([p for p, _ in self.crossings('records-through-repositories')],
                         ['src/bin/factorylib/delivery/gate/model.py'])
        (self.lib / 'runtime').mkdir(exist_ok=True)
        (self.lib / 'runtime/__init__.py').write_text('import json\njson.loads("[]")  # Herdr output, not a record\n')
        self.assertEqual([p for p, _ in self.crossings('records-through-repositories')],
                         ['src/bin/factorylib/delivery/gate/model.py'])

    def test_thin_native_clients(self):
        extension = self.context.root / boundaries.EXTENSION
        (extension / 'core/cli.ts').write_text('export const run = () => Bun.spawn(["factory"]);\n')
        self.assertEqual(self.crossings('thin-native-clients'), [])
        (extension / 'core/tool.ts').write_text('Bun.spawn(["factory"]);\nconst seat = "fresh-b";\n')
        self.assertEqual(len(self.crossings('thin-native-clients')), 2)
        # A registration directory is native code too, even with the client's file name.
        (extension / 'mcp').mkdir()
        (extension / 'mcp/cli.ts').write_text('Bun.spawn(["factory"]);\nconst verdict = "APPROVED";\n')
        self.assertEqual(len(self.crossings('thin-native-clients')), 4)

    def test_thin_registrations(self):
        extension = self.context.root / boundaries.EXTENSION
        check = lambda: [(Path(path).relative_to(extension).as_posix(), line)
                         for path, line, _ in registrations.registration_policy(self.context)]
        self.assertEqual(check(), [])
        (extension / 'mcp').mkdir()
        # Near miss: mapping onto the core's entry, a sibling module of the registration, and stdin.
        (extension / 'mcp/server.ts').write_text(
            "import { installFactory } from '../core';\nimport { tools } from './tools';\n"
            "const input = await Bun.stdin.text();\n")
        (extension / 'mcp/tools.ts').write_text("import type { Host } from '../core/index';\nexport const tools = [];\n")
        self.assertEqual(check(), [])
        (extension / 'mcp/server.ts').write_text(
            "import { factory } from '../core/cli';\nimport { mapped } from '../omp/host';\n"
            "if (process.env.SOFTWARE_FACTORY_RUN_ID) process.exit(1);\nimport { spawn } from 'node:child_process';\n")
        self.assertEqual(check(), [('mcp/server.ts', 1), ('mcp/server.ts', 2), ('mcp/server.ts', 3),
                                   ('mcp/server.ts', 3), ('mcp/server.ts', 4)])
        (extension / 'mcp/server.ts').unlink()
        (extension / 'core/leak.ts').write_text(
            "import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';\nimport { ompHost } from '../omp/host';\n")
        self.assertEqual(check(), [('core/leak.ts', 1), ('core/leak.ts', 2)])

    def test_hook_client_reaches_no_core(self):
        extension = self.context.root / boundaries.EXTENSION
        check = lambda: [(Path(path).relative_to(extension).as_posix(), line)
                         for path, line, _ in registrations.registration_policy(self.context)]
        self.assertEqual(check(), [])
        client = extension / 'claude/hook.ts'
        original = client.read_text()
        # Near miss: node's built-ins and the registration's own output shapes.
        client.write_text("import { createConnection } from 'node:net';\nimport { refusal } from './output';\n")
        self.assertEqual(check(), [])
        # A sibling that is a registration module (lane.ts) still loads the core and a package behind it.
        client.write_text(original + "import { claudeLane } from './lane';\nimport { z } from 'zod';\n"
                          "import type { Host } from '../core';\n")
        found = check()
        self.assertIn(('claude/hook.ts', original.count('\n') + 2), found)
        self.assertIn(('claude/hook.ts', original.count('\n') + 3), found)
        self.assertTrue(any(path == 'claude/lane.ts' for path, _ in found))

    def test_native_vocabulary_is_generated(self):
        committed = self.context.root / vocabulary.VOCABULARY
        model = self.lib / 'delivery/assignment/model/vocabulary.py'
        model.write_text(model.read_text().replace("'fresh-b'", "'fresh-c'"))
        found = list(vocabulary.vocabulary_generated(self.context))
        self.assertEqual([Path(path) for path, _, _ in found], [committed])
        self.assertIn(vocabulary.REGENERATE, found[0][2])
        # Near miss: the owner changed and the file was regenerated from it.
        committed.write_text(committed.read_text().replace('"fresh-b"', '"fresh-c"'))
        self.assertEqual(list(vocabulary.vocabulary_generated(self.context)), [])
        committed.write_text(committed.read_text().rstrip('\n'))
        self.assertEqual(len(list(vocabulary.vocabulary_generated(self.context))), 1)

    def test_native_vocabulary_has_one_copy_and_one_reader(self):
        extension = self.context.root / boundaries.EXTENSION
        self.assertEqual(list(vocabulary.vocabulary_generated(self.context)), [])
        (extension / 'mcp').mkdir()
        (extension / 'mcp/vocabulary.json').write_text((extension / 'vocabulary.json').read_text())
        (extension / 'mcp/names.ts').write_text("import vocabulary from '../vocabulary.json' with { type: 'json' };\n")
        self.assertEqual(sorted(Path(path).relative_to(extension).as_posix()
                                for path, _, _ in vocabulary.vocabulary_generated(self.context)),
                         ['mcp/names.ts', 'mcp/vocabulary.json'])

    def test_pure_models(self):
        self.assertEqual(self.crossings('pure-models'), [])
        model = self.lib / 'delivery/ticket/model/holds.py'
        original = model.read_text()
        model.write_text(original + '\nfrom pathlib import Path\nfrom ..records import read_brief\n'
                                    'def stamp(p):\n    return Path(p).read_text()\n')
        self.assertEqual(sorted(m.split(' ')[0] for _, m in self.crossings('pure-models')),
                         ['pathlib', 'read_text()', 'records'])
        model.write_text(original + '\nimport re\nfrom ....core import Failure\n')
        self.assertEqual(self.crossings('pure-models'), [])  # pure helpers and the kernel's Failure are fine

    def test_a_model_package_belongs_to_its_aggregate(self):
        """#119: an aggregate's model may be a package of concept modules, held to the model's rules."""
        package = self.lib / 'delivery/retry/model'
        package.mkdir()
        (self.lib / 'delivery/retry/model.py').rename(package / '__init__.py')
        (package / 'ledger.py').write_text('from ...assignment import LANES\nfrom ....core import Failure\n')
        for rule_id in ('domain-packages', 'layer-direction', 'aggregate-privacy', 'pure-models'):
            self.assertEqual(self.crossings(rule_id), [], rule_id)
        (package / 'ledger.py').write_text('from ...ticket import closed\nimport os\n')
        self.assertEqual([m.split(' ')[0] for _, m in self.crossings('pure-models')], ['os'])
        self.assertEqual(len(self.crossings('layer-direction')), 1)  # retry may not ask the ticket above it
        cli = self.lib / 'cli/retry.py'
        cli.write_text(cli.read_text() + '\nfrom ..delivery.retry.model import ledger\nfrom ..delivery.retry.model import budget\n')
        self.assertEqual(len(self.crossings('aggregate-privacy')), 2)  # the model package is internal too

    def test_domain_packages(self):
        self.assertEqual(self.crossings('domain-packages'), [])
        (self.lib / 'review').mkdir()
        (self.lib / 'review/gate.py').write_text('')
        (self.lib / 'delivery/__init__.py').write_text('"""Delivery: its aggregates."""\n')  # a namespace
        self.assertEqual([p for p, _ in self.crossings('domain-packages')], ['src/bin/factorylib/review/gate.py'])
        (self.lib / 'delivery/__init__.py').write_text('from .assignment import LANES\n')
        self.assertEqual(len(self.crossings('domain-packages')), 2)


class RepositoryFileSizeTest(unittest.TestCase):
    def test_the_repository_is_within_its_baseline(self):
        self.assertEqual(list(size.oversized(rules.Context())), [])


class FileSizeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / 'src/bin').mkdir(parents=True)
        (self.root / 'tests').mkdir()

    def messages(self):
        return [(Path(p).relative_to(self.root).as_posix(), m.split(':')[0])
                for p, _, m in size.oversized(rules.Context(root=self.root))]

    def write(self, name, lines):
        (self.root / name).write_text('x = 1\n' * lines)

    def test_no_file_may_pass_the_limit(self):
        self.write('src/bin/factory-new', size.LIMIT)  # scripts count; at the limit is fine
        self.write('tests/test_big.py', size.LIMIT + 1)
        self.write('src/new.ts', size.LIMIT + 1)
        self.assertEqual(self.messages(), [('src/new.ts', f'{size.LIMIT + 1} lines, over {size.LIMIT}'),
                                           ('tests/test_big.py', f'{size.LIMIT + 1} lines, over {size.LIMIT}')])

    def test_dependencies_and_caches_are_not_counted(self):
        (self.root / 'src/node_modules').mkdir()
        self.write('src/node_modules/vendor.ts', size.LIMIT * 3)
        self.assertEqual(self.messages(), [])
