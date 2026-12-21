"""A nested check of a delivery history passes on what the check around it has verified (ADR-037)."""
import ast

from .._rule import Rule

# The checks that verify earlier rounds of a delivery history, and so run inside one another (#180).
HISTORY_CHECKS = {'approval', 'check_round', 'producers'}


def history_checks_share_verification(context):
    for path, tree in context.factory_sources():
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if 'checked' not in {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}:
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Call) or ast.unparse(node.func) not in HISTORY_CHECKS:
                    continue
                if not any(keyword.arg == 'checked' and ast.unparse(keyword.value) == 'checked'
                           for keyword in node.keywords):
                    yield path, node.lineno, (f'{function.name} calls {ast.unparse(node.func)}() without '
                                              f'checked=checked; every earlier round would be verified again '
                                              f'once per path through the history')


RULES = (
    Rule('history-checks-share-verification', 'code',
         'nested history checks that verify earlier rounds again instead of reusing what the check verified',
         history_checks_share_verification),
)
