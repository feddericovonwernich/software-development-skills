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


def contents(root, objects):
    """The bytes of these objects of a repository, in their order."""
    data = git(root, 'cat-file', '--batch', input=''.join(f'{oid}\n' for oid in objects).encode())
    for _ in objects:
        header, _, data = data.partition(b'\n')
        if len(header.split()) != 3:
            raise Unreadable(f'an object of {root} is missing: {header.decode()}')
        size = int(header.split()[2])
        yield data[:size]
        data = data[size + 1:]


def plain_status(raw):
    """The status in a note's frontmatter, if it is written once and plainly; whatever else YAML allows is not guessed."""
    head = front(raw.decode('utf-8')) or ''
    keys = re.findall(r'(?m)^[^\s#-].*', head)
    status = re.findall(r'(?m)^status:[ \t]+([\'"]?)([A-Za-z][A-Za-z ]*?)\1(?:[ \t]+#.*|[ \t]*)(?=\n\S|\s*\Z)', head)
    if len(status) != 1 or sum(bool(re.match(r'status[ \t]*:', key)) for key in keys) != 1 or not all(
            re.match(r'[A-Za-z_][\w .-]*:(\s|$)', key) for key in keys):
        raise ValueError('its status is not one plain line')
    return status[0][1]


def _status(found, name, raw, read):
    """Add a ticket note's status and name to found, by its ID. A file without an ID is no ticket."""
    identifier = TICKET.match(Path(name).stem) or re.search(r'(?m)^Ticket ID:[ \t]*(\S+)', raw.decode('utf-8'))
    if not identifier:
        return
    identifier = identifier[identifier.re.groups]
    try:
        status = read(raw)
    except ValueError as reason:
        raise Unreadable(f'{name} cannot be read: {reason}') from None
    if found.setdefault(identifier, (status, name))[0] != status:
        raise Unreadable(f'several notes of {identifier} disagree about its status')


def committed_notes(root, read=plain_status, commit='HEAD', only=None):
    """The status and the name of every ticket note in a commit, by default the one that is checked out, or of only one ticket."""
    if commit == 'HEAD' and not text(root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False):
        return {}  # Nothing is committed yet.
    listed = git(root, 'ls-tree', '-r', '-z', commit, '--', VAULT).decode(errors='surrogateescape').split('\0')
    names = {}
    for line in filter(None, listed):
        kind, name = line.split('\t', 1)
        other = only and TICKET.match(Path(name).stem)
        if re.fullmatch(rf'{VAULT}/[^/]+/tickets/[^/]+\.md', name) and kind.startswith('100') and not (other and other[0] != only):
            names[name] = kind.split()[2]
    found = {}
    for name, content in zip(names, contents(root, names.values())):
        _status(found, name, content, read)
    return found


def written_notes(root, read=plain_status):
    """The same of the files as they are now."""
    found = {}
    for path in sorted((root / VAULT).glob('*/tickets/*.md')):
        if path.is_file() and not path.is_symlink():
            _status(found, path.name, path.read_bytes(), read)
    return found


def _branches(root, run, ticket):
    """The branches of a delivery with their commits: the one its folder is on, and the one its dispatches name."""
    found = set()
    if ticket in delivered(run, json.loads):
        head = text(root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False)
        if head:
            found.add((text(root, 'symbolic-ref', '--quiet', 'HEAD', check=False).removeprefix('refs/heads/') or 'detached', head))
    for dispatch in sorted((run / 'factory' / ticket).glob('ticket-dispatch*.md')):
        for name in values(front(dispatch.read_text(encoding='utf-8')) or '', 'branch'):
            tip = text(root, 'rev-parse', '--verify', '--quiet', f'refs/heads/{name}^{{commit}}', check=False)
            if tip:
                found.add((name, tip))
    return found


def _proven(run, head):
    """Whether the evidence that a resolution names is still there as it was, by the rule of delivery/ticket/model/holds.py."""
    (name,), (digest,) = values(head, 'evidence'), values(head, 'sha256')
    path, parts = run / name, name.split('/')
    if name.startswith('/') or {'', '.', '..'} & set(parts) or 'evidence' not in parts[:-1] or parts[0] == 'holds':
        return False
    linked = any(one.is_symlink() for one in (path, *path.parents) if one != run and one.is_relative_to(run))
    return not linked and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


def open_effects(run):
    """The replay attempts of a delivery whose external effects are not proven resolved, for a place without the factory's code."""
    resolved = {}
    for number, event in enumerate(sorted((run / 'holds').iterdir()) if (run / 'holds').is_dir() else (), 1):
        head = front(event.read_text(encoding='utf-8')) or ''
        (attempt,), (action,), (sequence,) = (values(head, name) for name in ('attempt', 'action', 'sequence'))
        if event.name != f'event-{number:06}.md' or sequence != str(number) or (action, attempt in resolved) not in (
                ('record', False), ('resolve', True)) or action == 'resolve' and values(head, 'authorized') != ['true']:
            raise Unreadable(f'{event} does not follow the events before it')
        resolved[attempt] = action == 'resolve' and _proven(run, head)
    return sorted(attempt for attempt, done in resolved.items() if not done)


def _again(tree, judge, ticket, read):
    """Whether a checkout took a ticket up again: it was finished already where the histories of the checkout and the judge part.

    An old checkout still shows the status of its time, and says nothing. One without a common history, or where that cannot be
    read, is not taken for old.
    """
    head = text(judge, 'rev-parse', '--verify', 'HEAD')
    common = text(tree, 'merge-base', '--all', 'HEAD', head, check=False).split()
    for commit in common:
        try:
            if committed_notes(tree, read, commit, ticket).get(ticket, ('',))[0] in FINISHED:
                return True
        except (Unreadable, ValueError):
            return True
    return not common


