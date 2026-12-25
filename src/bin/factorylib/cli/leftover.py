"""What the checked reviews of a ticket leave behind, the text of its issue, and the end of each item (ADR-051)."""
import os
from pathlib import Path

from . import _checked, _durable, _ledger
from .. import runtime
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import FACTORY_ORCHESTRATOR, WORKER
from ..delivery.gate import open_items, unruled_findings
from ..delivery.ticket import (
    check_debt_ticket, check_issue, find_leftover, leftover_end, leftover_goes, leftover_marker, leftover_text, leftovers,
    owner_decides, parse_leftover_end, read_brief, require_end, require_ends, require_finished, require_issue_chosen, require_publishable, require_ruled,
    with_owner,
)
from .round import locked, validate_history


def _folder(opened, *, create=False):
    return _durable._private(Path(opened['delivery_root']) / 'leftovers', create)


def _ends(opened):
    return _ledger.events(_folder(opened), parse_leftover_end, Failure(
        'invalid_leftovers', 'The ledger of leftovers is damaged; reconcile it before the ticket or its run ends'))


def _rows(opened, brief, reports=None):
    rows = _checked.history(opened, brief, reports=reports)[0]
    return rows if any(row['checked'] for row in rows) else []


def _found(opened, brief, rows=None):
    rows = _rows(opened, brief) if rows is None else rows
    return leftovers(open_items(rows), _ends(opened), _checked.answers(opened))


def require_closable(opened, brief, reports=None):
    """Refuse a closure over anything a checked review left open. A ticket without such a review closes as before."""
    rows = _rows(opened, brief, reports)
    if rows:
        require_ruled(open_items(rows), unruled_findings(rows))
        require_ends(_found(opened, brief, rows))


def owner_subject(opened, brief, identity, goes):
    """What the owner is asked about where a leftover goes: (the subject, its decision)."""
    entry = find_leftover(_found(opened, brief), identity)
    return leftover_goes(entry, goes), (entry['gate'], entry['scope'])


def require_run_finished(factory_run):
    """Refuse to end a factory run while a leftover of one of its tickets waits for the owner."""
    waiting = {}
    for record in sorted(Path(factory_run).parent.glob('*/delivery.json')):
        opened = layout('open', str(record))
        if _folder(opened).is_dir():
            waiting[opened['ticket']] = [entry['item']['id'] for entry in with_owner(_found(opened, _brief(opened)))]
    require_finished(waiting)


def _brief(opened):
    brief, _ = read_brief(Path(opened['ticket_run']))
    validate_history(brief)
    return brief


def _text(opened, brief, entry):
    from .handoff import retained_inputs
    root = Path(opened['delivery_root'])
    fields = _checked.ledger(entry['round'], root, opened)
    verdicts = {verdict['sha256']: verdict for row in _rows(opened, brief) for verdict in row['verdicts']}
    sources = []
    for ref in entry['item']['from']:
        digest, _, identity = ref.partition(':')
        sources += [found for found in verdicts.get(digest, {}).get('findings', []) if found['id'] == identity]
    inputs = retained_inputs(fields, root)['inputs']
    roots = [opened[name] for name in ('delivery_root', 'worktree', 'planning_root')]
    return leftover_text(entry, opened['ticket'], inputs, sources, roots, str(Path.home()))


def _open(args):
    opened = layout('open', str(Path(args.record).absolute()))
    return opened, _brief(opened)


def _view(record, entry):
    item, end = entry['item'], entry['end']
    if end and end['kind'] != 'owner':
        following = None
    elif owner_decides(item) and entry['goes'] is None:
        following = f"review answer-request {record} --leftover {item['id']} --goes issue|PLACE"
    else:
        following = (f"leftover find {record} {item['id']}; if there is none, leftover text and the owner's word; then "
                     f"leftover end {record} {item['id']} --issue URL")
    return dict(id=item['id'], state=item['state'], title=item['title'], data_risk=item['data_risk'], ruling=entry['ruling'],
                decision=f"{entry['gate']}/{entry['scope']}", end=end, goes=entry['goes'], filed_before=entry['filed_before'],
                next=following)


def view(args):
    opened, brief = _open(args)
    return dict(leftovers=[_view(opened['record'], entry) for entry in _found(opened, brief)])


def text(args):
    opened, brief = _open(args)
    entry = find_leftover(_found(opened, brief), args.item)
    require_issue_chosen(entry)
    title, body = _text(opened, brief, entry)
    require_publishable(title, body)
    return result(dict(title=title, body=body), judgment_required=(
        "Publish it only with the owner's word, and read it first: it must hold no private detail.",))


