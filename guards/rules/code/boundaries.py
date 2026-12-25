"""Boundaries of the domain model: .agent/skills/domain-model/references/architecture.md.

Every crossing fails. #82 migrated the code until none was left, and the rules
turned strict; the ratchet that held them meanwhile is retired.
"""
import ast
import re

from .._rule import Rule

# Packages of factorylib, inside out. An import must point to a lower rank, or stay in its package.
KERNEL = 'kernel'
RANKS = {
    KERNEL: 0,
    'planning': 1,
    'delivery/assignment': 2,
    'delivery/retry': 3,
    'delivery/gate': 4,
    'delivery/ticket': 5,
    'delivery/schedule': 6,
    'runtime': 7,
    'cli': 9,
}
# Context packages that only group aggregates: their __init__.py holds no code.
NAMESPACES = {'delivery'}
# Adapters observe and act for the application; they use only the kernel.
ADAPTERS = {'runtime': {KERNEL}}
# Raw readers of record files. Only a repository (records.py) or the kernel calls them.
RAW_READERS = {'load_note', 'loads', 'safe_load', 'load'}
RECORD_MODULE = 'records.py'
# A model is a module (model.py) or, once it outgrows one file, a package of concept modules (model/).
MODEL_MODULE = 'model.py'
MODEL_PACKAGE = 'model'


def package(lib, path):
    folder = path.parent.relative_to(lib).as_posix()
    # An aggregate's model may be a package of concept modules (#119): they belong to the aggregate.
    if folder.endswith('/' + MODEL_PACKAGE):
        folder = folder[:-len(MODEL_PACKAGE) - 1]
    # The foundations at the top of factorylib (core, _layout, _records) are the kernel until they move into it.
    return KERNEL if folder == '.' else folder


def _resolve(lib, path, node):
    """The factorylib modules and names an import statement refers to: [(module path, name or None)]."""
    if isinstance(node, ast.Import):
        return []  # factorylib is imported relatively everywhere
    if node.level == 0:
        if not (node.module or '').startswith('factorylib'):
            return []
        parts = node.module.split('.')[1:]
    else:
        parts = list(path.parent.relative_to(lib).parts)
        if node.level > 1:
            parts = parts[:len(parts) - (node.level - 1)]
        parts += node.module.split('.') if node.module else []
    found = []
    for alias in node.names:
        target = lib.joinpath(*parts, alias.name)
        if target.with_suffix('.py').is_file():
            found.append((target.with_suffix('.py'), None))
        elif (target / '__init__.py').is_file():
            found.append((target / '__init__.py', None))
        else:
            module = lib.joinpath(*parts)
            module = module / '__init__.py' if (module / '__init__.py').is_file() else module.with_suffix('.py')
            found.append((module, alias.name))
    return found


def _rank(name):
    return RANKS.get(name)


def import_crossings(context):
    """(path, line, message) for each import against the layer order or into another package's privates."""
    lib = context.factorylib
    for path, tree in context.factory_sources():
        source = package(lib, path)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for module, name in _resolve(lib, path, node):
                if not module.is_file():
                    continue
                target = package(lib, module)
                if target == source:
                    continue
                shown = module.relative_to(lib).as_posix() + (f':{name}' if name else '')
                # The kernel's modules keep their historical _ names (ADR-002); they are its API, not internals.
                if (module.stem.startswith('_') and module.stem != '__init__' and target != KERNEL
                        or (name or '').startswith('_')):
                    yield 'aggregate-privacy', path, node.lineno, f'imports {shown}, private to {target}'
                elif target.startswith('delivery/') and (module.name != '__init__.py'
                                                         or module.parent.name == MODEL_PACKAGE):
                    yield 'aggregate-privacy', path, node.lineno, (
                        f'imports {shown}; use the API of the {target} package, not its modules')
                if source in ADAPTERS and target not in ADAPTERS[source]:
                    yield 'layer-direction', path, node.lineno, f'adapter imports {shown}; adapters use only the kernel'
                elif (_rank(source) or 0) <= (_rank(target) or 0) and target != KERNEL:
                    yield 'layer-direction', path, node.lineno, f'imports {shown} from {target}, not below {source}'


def record_reads(context):
    lib = context.factorylib
    for path, tree in context.factory_sources():
        # Adapters parse what an external system answers (Herdr, Git, OMP sessions), not records. They may
        # import only the kernel, so a record they parsed could not reach a decision without the application.
        if (path.name == RECORD_MODULE or package(lib, path) in (KERNEL, *ADAPTERS)
                or path.name == 'core.py'):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name in RAW_READERS:
                    yield 'records-through-repositories', path, node.lineno, f'reads a record with {name}()'


# The native tools are CLI clients: one module spawns the CLI, and no workflow vocabulary is hard-coded.
# The extension is one package: the harness-neutral core and one registration per harness beside it (ADR-028).
EXTENSION = 'src/extensions/factory-trace'
CORE = 'core'
CLIENT = f'{CORE}/cli.ts'
# The modules that may spawn a process: the factory CLI client, and the core's Herdr adapter.
SPAWNERS = {CLIENT, f'{CORE}/runtime.ts'}
POLICY_WORDS = re.compile(
    r"""['"`](contextual-a|fresh-b|independent|author|fixer|verifier|architecture|worker|"""
    r"""COMPLETE|BLOCKED|PARTIAL|NO_PROGRESS|IMPEDIMENT|APPROVED|REQUEST_CHANGES)['"`]"""
    r"""|\.(launch|receipt|settled|host|execution)\.(json|md)|(verdict|outcome|round|dispatch)\.md""")
