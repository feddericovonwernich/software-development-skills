"""Rules checked on test sources before any test runs.

Each rule takes a parsed source file and yields (line, message) for every
breach. To add a rule, write a function and list it in RULES.
"""
import ast
from pathlib import Path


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


RULES = (no_sleeping, installs_use_the_working_tree, helpers_are_not_named_test)


def check(suites, rules=RULES):
    """Every breach in the test sources of these directories, as 'file:line: message'."""
    problems = []
    for suite in suites:
        for path in sorted(Path(suite).glob('*.py')):
            tree = ast.parse(path.read_text(), filename=str(path))
            for rule in rules:
                problems += [f'{path}:{line}: {message}' for line, message in rule(tree)]
    return problems
