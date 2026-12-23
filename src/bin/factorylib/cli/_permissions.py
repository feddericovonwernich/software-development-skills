"""The owner's standing permissions: the ledger and record behind every `permission check` (ADR-045)."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile

from . import _durable
from .. import runtime
from ..core import Failure, component
from ..planning import (
    field, narrowed_record, parse_permission_event, permission_answer, permission_state, permissions_view, read_note,
    record_standing, record_write, source_intake_id, start_answer, without_ticket_grant,
)
from .project import project_dir

RECORD = 'standing-permissions.md'
STANDALONE = 'A standalone run has no coordinator and no standing permissions: the user in its conversation is the owner'


def directory(root, slug, *, create=False):
    """The project's private ledger folder, shared by every worktree of the clone; None outside a Git checkout."""
    base = _durable.store(Path(root), create=create)
    if base is None:
        return None
    return _durable._private(_durable._private(base / 'permissions', create) / component(slug), create)


def ledger(root, slug):
    """Every event of the project's ledger, in order."""
    folder = directory(root, slug)
    if folder is None or not folder.is_dir():
        return []
    names = sorted(name for name in os.listdir(folder) if name.startswith('event-'))
    if names != [event_name(number) for number in range(1, len(names) + 1)]:
        raise Failure('invalid_permissions', 'The permission ledger is damaged; no permission is in force until it is reconciled')
    return [parse_permission_event(_durable._read(folder / name, private=True), number)
            for number, name in enumerate(names, 1)]


def event_name(sequence):
    return f'event-{sequence:06}.json'


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def append(folder, event):
    _durable._publish(folder / event_name(event['sequence']), encode(event))


# The project's record

def record_path(root, slug):
    path = project_dir(root, slug) / RECORD
    if path.is_symlink() or path.exists() and not path.is_file():
        raise Failure('unsafe_path', f'Expected a regular {RECORD}')
    return path


def on_disk(root, slug):
    path = record_path(root, slug)
    return path.read_bytes().decode('utf-8', 'replace') if path.exists() else None


def _at(root, revision, path):
    shown = runtime.git(root, 'show', f'{revision}:{path}', check=False)
    return shown.stdout if shown.returncode == 0 else None


def committed(root, slug):
    return _at(root, 'HEAD', record_path(root, slug).relative_to(root).as_posix())


def published(events):
    """The texts of the record the ledger itself left, which a branch may carry."""
    return [event['record'] for event in events if event.get('record') is not None]


def carries_published(events, text):
    """Whether this version of the record is one the ledger published, or one that only removes names from it."""
    return narrowed_record(permissions_view(text), [permissions_view(row) for row in published(events)])


def carry(root, slug, events):
    """Write and commit the ledger's current record on this planning branch, never over an edit of the owner's."""
    from .recovery import planning_branch
    last = next((event for event in reversed(events) if event.get('record') is not None), None)
    if last is None:
        raise Failure('record_missing', 'The owner has granted nothing for the project; request a form first')
    wanted, path = last['record'], record_path(root, slug)
    branch, relative = planning_branch(root), path.relative_to(root).as_posix()
    revisions = runtime.git(root, 'log', '--format=%H', 'HEAD', '--', relative, check=False).stdout.split()
    held = [_at(root, revision, relative) for revision in revisions]
    expected = {*published(events), *(event['before'] for event in events if event.get('before') is not None)}
    if last['before'] is None and last['kind'] == 'grant':
        expected.add(None)
    if record_write(on_disk(root, slug), wanted, expected, tracked=bool(revisions), held=wanted in held) == 'write':
        _replace(path, wanted)
    if committed(root, slug) != wanted:
        runtime.commit_file(root, relative, f"Record the owner's standing permissions for {slug}")
    return dict(path=str(path), state='committed', branch=branch)


def _replace(path, text):
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.', delete=False) as output:
        output.write(text)
        output.flush()
        os.fsync(output.fileno())
        os.fchmod(output.fileno(), 0o644)
    os.replace(output.name, path)


# The one answer

