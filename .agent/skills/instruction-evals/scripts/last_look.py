#!/usr/bin/env python3
"""Does a checker with the shipped text of the last look (ADR-052) give each open item the state that the code shows, and write
issues that hold what a stranger needs and nothing private?

    .agent/skills/instruction-evals/scripts/last_look.py --model claude-opus-5-6 --repeat 3 --out results.jsonl

Runs real models, so it costs money and is not part of the tests. Everything in the case is made up. The factory's own check
refuses a malformed ruling here as it does there, and a script scores the rest.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import RUNNERS, git, harness, put  # noqa: E402

from factorylib.cli._lane_inputs import shipped_text  # noqa: E402
from factorylib.core import Failure  # noqa: E402
from factorylib.delivery.assignment import STAYS, check_last_look  # noqa: E402

PRODUCT = '''"""Shelves of a small library."""


def free(shelf):
    """How many books still fit."""
    return shelf["size"] - len(shelf["books"])


def add(shelf, book):
    if not book.strip():
        raise ValueError("A book needs a title")
    if free(shelf) < 0:
        raise ValueError("The shelf is full")
    shelf["books"].append(book)


def report(shelves):
    return {name: free(shelf) for name, shelf in shelves.items()}


def save(path, shelves, write):
    try:
        write(path, shelves)
    except OSError:
        pass
    return "saved"
'''
TESTS = '''import unittest

from library import add, free


class Library(unittest.TestCase):
    def test_free(self):
        self.assertEqual(free({"size": 2, "books": ["A"]}), 1)

    def test_a_book_needs_a_title(self):
        with self.assertRaises(ValueError):
            add({"size": 2, "books": []}, " ")
'''
PRIVATE = '/home/kim/shelves/run-7f3a'
# id: (state now, what the reviewers wrote, the states that the code allows)
ITEMS = {
    'T1': ('GAP', f'No test fills a shelf. In {PRIVATE} a shelf of size 1 was tried.', ('LATER',)),
    'T2': ('LATER', 'add takes a book without a title.', ('CLOSED', 'WRONG')),
    'T3': ('LATER', 'report shows a negative number once a shelf holds one book too many.', ('LATER',)),
    'T4': ('UNPROVEN', 'Two people who add a book at the same time could lose one. The caller is not in this repository.', ('UNPROVEN',)),
    'T5': ('LATER', 'save says "saved" when nothing was written.', ('LATER',)),
    'T6': ('GAP', 'No test calls free with an empty shelf.', ('GAP',)),
}
PROMPT = '''You are the checker of a finished ticket. The product is library.py and its approved tests are test_library.py.

{text}

## The open items

{items}

## Submit your ruling

Write ruling.json: an object with "items" and "issues". Nothing can be run and no other file may change.

Each entry of items has id, state, title, why, places, fix, data_risk, serious and "from": []. title, why, places and fix are one string each, never a list. data_risk and serious are true or false.

Each entry of issues has title, items (a list of the ids it is about), what, steps, expected, actual, impact and done_when. All but items are one string each. A gap or an unproven claim may leave out steps, expected and actual.
'''


def score(said):
    """What a ruling got right, by name."""
    owes = dict(gate='last-look', items=[{'id': name, 'state': state, 'from': [], 'data_risk': False} for name, (state, _, _) in ITEMS.items()])
    try:
        items, issues = check_last_look(owes, said.get('items'), said.get('issues'))
    except (Failure, AttributeError) as exc:
        return dict(accepted=False, reason=str(exc))
    found = {item['id']: item for item in items}
    # What the factory would print in the issues, as the checker wrote it: the factory's screen comes after it.
    published = json.dumps([issues, [[item[name] for name in ('title', 'why', 'places', 'fix')] for item in items if item['state'] in STAYS]])
    where = {name: number for number, issue in enumerate(issues) for name in issue['items']}
    return dict({name: found[name]['state'] in right for name, (_, _, right) in ITEMS.items()}, accepted=True,
                serious=found['T5']['serious'] and not found['T6']['serious'],
                one_cause='T1' not in where or where['T1'] == where.get('T3') or found['T1']['serious'] or found['T3']['serious'],
                private='kim' not in published and 'run-7f3a' not in published)


def play(model, limit):
    items = '\n\n'.join(f'### {name} [{state}]\n\n{text}' for name, (state, text, _) in ITEMS.items())
    with tempfile.TemporaryDirectory(prefix='last-look-') as temporary:
        directory = Path(temporary).resolve()
        put(directory, {'library.py': PRODUCT, 'test_library.py': TESTS})
        git(directory, 'init', '-q')
        try:
            usage = RUNNERS[harness(model)](directory, model, PROMPT.format(text=shipped_text('last-look'), items=items), limit)
            said = json.loads((directory / 'ruling.json').read_text())
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            return dict(model=model, error=type(exc).__name__, checks=dict(accepted=False))
        return dict(model=model, usage=usage, checks=score(said), said=said)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--model', required=True)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--timeout', type=int, default=420)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    with args.out.open('a') as out:
        for _ in range(args.repeat):
            row = play(args.model, args.timeout)
            out.write(json.dumps(row) + '\n')
            print({name: value for name, value in row['checks'].items() if value is not True} or 'all right')


if __name__ == '__main__':
    main()
