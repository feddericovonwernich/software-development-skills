"""What a project's checkouts show of work that is not finished: one reader for `bring` here and `list` in a container (ADR-047).

It only reads. It needs nothing but Python and Git, because a container gets it on its standard input, after factorylib's
delivery/ticket/runs.py, and runs both as one program.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys

if 'run_tickets' not in globals():
    globals().update({name: value for name, value in runpy.run_path(
        str(Path(__file__).resolve().parents[2] / 'bin/factorylib/delivery/ticket/runs.py')).items() if not name.startswith('__')})

FINISHED = ('Done', 'Cancelled')
UNDER_WAY = ('In Progress', 'Blocked')
RUNS = '.sdlc/orchestrations'
VAULT = 'obsidian-vault/tickets-system'
# Nothing of the project runs, and nothing is written or fetched, by asking Git about it.
SAFE = ('-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.untrackedCache=false')
QUIET = dict(GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1', LC_ALL='C')


class Unreadable(Exception):
    pass


def environment():
    return {**{name: value for name, value in os.environ.items() if not name.startswith('GIT_')}, **QUIET}


def git(root, *args, input=None, check=True):
    """What a Git command that only reads prints, as bytes."""
    done = subprocess.run(['git', '-C', str(root), *SAFE, *args], input=input, capture_output=True, env=environment())
    if check and done.returncode:
        raise Unreadable(f'git {args[0]} failed in {root}: {done.stderr.decode(errors="replace").strip()}')
    return b'' if done.returncode else done.stdout


def text(root, *args, **options):
    return git(root, *args, **options).decode(errors='surrogateescape').strip()


def worktrees(root):
    """The folders of a repository's worktrees, the main one first, that still exist."""
    listed = git(root, 'worktree', 'list', '--porcelain', '-z').decode(errors='surrogateescape').split('\0')
    return [path for path in (Path(line[9:]) for line in listed if line.startswith('worktree ')) if path.is_dir()]


def _status(found, name, content):
    """Add a ticket note's status to found, by its ID."""
    head = front(content)
    status = values(head, 'status') if head else []
    identifier = TICKET.match(Path(name).stem) or re.search(r'(?m)^Ticket ID:[ \t]*(\S+)', content)
    if len(status) != 1 or not identifier:
        return
    identifier = identifier[identifier.re.groups]
    if found.setdefault(identifier, status[0]) != status[0]:
        raise Unreadable(f'several notes of {identifier} disagree about its status')


def committed_notes(root):
    """The status of every ticket note in the commit that is checked out."""
    listed = git(root, 'ls-tree', '-r', '-z', 'HEAD', '--', VAULT, check=False).decode(errors='surrogateescape').split('\0')
    names = {}
    for line in filter(None, listed):
        kind, name = line.split('\t', 1)
        if re.fullmatch(rf'{VAULT}/[^/]+/tickets/[^/]+\.md', name) and kind.startswith('100'):
            names[name] = kind.split()[2]
    data, found = git(root, 'cat-file', '--batch', input=''.join(f'{oid}\n' for oid in names.values()).encode()), {}
    for name in names:
        header, _, data = data.partition(b'\n')
        size = int(header.split()[2])
        _status(found, name, data[:size].decode('utf-8'))
        data = data[size + 1:]
    return found


def written_notes(root):
    """The same of the files as they are now."""
    found = {}
    for path in sorted((root / VAULT).glob('*/tickets/*.md')):
        if path.is_file() and not path.is_symlink():
            _status(found, path.name, path.read_text(encoding='utf-8'))
    return found


def _branches(root, run, ticket):
    """The branches of a delivery with their commits: the one its folder is on, and the one its dispatches name."""
    found = set()
    if ticket in delivered(run, json.loads):
        head = text(root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False)
        if head:
            found.add((text(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False) or 'detached', head))
    for dispatch in sorted((run / 'factory' / ticket).glob('ticket-dispatch*.md')):
        for name in values(front(dispatch.read_text(encoding='utf-8')) or '', 'branch'):
            tip = text(root, 'rev-parse', '--verify', '--quiet', f'refs/heads/{name}^{{commit}}', check=False)
            if tip:
                found.add((name, tip))
    return found


