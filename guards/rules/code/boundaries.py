"""Boundaries of the domain model: .agent/skills/domain-model/references/architecture.md.

Each rule counts crossings per file. While the migration is in progress a rule
is a ratchet: guards/baselines/<rule-id>.json lists the crossings each file has
today, the count must match exactly (fix a crossing, then lower its entry),
and guards/ratchet.py refuses a change that raises a rule's total. A rule with
an empty baseline is strict.
"""
import ast
from collections import Counter, defaultdict
import json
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
# Packages that predate the model. They rank as application code until they dissolve.
LEGACY_RANK = 8
LEGACY = {'delivery', 'handoffs', 'review', 'recovery', 'integrations'}
# Adapters observe and act for the application; they use only the kernel.
ADAPTERS = {'runtime': {KERNEL}}
# Raw readers of record files. Only a repository (records.py) or the kernel calls them.
RAW_READERS = {'load_note', 'loads', 'safe_load', 'load'}
RECORD_MODULE = 'records.py'


def package(lib, path):
    folder = path.parent.relative_to(lib).as_posix()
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
    return RANKS.get(name, LEGACY_RANK if name in LEGACY else None)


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
                elif target.startswith('delivery/') and module.name != '__init__.py':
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
EXTENSION = 'src/extensions/factory-trace'
CLIENT = 'cli.ts'
# The modules that may spawn a process: the factory CLI client, and runtime.ts, the Herdr adapter.
SPAWNERS = {CLIENT, 'runtime.ts'}
POLICY_WORDS = re.compile(
    r"""['"`](contextual-a|fresh-b|independent|author|fixer|verifier|architecture|worker|"""
    r"""COMPLETE|BLOCKED|PARTIAL|NO_PROGRESS|IMPEDIMENT|APPROVED|REQUEST_CHANGES)['"`]"""
    r"""|\.(launch|receipt|settled|host|execution)\.(json|md)|(verdict|outcome|round|dispatch)\.md""")
SCRIPTS = ('src/bin/software-factory-omp', 'src/bin/start-software-factory')


def native_policy(context):
    root = context.root
    sources = sorted(p for p in (root / EXTENSION).rglob('*.ts')
                     if 'node_modules' not in p.parts and not p.name.endswith('.test.ts'))
    for path in [*sources, *(root / name for name in SCRIPTS)]:
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if 'Bun.spawn' in line and path.name not in SPAWNERS:
                yield 'thin-native-clients', path, number, f'spawns a process outside {CLIENT} (the CLI) and runtime.ts (Herdr)'
            for match in POLICY_WORDS.finditer(line):
                yield 'thin-native-clients', path, number, f'hard-codes workflow vocabulary {match.group(0)}'


def _baseline(context, rule_id):
    path = context.root / 'guards/baselines' / f'{rule_id}.json'
    return json.loads(path.read_text()) if path.is_file() else {}


def _key(rule_id, path, line, message):
    # An import crossing is a dependency: the same name imported again in the file is the same crossing.
    # Every other crossing is a site of its own.
    return (path, message) if SOURCES[rule_id] is import_crossings else (path, line, message)


def ratchet(rule_id, source):
    def check(context):
        found = defaultdict(list)
        seen = set()
        for rid, path, line, message in source(context):
            if rid == rule_id and _key(rule_id, path, line, message) not in seen:
                seen.add(_key(rule_id, path, line, message))
                found[path.relative_to(context.root).as_posix()].append((path, line, message))
        allowed = _baseline(context, rule_id)
        for name in sorted(set(found) | set(allowed)):
            items, limit = found.get(name, []), allowed.get(name, 0)
            if len(items) > limit:
                for path, line, message in items:
                    yield path, line, (f'{message}. {len(items)} here, {limit} allowed: follow the domain model '
                                       '(.agent/skills/domain-model) instead of adding a crossing')
            elif len(items) < limit:
                yield context.root / name, 1, (f'{limit - len(items)} fewer {rule_id} crossings than '
                                               f'guards/baselines/{rule_id}.json allows: lower its entry to {len(items)}')
    return check


def counts(context, rule_id, source):
    keys = {_key(rule_id, path, line, message) for rid, path, line, message in source(context) if rid == rule_id}
    found = Counter(key[0].relative_to(context.root).as_posix() for key in keys)
    return dict(sorted(found.items()))


SOURCES = {
    'aggregate-privacy': import_crossings,
    'layer-direction': import_crossings,
    'records-through-repositories': record_reads,
    'thin-native-clients': native_policy,
}

RULES = (
    Rule('aggregate-privacy', 'code', "imports of another package's private modules or names",
         ratchet('aggregate-privacy', import_crossings)),
    Rule('layer-direction', 'code', 'imports against the layer and context order, and adapters that import the domain',
         ratchet('layer-direction', import_crossings)),
    Rule('records-through-repositories', 'code', 'record files parsed outside their repository (records.py)',
         ratchet('records-through-repositories', record_reads)),
    Rule('thin-native-clients', 'code', 'CLI spawns outside the client module and workflow vocabulary in native code',
         ratchet('thin-native-clients', native_policy)),
)