SCRIPTS = ('src/bin/software-factory-omp', 'src/bin/software-factory-claude', 'src/bin/software-factory-lane',
           'src/bin/start-software-factory')


def native_sources(root):
    """Every native source of the extension: the core, each registration and the report, never tests."""
    return sorted(p for p in (root / EXTENSION).rglob('*.ts')
                  if 'node_modules' not in p.parts and not p.name.endswith('.test.ts'))


def native_policy(context):
    root = context.root
    for path in [*native_sources(root), *(root / name for name in SCRIPTS)]:
        if not path.is_file():
            continue
        local = path.relative_to(root / EXTENSION).as_posix() if path.is_relative_to(root / EXTENSION) else None
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if 'Bun.spawn' in line and local not in SPAWNERS:
                yield 'thin-native-clients', path, number, (f'spawns a process outside {CLIENT} (the CLI) and '
                                                            f'{CORE}/runtime.ts (Herdr)')
            for match in POLICY_WORDS.finditer(line):
                yield 'thin-native-clients', path, number, f'hard-codes workflow vocabulary {match.group(0)}'


def _key(source, path, line, message):
    # An import crossing is a dependency: the same name imported again in the file is the same crossing.
    # Every other crossing is a site of its own.
    return (path, message) if source is import_crossings else (path, line, message)


def strict(rule_id, source):
    def check(context):
        seen = set()
        for rid, path, line, message in source(context):
            if rid == rule_id and _key(source, path, line, message) not in seen:
                seen.add(_key(source, path, line, message))
                yield path, line, f'{message}: follow the domain model (.agent/skills/domain-model)'
    return check


def domain_packages(context):
    """Every module has a ranked package; its facade exports each binding once."""
    lib = context.factorylib
    for path, tree in context.factory_sources():
        if path.name == '__init__.py':
            seen = set()
            for node in tree.body:
                if not isinstance(node, ast.ImportFrom):
                    continue
                for alias in node.names:
                    binding = node.level, node.module, alias.name, alias.asname or alias.name
                    if binding in seen:
                        yield path, alias.lineno, f'remove the duplicate re-export of {binding[-1]}'
                    seen.add(binding)
        name = package(lib, path)
        if name in RANKS or name == KERNEL:
            continue
        if name in NAMESPACES and path.name == '__init__.py' and not any(
                not isinstance(node, ast.Expr) for node in tree.body):
            continue
        yield path, 1, (f'{name}/ is not a package of the domain model: place the module in an aggregate, '
                        'cli/ or runtime/, or add the package to RANKS in guards/rules/code/boundaries.py '
                        'with the architecture document')


# A model decides from what it is given: it never reads, writes, runs or asks the clock.
IMPURE_MODULES = {'os', 'io', 'glob', 'shutil', 'socket', 'subprocess', 'tempfile', 'fcntl', 'pathlib', 'time'}
IMPURE_CALLS = {'open', 'now', 'today', 'utcnow', 'read_text', 'read_bytes', 'write_text', 'write_bytes',
                'exists', 'is_file', 'is_dir', 'stat', 'iterdir', 'glob', 'rglob', 'mkdir', 'unlink'}


def impure_models(context):
    """An aggregate's model.py that does I/O, or imports records, adapters or the application."""
    for path, tree in context.factory_sources():
        if path.name != MODEL_MODULE and path.parent.name != MODEL_PACKAGE:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split('.')[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ''
                if node.level and (module.split('.')[-1] == 'records' or module == 'records'
                                   or module.split('.')[0] in ('cli', 'runtime')
                                   or (not module and any(a.name == 'records' for a in node.names))):
                    yield path, node.lineno, f'{module or "records"} imported by a model: callers pass records in'
                names = [] if node.level else [module.split('.')[0]]
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', None)
                if name in IMPURE_CALLS:
                    yield path, node.lineno, f'{name}() in a model: observe in cli/ or a repository and pass the result'
                continue
            else:
                continue
            for name in names:
                if name in IMPURE_MODULES:
                    yield path, node.lineno, f'{name} imported by a model: models are pure'


RULES = (
    Rule('aggregate-privacy', 'code', "imports of another package's private modules or names",
         strict('aggregate-privacy', import_crossings)),
    Rule('layer-direction', 'code', 'imports against the layer and context order, and adapters that import the domain',
         strict('layer-direction', import_crossings)),
    Rule('records-through-repositories', 'code', 'record files parsed outside their repository (records.py)',
         strict('records-through-repositories', record_reads)),
    Rule('thin-native-clients', 'code', 'CLI spawns outside the client module and workflow vocabulary in native code',
         strict('thin-native-clients', native_policy)),
    Rule('domain-packages', 'code', 'unranked factorylib packages or duplicate package re-exports',
         domain_packages),
    Rule('pure-models', 'code', 'I/O, records, adapters or commands in an aggregate model',
         impure_models),
)
