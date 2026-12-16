"""The factory code rules, on a copy of bin/factorylib with one defect introduced at a time."""
import ast
from pathlib import Path
import shutil
import tempfile
import textwrap
import unittest

from guards import rules
from guards.rules.code import layout, locks, repository, verifier

SOURCE = rules.ROOT / 'bin/factorylib'


class CodeRulesTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(SOURCE, root / 'bin/factorylib', ignore=shutil.ignore_patterns('__pycache__'))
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
        found = self.breaches(layout.public_modules_are_commands)
        self.assertEqual([path for path, _ in found], ['delivery/stray.py'])
        self.assertIn('register it in COMMANDS', found[0][1])
        commands = self.lib / 'commands.py'
        commands.write_text(commands.read_text().replace("'ticket': 'planning.ticket'", "'tickets': 'planning.ticket'"))
        messages = [message for _, message in self.breaches(layout.public_modules_are_commands)]
        self.assertIn("command 'tickets' must live in a module named tickets.py, not planning.ticket", messages)

    def test_home_from_core(self):
        module = self.lib / 'review/gate.py'
        module.write_text(module.read_text() + '\nHERE = __file__\n')
        self.assertEqual([path for path, _ in self.breaches(layout.home_from_core)], ['review/gate.py'])

    def test_authority_handlers_resolve(self):
        authority = self.lib / 'delivery/_authority.py'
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
        (self.root / 'bin/factorylib').mkdir(parents=True)
        for name in ('bin/factory', 'bin/install-software-factory'):
            shutil.copy2(rules.ROOT / name, self.root / name)
        (self.root / 'bin/factory-models.json').write_text('{}')
        (self.root / 'docs').mkdir()
        for guide in ('factory-closure.md', 'factory-records.md'):
            (self.root / 'docs' / guide).write_text('# Guide\n')

    def breaches(self, rule):
        return [Path(path).relative_to(self.root).as_posix() for path, _, _ in rule(self.context)]

    def test_the_repository_follows_both_rules(self):
        context = rules.Context()
        self.assertEqual(list(repository.bin_holds_programs(context)), [])
        self.assertEqual(list(repository.docs_are_installed_guides(context)), [])
        self.assertEqual(self.breaches(repository.bin_holds_programs), [])
        self.assertEqual(self.breaches(repository.docs_are_installed_guides), [])

    def test_bin_holds_programs(self):
        (self.root / 'bin/omp-fresh.yml').write_text('')
        (self.root / 'bin/helpers').mkdir()
        tool = self.root / 'bin/factory-tool'
        tool.write_text('#!/bin/sh\n')
        tool.chmod(0o755)
        self.assertEqual(self.breaches(repository.bin_holds_programs), ['bin/helpers', 'bin/omp-fresh.yml'])

    def test_docs_are_installed_guides(self):
        (self.root / 'docs/implementation-plan.md').write_text('# Plan\n')
        (self.root / 'docs/internal').mkdir()
        (self.root / 'docs/internal/audit.md').write_text('# Audit\n')
        self.assertEqual(self.breaches(repository.docs_are_installed_guides),
                         ['docs/implementation-plan.md', 'docs/internal/audit.md'])
        installer = self.root / 'bin/install-software-factory'
        installer.write_text(installer.read_text().replace('GUIDES = {', 'SHIPPED = {', 1))
        self.assertEqual(self.breaches(repository.docs_are_installed_guides), ['bin/install-software-factory'])



class VerifierRulesTest(unittest.TestCase):
    def test_the_verifier_follows_the_rule(self):
        self.assertEqual(list(verifier.verifier_private_helpers(rules.Context())), [])

    def test_verifier_private_helpers(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'verification').mkdir()
        (root / 'bin').mkdir()
        files = {
            'verification/live.py': 'def _pin(): pass\ndef recorded_launch(): return _pin()\n',
            'verification/scenario.py': textwrap.dedent('''
                from verification import live, live as runtime
                from verification.live import _pin, recorded_launch
                import verification.live as direct

                class Run:
                    def _own(self):
                        return self._own, live.recorded_launch(), live.__name__

                def check():
                    return live._pin(), runtime._pin(), direct._pin()
            '''),
            'bin/factory-verify': 'from verification import live\nlive._pin()\n',
        }
        for name, source in files.items():
            (root / name).write_text(source)
        found = sorted((Path(path).relative_to(root).as_posix(), line)
                       for path, line, _ in verifier.verifier_private_helpers(rules.Context(root=root)))
        self.assertEqual(found, [('bin/factory-verify', 2), ('verification/scenario.py', 3),
                                 ('verification/scenario.py', 11), ('verification/scenario.py', 11),
                                 ('verification/scenario.py', 11)])


    def test_private_helpers_through_packages(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'verification/scenarios').mkdir(parents=True)
        (root / 'verification/scenarios/__init__.py').write_text('')
        (root / 'verification/scenarios/ledger.py').write_text('def _git(): pass\n')
        (root / 'verification/scenarios/reset.py').write_text(
            'from verification.scenarios import ledger\nfrom verification.scenarios.ledger import _git\nledger._git()\n')
        found = sorted((Path(path).name, line)
                       for path, line, _ in verifier.verifier_private_helpers(rules.Context(root=root)))
        self.assertEqual(found, [('reset.py', 2), ('reset.py', 3)])

    def test_verifier_layout(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = {
            'verification/exercise.py': 'from verification import acceptance\nfrom verification.scenarios import wordcount\n',
            'verification/acceptance.py': 'def accept():\n    from verification.scenarios import ledger\n',
            'verification/live.py': 'from verification.fixtures import history\n',
            'verification/scenarios/__init__.py': '',
            'verification/scenarios/wordcount.py': '',
            'verification/scenarios/ledger.py': '',
            'verification/scenarios/helpers.py': '',
            'verification/fixtures/history.py': 'from verification.scenarios import ledger\n',
            'verification/misc/__init__.py': '',
            'verification/scenarios/deep/case.py': '',
        }
        for name, source in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(source)
        found = sorted((Path(path).relative_to(root / 'verification').as_posix(), message.split('.')[0].split(';')[0])
                       for path, _, message in verifier.verifier_layout(rules.Context(root=root)))
        self.assertEqual([path for path, _ in found], [
            'fixtures', 'live.py', 'misc', 'scenarios/deep/case.py', 'scenarios/deep/case.py',
            'scenarios/helpers.py', 'scenarios/ledger.py'])


if __name__ == '__main__':
    unittest.main()