def _finished(trees, judges, read):
    """The tickets that are over: one of these judging checkouts has them finished in its commit, and nobody took them up again since.

    trees holds each checkout's (committed, written) notes.
    """
    over = set()
    for judge in judges:
        for ticket, (status, _) in trees[judge][0].items():
            if status not in FINISHED or ticket in over:
                continue
            going = [tree for tree, notes in trees.items() if any(found.get(ticket, ('',))[0] in UNDER_WAY for found in notes)]
            if not any(_again(tree, judge, ticket, read) for tree in going):
                over.add(ticket)
    return over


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


def _signs(root, anywhere, read, effects, waits):
    runs, tickets, refused = [], {}, []
    trees = {tree: (committed_notes(tree, read), written_notes(tree, read)) for tree in worktrees(root)}
    finished = _finished(trees, trees if anywhere else [tree for tree in trees if tree.samefile(root)], read)

    def add(ticket, why, branches=(), held=False):
        if held or ticket not in finished:
            entry = tickets.setdefault(ticket, dict(found=[], branches=set()))
            entry['found'].append(why)
            entry['branches'] |= set(branches)
    for tree, (committed, written) in trees.items():
        for run in _folders(tree / RUNS):
            if os.path.lexists(run / 'factory/owner.lock'):
                runs.append(f'run {run.name} in {tree} was not released by its coordinator')
            refused += [f'the external effects of {attempt} in run {run.name} of {tree} are not resolved'
                        for attempt in effects(run)]
            for ticket in sorted(run_tickets(run, json.loads)):
                add(ticket, f'run {run.name} in {tree} holds a delivery of it', _branches(tree, run, ticket))
        for ticket in sorted({*committed, *written}):
            states = {notes[ticket][0] for notes in (committed, written) if ticket in notes} & set(UNDER_WAY)
            if states:
                add(ticket, f'its note in {tree} says {" and ".join(sorted(states))}')
    common = Path(text(root, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
    store = common / 'software-factory/v1'
    for folder in _folders(store / 'recovery'):
        state = _ledger(folder)[-1]['state']
        if state != 'adopted':
            refused.append(f'the recovery of {folder.name} is not finished: it is {state}')
    for run in _folders(store / 'archive'):
        for ticket in sorted({Path(item['path']).parent.name for event in run.glob('*.json')
                              for item in json.loads(event.read_bytes())['files']}):
            if TICKET.fullmatch(ticket):
                add(ticket, f'the coordination history of run {run.name} holds a delivery of it')
    for folder in _folders(store / 'restarts'):
        events = _ledger(folder)
        branches = [tuple(branch) for event in events for branch in event.get('branches', ())]
        waiting = waits(root, folder.name, events)
        if waiting or folder.name not in tickets:  # A start is noted just before its dispatch exists.
            add(folder.name, 'it was left behind before' if events[-1]['kind'] == 'left' else 'it was restarted and has no first dispatch',
                # What holds a ticket moves with it, whatever its note says.
                branches, held=not anywhere and waiting)
        else:
            tickets[folder.name]['branches'] |= set(branches)
    return dict(runs=runs, refused=refused, tickets={
        ticket: dict(found=entry['found'], branches=sorted(map(list, entry['branches']))) for ticket, entry in sorted(tickets.items())})


def waits_plainly(root, ticket, events):
    """Whether a restart ledger still holds its ticket, by its last event alone; `bring` asks the factory's own code."""
    return events[-1]['kind'] != 'started'


def signs(root, anywhere=False, read=plain_status, effects=open_effects, waits=waits_plainly):
    """The signs of unfinished work in a project: runs, tickets with their old branches, and what nobody may leave as it is.

    A ticket is finished when the commit that this checkout is on says so, or, with anywhere, that of any of its worktrees.
    read gives a note's status, effects a delivery's unresolved ones, and waits says whether a restart ledger still holds its
    ticket: `bring` decides with the factory's own code.
    """
    try:
        return _signs(Path(root), anywhere, read, effects, waits)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as reason:
        raise Unreadable(f'a record of {root} cannot be read: {reason}') from None


def projects(folders):
    """The repositories that these folders belong to, each once, by its main worktree, with why it cannot be read or None."""
    found = {}
    for folder in map(Path, folders):
        if not os.path.isdir(folder):
            continue
        if not os.access(folder, os.R_OK | os.X_OK):
            found[str(folder)] = 'this folder cannot be opened'
            continue
        held = next((place for place in (folder, *folder.parents) if os.path.lexists(place / '.git')), None)
        if held:
            try:
                git(folder, 'rev-parse', '--show-toplevel')
                found.setdefault(str(worktrees(folder)[0]))
            except (Unreadable, IndexError) as reason:
                found[str(held)] = str(reason)
    return found


def main(folders):
    """Print what each project of these folders shows, or why it cannot be read."""
    shown = {}
    for project, reason in projects(folders).items():
        if reason:
            shown[project] = dict(error=reason)
            continue
        try:
            shown[project] = signs(Path(project), anywhere=True)
        except Unreadable as reason:
            shown[project] = dict(error=str(reason))
    print(json.dumps(shown))


if __name__ == '__main__':
    main(sys.argv[1:])
