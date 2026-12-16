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


RULES = (no_sleeping, installs_use_the_working_tree)


def check(suites, rules=RULES):
    """Every breach in the test sources of these directories, as 'file:line: message'."""
    problems = []
    for suite in suites:
        for path in sorted(Path(suite).glob('*.py')):
            tree = ast.parse(path.read_text(), filename=str(path))
            for rule in rules:
                problems += [f'{path}:{line}: {message}' for line, message in rule(tree)]
    return problems