def _open_effects(run):
    """The replay attempts of a delivery whose external effects nobody resolved."""
    last = {}
    for event in sorted((run / 'holds').glob('event-*.md')):
        head = front(event.read_text(encoding='utf-8')) or ''
        (attempt,), (action,) = values(head, 'attempt'), values(head, 'action')
        last[attempt] = action
    return sorted(attempt for attempt, action in last.items() if action != 'resolve')


def _ledger(folder):
    """The events of one ticket in a private ledger, each checked against its name."""
    events = []
    for path in sorted(folder.iterdir()):
        raw = path.read_bytes()
        if path.name != f'{len(events):06}-{hashlib.sha256(raw).hexdigest()}.json':
            raise Unreadable(f'{path} is damaged')
        events.append(json.loads(raw))
    if not events:
        raise Unreadable(f'{folder} is empty')
    return events


def _folders(path):
    return sorted(entry for entry in path.iterdir() if entry.is_dir()) if path.is_dir() else []


def _signs(root):
    runs, tickets, refused, finished = [], {}, [], committed_notes(root)

    def add(ticket, why, branches=()):
        if finished.get(ticket) not in FINISHED:
            entry = tickets.setdefault(ticket, dict(found=[], branches=set()))
            entry['found'].append(why)
            entry['branches'] |= set(branches)
    for tree in worktrees(root):
        for run in _folders(tree / RUNS):
            if os.path.lexists(run / 'factory/owner.lock'):
                runs.append(f'run {run.name} in {tree} was not released by its coordinator')
            refused += [f'the external effects of {attempt} in run {run.name} of {tree} are not resolved'
                        for attempt in _open_effects(run)]
            for ticket in sorted(run_tickets(run, json.loads)):
                add(ticket, f'run {run.name} in {tree} holds a delivery of it', _branches(tree, run, ticket))
        committed, written = committed_notes(tree), written_notes(tree)
        for ticket in sorted({*committed, *written}):
            states = {committed.get(ticket), written.get(ticket)} & set(UNDER_WAY)
            if states:
                add(ticket, f'its note in {tree} says {" and ".join(sorted(states))}')
    common = Path(text(root, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
    store = common / 'software-factory/v1'
    for folder in _folders(store / 'recovery'):
        state = _ledger(folder)[-1]['state']
        if state != 'adopted':
            refused.append(f'the recovery of {folder.name} is not finished: it is {state}')
    for folder in _folders(store / 'restarts'):
        events = _ledger(folder)
        if events[-1]['kind'] != 'started':
            add(folder.name, 'it was left behind before' if events[-1]['kind'] == 'left' else 'it was restarted and has no first dispatch',
                [tuple(branch) for event in events for branch in event.get('branches', ())])
    for run in _folders(store / 'archive'):
        for ticket in sorted({Path(item['path']).parent.name for event in run.glob('*.json')
                              for item in json.loads(event.read_bytes())['files']}):
            if TICKET.fullmatch(ticket):
                add(ticket, f'the coordination history of run {run.name} holds a delivery of it')
    return dict(runs=runs, refused=refused, tickets={
        ticket: dict(found=entry['found'], branches=sorted(map(list, entry['branches']))) for ticket, entry in sorted(tickets.items())})


def signs(root):
    """The signs of unfinished work in a project: runs, tickets with their old branches, and what nobody may leave as it is."""
    try:
        return _signs(root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as reason:
        raise Unreadable(f'a record of {root} cannot be read: {reason}') from None


def projects(folders):
    """The repositories that these folders belong to, each once, by its main worktree."""
    found = {}
    for folder in map(Path, folders):
        if folder.is_dir() and git(folder, 'rev-parse', '--show-toplevel', check=False):
            found.setdefault(str(worktrees(folder)[0]))
    return list(found)


def main(folders):
    """Print what each project of these folders shows, or why it cannot be read."""
    shown = {}
    for project in projects(folders):
        try:
            shown[project] = signs(Path(project))
        except Unreadable as reason:
            shown[project] = dict(error=str(reason))
    print(json.dumps(shown))


if __name__ == '__main__':
    main(sys.argv[1:])
