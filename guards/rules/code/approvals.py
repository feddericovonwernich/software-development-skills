"""Only one module of the CLI says whether a native answer counts for the owner (ADR-053)."""
import ast

from .._rule import Rule

DOOR = 'cli/_approval.py'
ANSWERS = {'answered_by', 'owner_approval'}


def _named(node):
    if isinstance(node, ast.ImportFrom):
        return {alias.name for alias in node.names}
    if isinstance(node, ast.Name):
        return {node.id}
    return {node.attr} if isinstance(node, ast.Attribute) else set()


def one_door_for_answers(context):
    for path, tree in context.factory_sources():
        relative = path.relative_to(context.factorylib).as_posix()
        if not relative.startswith('cli/') or relative == DOOR:
            continue
        for node in ast.walk(tree):
            for name in sorted(_named(node) & ANSWERS):
                yield path, node.lineno, (f'asks {name} itself: verify a native answer through cli/_approval.py, which asks Delegation '
                                          'whether it counts for the owner')


RULES = (
    Rule('one-door-for-answers', 'code', "a command that decides itself whether a native answer counts for the project's owner",
         one_door_for_answers),
)
