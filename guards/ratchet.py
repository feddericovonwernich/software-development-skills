"""Refuse a change that raises a boundary rule's total over the base revision.

Usage: python3 guards/ratchet.py BASE_REF [--write]

Each file in guards/baselines/ lists the crossings a ratchet rule still allows.
Entries may move between files (code moves) and may shrink, but a rule's
total may not grow. --write rewrites every baseline to today's counts, for a
change that fixes crossings; the comparison still runs afterwards.
"""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guards.rules import Context  # noqa: E402
from guards.rules.code import boundaries  # noqa: E402

BASELINES = ROOT / 'guards/baselines'


def write():
    context = Context()
    for rule_id, source in boundaries.SOURCES.items():
        found = boundaries.counts(context, rule_id, source)
        (BASELINES / f'{rule_id}.json').write_text(json.dumps(found, indent=2) + '\n')


def total(text):
    return sum(json.loads(text).values()) if text else 0


def main(argv):
    if not argv or argv[0].startswith('-'):
        sys.exit(__doc__)
    base = argv[0]
    if '--write' in argv:
        write()
    failures = []
    for path in sorted(BASELINES.glob('*.json')):
        name = path.relative_to(ROOT).as_posix()
        shown = subprocess.run(['git', 'show', f'{base}:{name}'], cwd=ROOT, capture_output=True, text=True)
        before = total(shown.stdout) if shown.returncode == 0 else None
        after = total(path.read_text())
        if before is not None and after > before:
            failures.append(f'{name}: {after} crossings, {before} on {base}. Fix crossings instead of allowing more.')
        print(f'{path.stem}: {before if before is not None else "new"} -> {after}')
    if failures:
        sys.exit('\n'.join(failures))


if __name__ == '__main__':
    main(sys.argv[1:])