def _repository(opened):
    """The GitHub repository that takes this project's issues, or None when the checkout's origin names none."""
    root = Path(opened['worktree'])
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
    return where if where['issues'] else None


def find(args):
    """Look for an item's issue before one is created: the answer to an earlier creation can have been lost."""
    opened, brief = _open(args)
    entry = find_leftover(_found(opened, brief), args.item)
    where = _repository(opened)
    if where is None:
        return dict(repository=None, issue=None, next='There is no GitHub repository with issues: file a Tech Debt ticket')
    marker = leftover_marker(opened['ticket'], entry['item']['id'])
    found, complete = runtime.issue_holding(Path(opened['worktree']), where, marker)
    if found:
        following = 'Record it with leftover end --issue'
    elif complete:
        following = 'None yet: create it with the text of leftover text'
    else:
        following = (f'Not known: the search stopped before the older issues. Search {where["name"]} on GitHub for {marker} '
                     'before you create one')
    return dict(repository=where['name'], issue=found and found['url'], state=found and found['state'], complete=complete,
                next=following)


def _require_recorder(opened, brief):
    """The ticket's active owner records an end, and its coordinator does, also once that owner is closed."""
    from .run import _brief_owner
    from .schedule import require_owner
    role = os.environ.get('SOFTWARE_FACTORY_COMPONENT')
    if role == WORKER:
        raise Failure('dispatch_identity', 'A worker records no end of a leftover')
    if role != FACTORY_ORCHESTRATOR:
        _brief_owner(opened, brief)
    elif str(require_owner(Path(opened['planning_root']))) != opened['factory_run']:
        raise Failure('schedule_owner', 'This ticket belongs to another factory run')


def _issue(opened, url, marker):
    where = _repository(opened)
    if where is None:
        raise Failure('leftover_issue', "This checkout's origin names no GitHub repository with issues")
    prefix = f"https://{where['host']}/{where['name']}/issues/"
    number = url[len(prefix):] if url.lower().startswith(prefix.lower()) else ''
    if not (number.isascii() and number.isdigit()):
        raise Failure('leftover_issue', f"Give the URL of an issue of {where['name']}")
    found = runtime.issue_facts(Path(opened['worktree']), where, int(number))
    check_issue(found, url, marker)
    return found['url']


def _debt(opened, identifier, marker):
    from ._permissions import project_of
    from .intake import resolve
    from .project import project_dir
    if _repository(opened) is not None:
        raise Failure('leftover_ticket', 'This project has a GitHub repository: file an issue there')
    folder = project_dir(Path(opened['planning_root']), project_of(opened))
    check_debt_ticket(resolve(folder, component(identifier), 'Ticket ID')[2], identifier, marker)
    return identifier


def end(args):
    opened, brief = _open(args)
    root = Path(opened['delivery_root'])
    with locked(Path(opened['record']).parent), locked(root):
        _require_recorder(opened, brief)
        entry = find_leftover(_found(opened, brief), args.item)
        kind = 'issue' if args.issue else 'ticket' if args.ticket else 'owner'
        if kind == 'owner' and entry['end']:
            return _view(opened['record'], entry)
        require_end(entry, kind)
        marker = leftover_marker(opened['ticket'], entry['item']['id'])
        if kind == 'owner':
            at = '\n\n'.join(_text(opened, brief, entry))  # The text is kept with the question.
        else:
            at = _issue(opened, args.issue, marker) if args.issue else _debt(opened, args.ticket, marker)
        _ledger.append(_folder(opened, create=True), leftover_end(entry, kind, at, len(_ends(opened)) + 1))
        return _view(opened['record'], find_leftover(_found(opened, brief), args.item))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('list', help='what the checked reviews of a ticket leave behind, and the end of each')
    action.add_argument('record', type=Path)
    action.set_defaults(handler=view)
    for name, handler, about in (('text', text, "the title and body of an item's issue"),
                                 ('find', find, 'the issue that already holds an item, if there is one'),
                                 ('end', end, 'record where an item went, or that it waits for the owner')):
        action = actions.add_parser(name, help=about)
        action.add_argument('record', type=Path)
        action.add_argument('item')
        if name == 'end':
            where = action.add_mutually_exclusive_group(required=True)
            where.add_argument('--issue', metavar='URL')
            where.add_argument('--ticket', metavar='ID', help='a Tech Debt ticket, where there is no GitHub repository')
            where.add_argument('--with-owner', action='store_true')
        action.set_defaults(handler=handler)
