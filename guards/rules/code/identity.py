"""A process's scope is composed in one place per language, so that every record of one can be compared."""
from .._rule import Rule

NAMESPACE = '/proc/self/ns/' + 'pid'
# Every file that reads its own PID namespace, with what it does with it.
READERS = {
    'src/bin/factorylib/runtime/_herdr.py': 'the owner: composes a scope and answers for a recorded one',
    'src/extensions/factory-trace/core/continuation.ts': "a reviewer's host records its own process",
    'src/verification/processes.py': "the external verifier's independent reading",
    'src/verification/fixtures/review_fixture.py': 'reproduces the two-part scope that historical builds recorded',
}


def one_process_scope(context):
    for folder, suffixes in (('src', ('', '.py', '.ts')), ('tests', ('.py',))):
        for path in sorted((context.root / folder).rglob('*')):
            name = path.relative_to(context.root).as_posix()
            if ('node_modules' in path.parts or '__pycache__' in path.parts or path.suffix not in suffixes
                    or name in READERS or not path.is_file()):
                continue
            for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
                if NAMESPACE in line:
                    yield path, number, ("composes a process's scope: a copy that leaves out the container's identity "
                                         'never matches inside one. Use runtime.instance() in factorylib, processScope() in '
                                         'the extension or processes.scope() in the verifier and tests')


RULES = (
    Rule('one-process-scope', 'code', "reading the PID namespace outside the one composer of a process's scope per language",
         one_process_scope),
)
