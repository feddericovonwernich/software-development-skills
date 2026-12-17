"""Keep every source and test file small enough to read whole and own one concept (#119, ADR-015)."""
from .._rule import Rule

# Lines a tracked Python, TypeScript or src/bin script may hold. The median file holds about 130.
LIMIT = 500
# Searched for sources; dependencies and caches are not ours.
FOLDERS = ('src', 'tests', 'guards')
SKIPPED = {'node_modules', '__pycache__'}


def sources(root):
    for folder in FOLDERS:
        for path in sorted((root / folder).rglob('*')):
            if not path.is_file() or SKIPPED & set(path.parts):
                continue
            if path.suffix in ('.py', '.ts') or (path.parent == root / 'src/bin' and not path.suffix):
                yield path


def oversized(context):
    """A file over the limit. The rule is strict: #119 split every file that was over it."""
    for path in sources(context.root):
        lines = len(path.read_text(errors='replace').splitlines())
        if lines > LIMIT:
            yield path, 1, (f'{lines} lines, over {LIMIT}: split it into modules that each own one concept '
                            '(not part1/part2 or utils), named for what they hold')


RULES = (
    Rule('file-size', 'code', 'source and test files over LIMIT lines', oversized),
)
