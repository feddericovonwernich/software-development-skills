"""Every lock that can resolve a run layout re-takes Git membership observations after the wait."""
import ast

from .._rule import Rule

# Locked sections here never resolve a run layout, so they have nothing to re-take.
NO_LAYOUT_LOCKS = {'planning/_allocate.py', 'planning/_bootstrap.py'}


def locks_open_validation_pass(context):
    for path, tree in context.factory_sources():
        relative = path.relative_to(context.factorylib).as_posix()
        if relative in NO_LAYOUT_LOCKS:
            if 'layout' in path.read_text():
                yield path, 1, ('now resolves layouts: open validation_pass() after its lock and '
                                'remove it from NO_LAYOUT_LOCKS in guards/rules/code/locks.py')
            continue
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            flocks = [node for node in ast.walk(function)
                      if isinstance(node, ast.Call) and ast.unparse(node.func) == 'fcntl.flock']
            calls = {ast.unparse(node.func) for node in ast.walk(function) if isinstance(node, ast.Call)}
            if flocks and 'validation_pass' not in calls and not all('LOCK_UN' in ast.unparse(node) for node in flocks):
                yield path, function.lineno, (f'{function.name} takes a lock without opening validation_pass() '
                                              f'after it; observations from before the wait may be stale')


RULES = (
    Rule('locks-open-validation-pass', 'code', 'locks that keep Git observations made before the lock wait',
         locks_open_validation_pass),
)
