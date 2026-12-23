"""What a test may start, checked by guards/run.py for every test.

The suite stays fast and safe only while tests follow four rules. The first three
count what the test did, so the verdict is the same on every machine:

1. No real `bin/factory` processes. Use `factory_process.run`, which runs the
   CLI in this process (installed copies too); `factory_process.routed` sends a
   helper module's calls through it. A test whose subject is the process itself
   declares why with `@real_processes(reason)`.
2. No live external tools. `herdr`, `omp`, `docker`, `gh` and `curl` must
   resolve to a stub in a temporary directory, as the Herdr fixtures provide. A
   test that deliberately uses an installed tool declares it with
   `@external_tools(*names, reason=...)`.
3. At most CLI_BUDGET CLI calls. A test that needs a longer history declares
   `@cli_budget(calls, reason=...)`.
4. No factory state and no Claude Code configuration of whoever runs the suite.
   `XDG_STATE_HOME` and `CLAUDE_CONFIG_DIR` name a folder that cannot exist, so
   a test that forgets its own fails on every machine.

Declarations go on the test method or its class, next to the code they excuse.
"""
from pathlib import Path
import shutil
import tempfile

from .._rule import Rule

CLI_BUDGET = 200
EXTERNAL_TOOLS = ('herdr', 'omp', 'claude', 'docker', 'gh', 'curl')
NO_STATE = '/dev/null/state-of-the-test'
REASONS = {
    'entry-point': 'the test checks the executable itself: argv, exit status or installation',
    'concurrency': 'the test races separate processes against a lock or a publication',
    'crash-injection': 'the test kills or interrupts a process part way through a write',
    'equivalence': 'the test compares in-process runs with real processes',
}
_ATTRIBUTE = '__process_policy__'


def _declare(**policy):
    def mark(target):
        setattr(target, _ATTRIBUTE, {**getattr(target, _ATTRIBUTE, {}), **policy})
        return target
    return mark


def real_processes(reason):
    """Allow real bin/factory processes for one of the REASONS."""
    if reason not in REASONS:
        raise ValueError(f'Unknown reason {reason!r}; choose one of {sorted(REASONS)}')
    return _declare(real_processes=reason)


def external_tools(*names, reason):
    """Allow these installed external tools, for a stated reason."""
    unknown = set(names) - set(EXTERNAL_TOOLS)
    if not names or unknown or not reason.strip():
        raise ValueError(f'Declare known tools {EXTERNAL_TOOLS} and a reason')
    return _declare(external_tools=frozenset(names))


def cli_budget(calls, reason):
    """Allow more than CLI_BUDGET CLI calls, for a stated reason."""
    if not isinstance(calls, int) or calls <= CLI_BUDGET or not reason.strip():
        raise ValueError(f'A budget must exceed {CLI_BUDGET} calls and state a reason')
    return _declare(cli_budget=calls)


def policy_of(test):
    """The declarations on a test's class and method, the method's taking precedence."""
    method = getattr(test, getattr(test, '_testMethodName', ''), None)
    return {**getattr(type(test), _ATTRIBUTE, {}), **getattr(method, _ATTRIBUTE, {})}


def classify(argv, path):
    """What a started process is, for these rules: ('factory', None), ('tool', name, real path) or None."""
    if not argv:
        return None
    program = Path(str(argv[0]))

    def is_factory(candidate):
        return candidate.name == 'factory' and (candidate.parent / 'factorylib/core.py').is_file()

    if is_factory(program) or program.name.startswith('python') and any(
            is_factory(Path(str(arg))) for arg in argv[1:]):
        return ('factory',)
    if program.name in EXTERNAL_TOOLS:
        resolved = str(program) if '/' in str(argv[0]) else shutil.which(str(argv[0]), path=path)
        if resolved and not Path(resolved).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
            return ('tool', program.name, resolved)
    return None


def violations(counts, policy, *, real_cli=False):
    """Rule breaches for one test's counts: factory processes, real tools and CLI calls."""
    found = []
    if counts.get('factory') and not real_cli and 'real_processes' not in policy:
        found.append(f"[no-real-factory-processes] started {counts['factory']} real bin/factory process(es). Use factory_process.run "
                     f"(or factory_process.routed for a helper module), or declare "
                     f"@process_policy.real_processes(reason) with one of {sorted(REASONS)}.")
    for name, location in sorted(counts.get('tools', {}).items()):
        if name not in policy.get('external_tools', ()):
            found.append(f'[no-installed-tools] ran the installed {name} ({location}). Put a stub first on PATH in a temporary '
                         f'directory, or declare @process_policy.external_tools({name!r}, reason=...).')
    budget = policy.get('cli_budget', CLI_BUDGET)
    if counts.get('cli', 0) > budget:
        found.append(f"[cli-call-budget] made {counts['cli']} CLI calls, over the budget of {budget}. Test less per case, or "
                     f"declare @process_policy.cli_budget(calls, reason=...).")
    return found


RULES = (
    Rule('no-real-factory-processes', 'runtime', 'tests that start real bin/factory processes without a declared reason'),
    Rule('no-installed-tools', 'runtime', 'tests that run an installed herdr, omp, docker, gh or curl instead of a stub'),
    Rule('cli-call-budget', 'runtime', f'tests that make more than {CLI_BUDGET} CLI calls without a declared budget'),
    Rule('no-inherited-state', 'runtime', "tests that use the Langfuse credentials, locks or Claude Code configuration of whoever runs them"),
)
