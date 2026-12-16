"""Rules for the external verifier in verification/ and bin/factory-verify."""
import ast

from .._rule import Rule


def _sources(context):
    folder = context.root / 'verification'
    paths = sorted(folder.glob('*.py')) if folder.is_dir() else []
    entry = context.root / 'bin/factory-verify'
    for path in [*paths, *([entry] if entry.is_file() else [])]:
        yield path, ast.parse(path.read_text(), filename=str(path))


def verifier_private_helpers(context):
    """A verifier module uses another module's public names only; shared helpers live in a shared module."""
    modules = {path.stem for path in (context.root / 'verification').glob('*.py')}
    for path, tree in _sources(context):
        own = path.stem if path.parent.name == 'verification' else None
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == 'verification':
                for alias in node.names:
                    if alias.name in modules:
                        aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith('verification.') and alias.asname:
                        aliases[alias.asname] = alias.name.split('.', 1)[1]
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or '').startswith('verification.'):
                module = node.module.split('.', 1)[1]
                for alias in node.names:
                    if alias.name.startswith('_') and module != own:
                        yield path, node.lineno, _message(module, alias.name)
            elif (isinstance(node, ast.Attribute) and node.attr.startswith('_') and not node.attr.startswith('__')
                    and isinstance(node.value, ast.Name) and node.value.id in aliases
                    and aliases[node.value.id] != own):
                yield path, node.lineno, _message(aliases[node.value.id], node.attr)


def _message(module, name):
    return (f'uses {module}.{name}, a private helper of another module. Move a shared primitive to '
            f'verification/processes.py (commands) or verification/qualify.py (run checks), or give it a public '
            f'name in {module} when one scenario deliberately builds on another')


RULES = (
    Rule('verifier-private-helpers', 'code', "verifier modules using another module's private helpers",
         verifier_private_helpers),
)