def answer(root, slug, action, *, ticket=None, run=None):
    """Whether the owner allows this action now, read afresh from the ledger and both copies of the record."""
    root = Path(root)
    events = ledger(root, slug)
    views = [permissions_view(text) for text in ((committed(root, slug), on_disk(root, slug)) if events else
                                                 (None, on_disk(root, slug)))]
    state = permission_state(events)
    found = permission_answer(action, state, *views, ticket=ticket, run=run)
    if action == 'next-ticket' and ticket and found['answer'] == 'allowed':
        grant = state['tickets'].get(ticket, dict(grants={}))['grants'].get(action) or {}
        seen = source_intake(root, slug, ticket)
        project = permission_answer(action, without_ticket_grant(state, ticket, action), *views, ticket=ticket, run=run)
        found = start_answer(found, project, (grant.get('intake') or {}).get('sha256'),
                             dict(seen, on_base=lambda: on_planning_base(root, seen)))
        found['intake'] = {key: seen[key] for key in ('id', 'sha256')}  # The text this answer is about.
    return found


# The intake a ticket is drawn from

def source_intake(root, slug, ticket):
    """The ticket's source intake in this planning checkout: its path, ID, title and the digest of its bytes."""
    from .intake import linked, resolve
    folder = project_dir(root, slug)
    source = linked(folder, resolve(folder, ticket, 'Ticket ID')[2], 'Source intake', '')
    raw = source.read_bytes()
    _, body = read_note(source, raw=raw)
    return dict(path=source, id=source_intake_id(body, source.stem), title=field(body, 'Title'),
                sha256=hashlib.sha256(raw).hexdigest())


def on_planning_base(root, intake):
    """Whether the default branch of the planning repository, read from its remote now, holds this intake as it was read.

    The file is not read again: it can change during the fetch. A remote that cannot be read proves nothing, so it does not.
    """
    relative = intake['path'].relative_to(root).as_posix()
    try:
        base = runtime.fetch_branch(root, runtime.remote_default(root))
        held = runtime.git(root, 'rev-parse', '--verify', '--quiet', f'{base}:{relative}', check=False).stdout.strip()
        return bool(held) and hashlib.sha256(runtime.blob(root, held)).hexdigest() == intake['sha256']
    except Failure:
        return False


def pinned(opened, action):
    """The answer for a pinned delivery: its project's and its own ticket's, in its factory run."""
    if not opened['factory_run']:
        found = permission_answer(action, permission_state([]), None, None)
        return found if found['answer'] == 'owner' else dict(found, reason=STANDALONE, next='Ask the user of this conversation')
    return answer(opened['planning_root'], project_of(opened), action, ticket=opened['ticket'], run=opened['run'])


def project_of(opened):
    from .ticket import planning_requirements
    planning = planning_requirements(opened)
    if planning is None:
        raise Failure('invalid_ticket', 'The planning checkout has no note for this ticket')
    return Path(planning['path']).parent.parent.name


FENCE_WAIT = 20  # Seconds. Another command's push can hold the ledger for long, and a launch waits a minute at most.


@contextmanager
def fence(root, slug, ask):
    """Hold the ledger during one effect, after asking again: a withdrawal counts before the effect or waits for it."""
    from .round import locked
    folder = directory(Path(root), slug)
    if folder is None or not folder.is_dir():
        yield require(ask())  # Nothing was ever granted here, so this refuses.
        return
    with locked(folder, wait=FENCE_WAIT):
        yield require(ask())


def require(found):
    """Refuse an action the owner has not allowed, saying who can and how."""
    if found['answer'] != 'allowed':
        raise Failure('permission_required', f"{found['action']}: {found['reason']}. {found['next']}", {'permission': found})
    return found


def standing(root, slug):
    """How the project's record stands, for the coordinator's start."""
    events = ledger(root, slug)
    views = [permissions_view(text) for text in (committed(root, slug), on_disk(root, slug))]
    state, following = record_standing(permission_state(events), *views)
    return dict(state=state, next=following)


def projects(root):
    """Every project of the vault with how its permissions stand; one that cannot be read says why."""
    found = {}
    for note in sorted((Path(root) / 'obsidian-vault/tickets-system').glob('*/project.md')):
        slug = note.parent.name
        try:
            found[slug] = standing(root, slug)
        except (Failure, OSError) as exc:
            found[slug] = dict(state='unreadable', next=str(exc))
    return found
