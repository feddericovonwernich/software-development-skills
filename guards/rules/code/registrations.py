"""Registrations only map a harness onto the native core, and the core names no harness (ADR-028).

The extension is one package: core/ holds every native tool and hook, harness-neutral; each other
directory (omp/, and claude/ for Claude Code's MCP lane host and hooks) is a registration that maps one
harness's events, contexts and tool calls onto the core. index.ts at the package root is the entry
OMP loads and counts as a registration. A hook client (claude/hook.ts) runs as a process of its own for
each harness event and only carries it to the registration's lane host: nothing it loads reaches the
core or a package (ADR-029).
"""
import re

from .._rule import Rule
from .boundaries import CORE, EXTENSION, native_sources

# What a registration may import from the core: its public surface, never a module that decides.
CORE_ENTRY = f'{CORE}/index.ts'
IMPORT = re.compile(r'''^\s*(?:import|export)\b[^'"]*?\bfrom\s+['"]([^'"]+)['"]|^\s*import\s+['"]([^'"]+)['"]''')
# Inputs to a decision, or calls to the CLI or another process: these belong to the core.
DECISIONS = (
    (re.compile(r'\bprocess\.env\b'), 'reads the environment'),
    (re.compile(r'\bprocess\.exit\b'), 'ends the process'),
    (re.compile(r'\bBun\.spawn'), 'spawns a process'),
    (re.compile(r'''['"](?:node:)?child_process['"]'''), 'spawns a process'),
)
# Registration modules that run as their own process for each harness event (ADR-029).
HOOK_CLIENTS = ('claude/hook.ts',)
# Names of the harness APIs the core must not reference.
HARNESS_API = re.compile(r'''@oh-my-pi/|\bExtensionAPI\b|\bExtensionContext\b|@anthropic-ai/claude-code|@modelcontextprotocol/''')


def _registration(local):
    """The registration a source of the package belongs to, or None for the core and the review report."""
    parts = local.split('/')
    if len(parts) == 1:
        return parts[0] if parts[0] == 'index.ts' else None
    return None if parts[0] == CORE else parts[0]


def _target(path, specifier):
    """The package file a relative import names, or None for a package or a file outside the extension."""
    if not specifier.startswith('.'):
        return None
    base = (path.parent / specifier).resolve()
    for candidate in (base, base.with_name(base.name + '.ts'), base / 'index.ts'):
        if candidate.is_file():
            return candidate
    return base


def _hook_client(package, local):
    """What a hook client loads beyond node's built-ins and its registration's own modules, transitively."""
    owner, queue, seen = _registration(local), [package / local], set()
    while queue:
        path = queue.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for number, line in enumerate(path.read_text().splitlines(), 1):
            match = IMPORT.match(line)
            specifier = match and (match.group(1) or match.group(2))
            if not specifier or specifier.startswith('node:'):
                continue
            target = _target(path, specifier)
            name = target.relative_to(package).as_posix() if target and target.is_relative_to(package) else specifier
            if target is None or not target.is_relative_to(package) or _registration(name) != owner:
                yield path, number, (f'the hook client {local} loads {name}: it only carries the event to the lane '
                                     "host, so it loads node's built-ins and its registration's own modules, never the core")
            else:
                queue.append(target)


def registration_policy(context):
    root = context.root / EXTENSION
    package = root.resolve()
    for path in native_sources(context.root):
        local = path.relative_to(root).as_posix()
        owner = _registration(local)
        lines = path.read_text().splitlines()
        if owner is None:
            if not local.startswith(f'{CORE}/'):
                continue
            for number, line in enumerate(lines, 1):
                if HARNESS_API.search(line):
                    yield path, number, 'the core names a harness API: declare the shape in core/host.ts and map it in the registration'
                match = IMPORT.match(line)
                target = match and _target(path, match.group(1) or match.group(2))
                if target and target.is_relative_to(package):
                    name = target.relative_to(package).as_posix()
                    if _registration(name) is not None:
                        yield path, number, f'the core imports the registration {name}'
            continue
        for number, line in enumerate(lines, 1):
            for pattern, what in DECISIONS:
                if pattern.search(line):
                    yield path, number, f'a registration {what}: decide in the core and map only'
            match = IMPORT.match(line)
            if not match:
                continue
            target = _target(path, match.group(1) or match.group(2))
            if target is None:
                continue
            name = target.relative_to(package).as_posix() if target.is_relative_to(package) else str(target)
            # A registration imports its own modules and the core's entry; the package entry loads a registration.
            target_owner = _registration(name) if target.is_relative_to(package) else None
            if name != CORE_ENTRY and (target_owner is None or (owner != 'index.ts' and target_owner != owner)):
                yield path, number, (f'a registration imports {name}: import the core only through {CORE_ENTRY}, '
                                     'and no other registration')
    for local in HOOK_CLIENTS:
        yield from _hook_client(package, local)


RULES = (
    Rule('thin-registrations', 'code',
         'native registrations that decide, call the CLI or reach past the core entry, and a core that names a harness',
         registration_policy),
)
