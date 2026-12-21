"""A nested check of a delivery history passes on what the check around it has read and verified (ADR-037)."""
import ast

from .._rule import Rule

# The checks that verify earlier rounds of a delivery history, and so run inside one another (#180).
HISTORY_CHECKS = {'approval', 'check_round', 'producers'}


def _called(call):
    """The history check a call names, bare or through a module (review.check_round); not Checked's own methods."""
    target = call.func
    if isinstance(target, ast.Name):
        return target.id if target.id in HISTORY_CHECKS else None
    if (isinstance(target, ast.Attribute) and target.attr in HISTORY_CHECKS
            and not (isinstance(target.value, ast.Name) and target.value.id in ('checked', 'self'))):
        return ast.unparse(target)
    return None


def history_checks_share_verification(context):
    """Within a function that receives checked, every call to a history check passes it on.

    It sees direct and module-qualified calls. A call through a helper that does not receive checked, or under
    another name, is not seen; tests/delivery/test_review_depth.py measures the growth that would bring back.
    """
    for path, tree in context.factory_sources():
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if 'checked' not in {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}:
                continue
            for node in ast.walk(function):
                name = _called(node) if isinstance(node, ast.Call) else None
                if name and not any(keyword.arg == 'checked' and ast.unparse(keyword.value) == 'checked'
                                    for keyword in node.keywords):
                    yield path, node.lineno, (f'{function.name} calls {name}() without checked=checked; every '
                                              f'earlier round would be read and verified again once per path '
                                              f'through the history')


RULES = (
    Rule('history-checks-share-verification', 'code',
         'nested history checks that verify earlier rounds again instead of reusing what the check verified',
         history_checks_share_verification),
)
