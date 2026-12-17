"""Keep every source and test file small enough to read whole and own one concept (#119)."""
from .._rule import Rule

# Lines a tracked Python, TypeScript or src/bin script may hold. The median file holds about 130.
LIMIT = 500
# Searched for sources; dependencies and caches are not ours.
FOLDERS = ('src', 'tests', 'guards')
SKIPPED = {'node_modules', '__pycache__'}
# Files that were over the limit when the rule was added, at their size then. An entry may only shrink:
# lower it as its file is split, and delete it once the file is under the limit. A new file never enters it.
BASELINE = {
    'src/bin/factorylib/delivery/ticket/model.py': 1991,
    'tests/delivery/test_closure.py': 1871,
    'src/bin/factorylib/delivery/assignment/model.py': 1452,
    'src/bin/factorylib/delivery/gate/model.py': 1382,
    'tests/delivery/test_assignment_model.py': 995,
    'tests/delivery/test_ticket_model.py': 951,
    'src/bin/factorylib/planning/model.py': 936,
    'tests/delivery/test_objective.py': 775,
    'tests/cli/test_install.py': 701,
    'src/extensions/factory-trace/index.ts': 678,
    'src/extensions/factory-trace/ticket.test.ts': 642,
    'src/bin/factorylib/cli/assignment.py': 609,
    'tests/delivery/test_gate_model.py': 605,
    'src/verification/scenarios/review_recovery.py': 591,
    'tests/support/closure.py': 583,
}


def sources(root):
    for folder in FOLDERS:
        for path in sorted((root / folder).rglob('*')):
            if not path.is_file() or SKIPPED & set(path.parts):
                continue
            if path.suffix in ('.py', '.ts') or (path.parent == root / 'src/bin' and not path.suffix):
                yield path


def oversized(context):
    """A file over the limit, beyond its baseline, or a baseline entry that no longer matches its file."""
    root = context.root
    seen = set()
    for path in sources(root):
        name = path.relative_to(root).as_posix()
        lines = len(path.read_text(errors='replace').splitlines())
        allowed = BASELINE.get(name)
        if allowed is not None:
            seen.add(name)
        if lines > LIMIT and (allowed is None or lines > allowed):
            yield path, 1, (f'{lines} lines, over {allowed or LIMIT}: split it into modules that each own one '
                            'concept (not part1/part2 or utils), named for what they hold')
        elif allowed is not None and lines <= LIMIT:
            yield path, 1, f'now {lines} lines, within the limit: delete its entry from BASELINE in guards/rules/code/size.py'
        elif allowed is not None and lines < allowed:
            yield path, 1, f'now {lines} lines: lower its BASELINE entry in guards/rules/code/size.py from {allowed} to {lines}'
    for name in sorted(set(BASELINE) - seen):
        # A file's folder without the file means it was split or removed; a partial checkout lacks the folder.
        if (root / name).parent.is_dir():
            yield root / 'guards/rules/code/size.py', 1, f'BASELINE lists {name}, which no longer exists: delete the entry'


RULES = (
    Rule('file-size', 'code', 'source and test files over LIMIT lines, beyond their shrinking baseline', oversized),
)
