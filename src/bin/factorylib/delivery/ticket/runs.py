"""Which tickets a run's folder holds a delivery of, in every layout the factory has written (factory-run-layout).

It answers only which tickets, from the names the layout gives, and uses only the standard library: `factory-sandbox` also
runs this file as it is, inside a container whose factory can be older (ADR-047). The caller gives the parser of a pin,
which here is the one of records.py.
"""
import os
from pathlib import Path
import re

TICKET = re.compile(r'\b[A-Z][A-Z0-9]*-[A-Z][A-Z0-9]*-(?!0+\b)[0-9]{3,}\b')  # As planning/model/identity.py has it.


def front(text):
    """The frontmatter of a note, or None when it has none."""
    if not re.match(r'---[ \t]*\n', text):
        return None
    head, end, _ = text.partition('\n')[2].partition('\n---')
    if not end:
        raise ValueError('unterminated frontmatter')
    return head


def _plain(value):
    quoted = re.match(r'([\'"])(.*?)\1[ \t]*(?:#.*)?$', value)
    return quoted[2] if quoted else re.sub(r'[ \t]+#.*$', '', value)


def values(head, name):
    """Every plain value of a key in frontmatter, without quotes or a comment behind it."""
    return [_plain(found) for found in re.findall(rf'(?m)^[ \t]*(?:- )?{name}:[ \t]*(\S.*?)[ \t]*$', head)]


def named(path):
    """The tickets that a brief or an index names: by its fields, or anywhere in one that predates them."""
    text = path.read_text(encoding='utf-8')
    head = front(text)
    return set(TICKET.findall(text) if head is None else values(head, 'ticket'))


def delivered(run, parse_pin):
    """The ticket whose delivery root this folder is, as a set. Records that disagree say nothing that can be trusted."""
    found = set()
    if not os.access(run, os.R_OK | os.X_OK):  # Its files would look as if they were not there.
        raise PermissionError(f'{run} cannot be opened')
    if os.path.lexists(run / 'factory-record'):
        found.add(Path((run / 'factory-record').read_text(encoding='utf-8').strip()).parent.name)
    if os.path.lexists(run / 'layout.json'):
        found.add(parse_pin((run / 'layout.json').read_bytes())['ticket'])
    names = named(run / 'ticket-run.md') if os.path.lexists(run / 'ticket-run.md') else set()
    if len(found) > 1 or found and names and not found & names:
        raise ValueError(f'{run} names several tickets: {", ".join(sorted(map(str, found | names)))}')
    return found or names


def assigned(run):
    """The tickets that a coordinator's folder has a dispatch, claim or pin of, complete or cut short."""
    folder, index = run / 'factory', run / 'factory/factory-run.md'
    found = {entry.name for entry in folder.iterdir() if TICKET.fullmatch(entry.name)} if folder.is_dir() else set()
    return found | (named(index) if os.path.lexists(index) else set())


def run_tickets(run, parse_pin):
    return delivered(run, parse_pin) | assigned(run)
