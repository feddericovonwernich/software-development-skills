"""Rules on test sources, checked before any test runs.

Each rule takes one parsed test file and yields (line, message) for every breach.
"""
import ast
from pathlib import Path

from .._rule import Rule, per_file


def no_sleeping(tree):
    """Waiting on time is slow and flaky: wait for the event itself (a file, a lock, a process)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node.func) in ('time.sleep', 'sleep'):
            yield node.lineno, 'sleeps; wait for the condition instead'
        if isinstance(node, ast.ImportFrom) and node.module == 'time' and any(
                alias.name == 'sleep' for alias in node.names):
            yield node.lineno, 'imports time.sleep; wait for the condition instead'


def installs_use_the_working_tree(tree):
    """Installing HEAD silently tests the last commit instead of the files on disk."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and any(
                keyword.arg == 'candidate' and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == 'HEAD' for keyword in node.keywords):
            yield node.lineno, "installs candidate='HEAD'; install worktree.revision() instead"


def helpers_are_not_named_test(tree):
    """unittest runs every method whose name starts with `test`: a helper so named runs, and fails, as a test."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or not item.name.startswith('test'):
                continue
            # mock.patch decorators without a replacement pass one mock each.
            injected = sum(1 for decorator in item.decorator_list if _injects_mock(decorator))
            required_keywords = any(default is None for default in item.args.kw_defaults)
            if len(item.args.args) > 1 + injected or item.args.vararg or required_keywords:
                yield item.lineno, f'{item.name} takes arguments, so it is a helper; rename it so it does not start with test'


def _injects_mock(decorator):
    if not isinstance(decorator, ast.Call):
        return False
    name = ast.unparse(decorator.func).rsplit('.', 2)
    if 'patch' not in name[-2:] or name[-1] in ('dict', 'stopall'):
        return False
    positional = {'patch': 1, 'object': 2, 'multiple': None}.get(name[-1], 1)
    return positional is not None and len(decorator.args) <= positional and not any(
        keyword.arg == 'new' for keyword in decorator.keywords)


def _tests(context):
    return context.test_sources()


def _in_support(path):
    return 'support' in Path(path).parts


def _verification_sources(context):
    for path in sorted((context.root / 'src/verification').rglob('*.py')):
        yield path, ast.parse(path.read_text(), filename=str(path))


def fixtures_in_support(context):
    """Tests and the verifier share fixtures through tests/support/, never by importing test modules."""
    for path, tree in [*context.test_sources(), *_verification_sources(context)]:
        for node in ast.walk(tree):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else [])
            for name in names:
                if any(part.startswith('test_') for part in name.split('.')):
                    yield path, node.lineno, (f'imports the test module {name}; move what it needs into '
                                              f'tests/support/ and import it from there')
        if _in_support(path):
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
                    yield path, node.lineno, (f'{node.name} is a test in a support module; every module that '
                                              f'imports its class would run it. Keep tests in test modules')


def test_paths_from_root(context):
    """A path counted up from a module's own file breaks when the module moves."""
    for path, tree in context.test_sources():
        if _in_support(path) and Path(path).name == '__init__.py':  # defines support.ROOT
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == '__file__':
                yield path, node.lineno, ('resolve repository paths from the shared root (support.ROOT in tests/, '
                                     'guards.rules.ROOT in guards/), not __file__')
                break


# Test packages beyond factorylib's domains, and why each exists.
EXTRA_PACKAGES = {
    'cli': 'entry points, the installer and the OMP wrapper, run as real programs',
    'decisions': 'one workflow decision asked of every surface that answers it, across domains',
    'harness': 'the test harness itself',
    'sandbox': "the programs of a factory's container image in src/sandbox/",
    'verify': 'factory-verify',
}


def tests_mirror_domains(context):
    """tests/ mirrors factorylib: one package per domain, shared code only in support/."""
    from ..code.layout import _commands
    tests = context.root / 'tests'
    domains = {path.parent.name for path in context.factorylib.glob('*/__init__.py')}
    allowed = domains | set(EXTRA_PACKAGES)
    _, _, commands = _commands(context)
    for path in sorted(tests.glob('*.py')):
        if path.name != '__init__.py':
            yield path, 1, ('test modules live in a domain package: move it to tests/<domain>/, '
                            'and shared code to tests/support/')
    for folder in sorted(p for p in tests.iterdir() if p.is_dir() and p.name != '__pycache__'):
        if folder.name == 'support':
            continue
        if folder.name not in allowed:
            yield folder, 1, (f'tests/{folder.name} is not a factorylib domain ({", ".join(sorted(domains))}) '
                              f'or one of {", ".join(sorted(EXTRA_PACKAGES))}')
            continue
        if not (folder / '__init__.py').is_file():
            yield folder, 1, 'a test package needs an __init__.py, or unittest discovery skips it'
        for nested in sorted(p for p in folder.iterdir() if p.is_dir() and p.name != '__pycache__'):
            yield nested, 1, 'test packages are flat: put this module in its domain package'
        for module in sorted(folder.glob('*.py')):
            if module.name == '__init__.py':
                continue
            if not module.name.startswith('test_'):
                yield module, 1, 'shared helpers live in tests/support/, not in a test package'
                continue
            command = module.stem.removeprefix('test_')
            owner = (commands or {}).get(command, '').partition('.')[0]
            # Commands in cli/ are the application layer; their tests stay with the domain they exercise.
            if owner and owner != 'cli' and owner != folder.name:
                yield module, 1, f'tests the {command} command, which belongs to {owner}: move it to tests/{owner}/'


RULES = (
    Rule('no-sleep', 'tests', 'time.sleep in tests', per_file(_tests, no_sleeping)),
    Rule('install-working-tree', 'tests', "installing candidate='HEAD' instead of worktree.revision()",
         per_file(_tests, installs_use_the_working_tree)),
    Rule('no-test-named-helpers', 'tests', 'helper methods named test* that unittest would run as tests',
         per_file(_tests, helpers_are_not_named_test)),
    Rule('fixtures-in-support', 'tests', 'tests or the verifier importing test modules, and tests defined in support modules',
         fixtures_in_support),
    Rule('test-paths-from-root', 'tests', '__file__-relative paths in tests outside support/__init__.py',
         test_paths_from_root),
    Rule('tests-mirror-domains', 'tests', 'test modules outside the domain package that mirrors factorylib',
         tests_mirror_domains),
)
