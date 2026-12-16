"""Rules for the external verifier in src/verification/ and src/bin/factory-verify."""
import ast

from .._rule import Rule

# src/verification/ holds the exercise framework at the top, live scenarios in scenarios/ and offline
# history generators in fixtures/. The framework depends on scenarios only where listed here.
PACKAGES = {'scenarios', 'fixtures'}
FRAMEWORK_USES = {
    ('exercise', 'scenarios'): 'the registry: SCENARIOS maps each scenario name to its module',
    ('acceptance', 'scenarios.ledger'): 'replay scenarios accept through the ledger checkpoint replay',
}


def _modules(context):
    """{dotted name under verification: path}, e.g. 'scenarios.ledger'."""
    folder = context.root / 'src/verification'
    if not folder.is_dir():
        return {}
    return {'.'.join(path.relative_to(folder).with_suffix('').parts): path
            for path in sorted(folder.rglob('*.py')) if path.name != '__init__.py'}


def _sources(context):
    entry = context.root / 'src/bin/factory-verify'
    for name, path in _modules(context).items():
        yield name, path, ast.parse(path.read_text(), filename=str(path))
    if entry.is_file():
        yield None, entry, ast.parse(entry.read_text(), filename=str(entry))


def _imports(tree, modules):
    """(line, dotted module, imported name or None) for every import of a verifier module, and local aliases."""
    found, aliases = [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level and (node.module or '').split('.')[0] == 'verification':
            base = node.module.partition('.')[2]
            for alias in node.names:
                dotted = f'{base}.{alias.name}' if base else alias.name
                if dotted in modules:
                    aliases[alias.asname or alias.name] = dotted
                    found.append((node.lineno, dotted, None))
                elif base in modules:
                    found.append((node.lineno, base, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                dotted = alias.name.partition('.')[2]
                if alias.name.startswith('verification.') and dotted in modules:
                    if alias.asname:
                        aliases[alias.asname] = dotted
                    found.append((node.lineno, dotted, None))
    return found, aliases


def verifier_private_helpers(context):
    """A verifier module uses another module's public names only; shared helpers live in a shared module."""
    modules = _modules(context)
    for own, path, tree in _sources(context):
        found, aliases = _imports(tree, modules)
        for line, module, name in found:
            if name and name.startswith('_') and module != own:
                yield path, line, _private(module, name)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr.startswith('_') and not node.attr.startswith('__')
                    and isinstance(node.value, ast.Name) and aliases.get(node.value.id, own) != own):
                yield path, node.lineno, _private(aliases[node.value.id], node.attr)


def _private(module, name):
    return (f'uses {module}.{name}, a private helper of another module. Move a shared primitive to '
            f'src/verification/processes.py (commands) or src/verification/qualify.py (run checks), or give it a public '
            f'name in {module} when one scenario deliberately builds on another')


def verifier_layout(context):
    """Framework at the top of src/verification/, scenarios registered in scenarios/, history generators in fixtures/."""
    folder = context.root / 'src/verification'
    if not folder.is_dir():
        return
    modules = _modules(context)
    for path in sorted(p for p in folder.iterdir() if p.is_dir() and p.name != '__pycache__'):
        if path.name not in PACKAGES:
            yield path, 1, f'src/verification/ has only {", ".join(sorted(PACKAGES))}/ beside the framework modules'
        elif not (path / '__init__.py').is_file():
            yield path, 1, 'a verifier package needs an __init__.py with a docstring saying what belongs in it'
    for name, path in modules.items():
        if name.count('.') > 1:
            yield path, 1, 'verifier packages are flat'
    registered = set()
    exercise = modules.get('exercise')
    if exercise:
        registered = {module for _, module, name in _imports(ast.parse(exercise.read_text()), modules)[0]
                      if name is None and module.startswith('scenarios.')}
    for name, path in modules.items():
        if name.startswith('scenarios.') and exercise and name not in registered:
            yield path, 1, ('a scenario module is registered in exercise.SCENARIOS; put offline history generators '
                            'in fixtures/ and shared helpers in a framework module')
        if '.' in name:
            continue
        tree = ast.parse(path.read_text())
        for line, module, _ in _imports(tree, modules)[0]:
            package = module.split('.')[0]
            if package in PACKAGES and not any(
                    own == name and (module == used or module.startswith(used + '.'))
                    for own, used in FRAMEWORK_USES):
                yield path, line, (f'the framework module {name} imports {module}. Move what both need into a '
                                   f'framework module, or list the dependency in FRAMEWORK_USES with its reason')


RULES = (
    Rule('verifier-private-helpers', 'code', "verifier modules using another module's private helpers",
         verifier_private_helpers),
    Rule('verifier-layout', 'code', 'verifier modules outside the framework, scenarios and fixtures layout',
         verifier_layout),
)
