"""The owner's standing permissions: the ledger and record behind every `permission check` (ADR-045)."""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile

from . import _confirmations, _ledger
from .. import runtime
from .._layout import layout
from ..core import Failure
from ..planning import (
    FILE_ISSUES, file_answer, given_by, narrowed_record, parse_permission_event, permission_answer, permission_state, permissions_view,
    pinned_project, record_standing, record_write, start_answer, without_ticket_grant,
)
from ..delivery.ticket import filing_where, read_brief
from .project import project_dir

RECORD = 'standing-permissions.md'
STANDALONE = 'A standalone run has no coordinator and no standing permissions: the user in its conversation is the owner'


def directory(root, slug, *, create=False):
    """The project's private ledger folder, shared by every worktree of the clone; None outside a Git checkout."""
    return _ledger.folder(root, 'permissions', slug, create=create)


def ledger(root, slug):
    """Every event of the project's ledger, in order."""
    return _ledger.events(directory(root, slug), parse_permission_event, Failure(
        'invalid_permissions', 'The permission ledger is damaged; no permission is in force until it is reconciled'))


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

def issues_at(root):
    """The GitHub repository that takes the issues of this checkout, or None when its origin names none with issues."""
    try:
        host, _ = runtime.origin(root)
    except Failure:
        return None
    try:
        where = runtime.github_repository(root)
    except Failure:
        if host == 'github.com':
            raise  # An answer that did not come is not the absence of a repository.
        return None
    return dict(where, **filing_where(where)) if where['issues'] else None


def delivery_record(root, run, ticket):
    """Where the delivery of a ticket in this factory run has its record, once there is one."""
    record = Path(root) / '.sdlc/orchestrations' / run / 'factory' / ticket / 'delivery.json' if run and ticket else None
    return record if record and record.is_file() else None


def filing_checkout(root, run, ticket):
    """The checkout whose repository takes a ticket's issues: its delivery's, or the planning one while there is none."""
    record = delivery_record(root, run, ticket)
    return Path(layout('open', str(record))['worktree'] if record else root)


def answer(root, slug, action, *, ticket=None, run=None):
    """Whether the owner allows this action now, read afresh from the ledger and both copies of the record."""
    root = Path(root)
    events = ledger(root, slug)
    views = [permissions_view(text) for text in ((committed(root, slug), on_disk(root, slug)) if events else
                                                 (None, on_disk(root, slug)))]
    state = permission_state(events)
    found = permission_answer(action, state, *views, ticket=ticket, run=run)
    if found['answer'] != 'allowed' or action != FILE_ISSUES and not (action == 'next-ticket' and ticket):
        return found
    grant = state['tickets'].get(ticket, dict(grants={}))['grants'].get(action) or {}
    project = permission_answer(action, without_ticket_grant(state, ticket, action), *views, ticket=ticket, run=run)
    if action == FILE_ISSUES:
        where = issues_at(filing_checkout(root, run, ticket))
        found = file_answer(found, project, grant.get('repository'), state['project'].get('repository'), where)
    else:
        seen = _confirmations.source(root, slug, ticket)
        found = start_answer(found, project, grant.get('intake'), seen, _confirmations.answer(root, slug, seen))
        found['intake'] = {key: seen[key] for key in ('id', 'text_sha256')}  # The text this answer is about.
    return found


def on_planning_base(root, intake):
    """Whether the default branch of the planning repository, read from its remote now, holds this same text of an intake.

    A remote that cannot be read proves nothing, so it does not.
    """
    relative = intake['path'].relative_to(root).as_posix()
    try:
        base = runtime.fetch_branch(root, runtime.remote_default(root))
        held = runtime.git(root, 'rev-parse', '--verify', '--quiet', f'{base}:{relative}', check=False).stdout.strip()
        return bool(held) and _confirmations.seen(intake['path'], runtime.blob(root, held))['text'] == intake['text']
    except Failure:
        return False


def pinned(opened, action):
    """The answer for a pinned delivery: its project's and its own ticket's, in its factory run."""
    if not opened['factory_run']:
        found = permission_answer(action, permission_state([]), None, None)
        return found if found['answer'] == 'owner' else dict(found, reason=STANDALONE, next='Ask the user of this conversation')
    slug = project_of(opened)
    found = answer(opened['planning_root'], slug, action, ticket=opened['ticket'], run=opened['run'])
    if given_by(found.get('approval')):  # A delegate answers for one project: the one that gave this has to be the delivery's.
        _require_pinned(opened, slug)
    return found


def project_of(opened):
    from .ticket import planning_requirements
    planning = planning_requirements(opened)
    if planning is None:
        raise Failure('invalid_ticket', 'The planning checkout has no note for this ticket')
    return _slug(planning)


def _slug(planning):
    return Path(planning['path']).parent.parent.name


def _require_pinned(opened, slug):
    path = Path(opened['ticket_run'])
    planning = read_brief(path)[0].get('planning') if path.is_file() else None
    return pinned_project(planning and _slug(planning), slug)


def delivery_project(opened):
    """The project that a delivery was pinned to, refused when its ticket's note is in another one now."""
    return _require_pinned(opened, project_of(opened))


@contextmanager
def fence(root, slug, ask):
    """Hold the project's ledgers during one effect, after asking again: a withdrawal counts before the effect or waits for it."""
    with _ledger.held(root, slug, wait=_ledger.WAIT):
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
