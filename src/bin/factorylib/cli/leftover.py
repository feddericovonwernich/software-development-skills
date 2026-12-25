"""What the checked reviews of a ticket leave behind, the text of its issue, and the end of each item (ADR-051, ADR-052)."""
import os
from pathlib import Path

from . import _checked, _delegations, _durable, _last_look, _ledger
from .. import runtime
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import FACTORY_ORCHESTRATOR, WORKER, owner_decides
from ..delivery.gate import open_items, unruled_findings
from ..delivery.ticket import (
    check_debt_ticket, check_issue, delivery_marker, find_leftover, leftover_end, leftover_goes, leftover_text, leftovers, look_pin,
    owner_answers, parse_leftover_end, read_brief, require_answered, require_by_hand, require_end, require_ends,
    require_finished, require_issue_chosen,
    require_looked, require_other_ticket, require_publishable, require_ruled, unfinished, with_owner,
)
from ._permissions import issues_at
from .round import locked, validate_history


def _folder(opened, *, create=False):
    return _durable._private(Path(opened['delivery_root']) / 'leftovers', create)


def ends(opened):
    return _ledger.events(_folder(opened), parse_leftover_end, Failure(
        'invalid_leftovers', 'The ledger of leftovers is damaged; reconcile it before the ticket or its run ends'))


def found_now(opened, brief, rows=None, current=None, *, asking=None):
    """Every leftover with its end, as the last look that counts now left it, or the reviews when none does. asking: an item
    whose answers so far do not count."""
    rows = _last_look.checked_rows(opened, brief) if rows is None else rows
    look = _last_look.counting(opened, brief, rows, current)
    return leftovers(open_items(rows, look), ends(opened),
                     [row for row in _checked.answers(opened) if row['kind'] != 'leftover' or row['item'] != asking])


def require_closable(opened, brief, current, reports=None):
    """Refuse a closure over anything a checked review left open, and return the last look it must bind, or None. A ticket
    without such a review closes as before. current: the approvals closure binds."""
    rows = _last_look.checked_rows(opened, brief, reports)
    if not rows:
        return None
    items = open_items(rows)
    require_ruled(items, unruled_findings(rows))
    if not items or not _last_look.wanted(opened, brief):
        require_ends(found_now(opened, brief, rows, current))
        return None
    look = _last_look.counting(opened, brief, rows, current)
    require_looked(look)
    require_answered(found_now(opened, brief, rows, current))
    return _last_look.binding(look)


def owner_subject(opened, brief, identity, goes):
    """What the owner is asked about where a leftover goes: (the subject, its decision)."""
    entry = find_leftover(found_now(opened, brief, asking=identity), identity)
    subject = leftover_goes(entry, goes)
    if entry.get('look'):
        from ._filing import answer_binding
        subject.update(answer_binding(opened, brief, entry, subject['goes']))
    return subject, (entry['gate'], entry['scope'])


def titles_to_file(opened):
    """The titles that file-issues would allow for this ticket now."""
    from ._filing import titles
    return titles(opened, _brief(opened))


def require_run_finished(factory_run):
    """Refuse to end a factory run while a leftover of one of its tickets has no end. A ticket that is not closed has none yet."""
    from .objective import is_closed
    waiting = {}
    for record in sorted(Path(factory_run).parent.glob('*/delivery.json')):
        opened = layout('open', str(record))
        if not Path(opened['ticket_run']).is_file():
            continue
        brief = _brief(opened)
        if _last_look.wanted(opened, brief) and is_closed(opened, brief):
            left = unfinished(found_now(opened, brief))
        else:
            left = with_owner(found_now(opened, brief)) if _folder(opened).is_dir() else []
        waiting[opened['ticket']] = [entry['item']['id'] for entry in left]
    require_finished(waiting)


def _brief(opened):
    brief, _ = read_brief(Path(opened['ticket_run']))
    validate_history(brief)
    return brief


def _text(opened, brief, entry):
    from .handoff import retained_inputs
    root = Path(opened['delivery_root'])
    fields = _checked.ledger(entry['round'], root, opened)
    sources = _last_look.findings(_last_look.checked_rows(opened, brief), entry['item'])
    inputs = retained_inputs(fields, root)['inputs']
    return leftover_text(entry, marker_of(opened, brief)(entry['item']['id']), inputs, sources, *machine(opened))


def marker_of(opened, brief):
    return delivery_marker(opened, look_pin(brief))


def machine(opened):
    """What may not be read in a public text as it is: the folders of this delivery, and the user's home."""
    return [opened[name] for name in ('delivery_root', 'worktree', 'planning_root')], str(Path.home())


def _open(args):
    opened = layout('open', str(Path(args.record).absolute()))
    return opened, _brief(opened)


def _next_filed(record, item, goes):
    if goes == 'fix':
        return (f"before the ticket is closed, correct it in the decision that owns the work; after it, a corrective ticket with this marker: leftover end "
                f"{record} {item['id']} --ticket ID")
    if owner_decides(item) and goes is None:
        return f"review answer-request {record} --leftover {item['id']} --goes {owner_answers(item)}"
    return f'leftover file {record} --check, once the pull request is merged'


def _view(opened, brief, entry):
    """An item, its end and its next step."""
    record, item, end = opened['record'], entry['item'], entry['end']
    if end and end['kind'] != 'owner':
        following = None
    elif entry.get('look'):
        following = _next_filed(record, item, entry['goes'])
    elif _last_look.wanted(opened, brief):
        following = f'leftover look {record}, once every gate is approved'
    elif owner_decides(item) and entry['goes'] is None:
        following = f"review answer-request {record} --leftover {item['id']} --goes issue|PLACE"
    else:
        following = (f"leftover find {record} {item['id']}; if there is none, leftover text and the owner's word; then "
                     f"leftover end {record} {item['id']} --issue URL")
    return dict(id=item['id'], state=item['state'], title=item['title'], data_risk=item['data_risk'],
                serious=item.get('serious', False), ruling=entry['ruling'],
                decision=f"{entry['gate']}/{entry['scope']}", end=end, goes=entry['goes'], filed_before=entry['filed_before'],
                marker=marker_of(opened, brief)(item['id']), next=following, **_delegations.credited((entry['answer'] or {}).get('approval') or {}))


def views(opened, brief):
    return [_view(opened, brief, entry) for entry in found_now(opened, brief)]


def view(args):
    opened, brief = _open(args)
    return dict(leftovers=views(opened, brief))


def _by_hand(opened, brief, identity, kind='issue'):
    """A leftover that somebody files by hand. For a delivery with a last look the factory files the issues itself."""
    entry = find_leftover(found_now(opened, brief), identity)
    if _last_look.wanted(opened, brief):
        require_by_hand(entry, kind, bool(_last_look.closed_on(opened, brief)), _view(opened, brief, entry)['next'])
    return entry


def text(args):
    opened, brief = _open(args)
    entry = _by_hand(opened, brief, args.item)
    require_issue_chosen(entry)
    title, body = _text(opened, brief, entry)
    require_publishable(title, body)
    return result(dict(title=title, body=body), judgment_required=(
        "Publish it only with the owner's word, and read it first: it must hold no private detail.",))


def find(args):
    """Look for an item's issue before one is created: the answer to an earlier creation can have been lost."""
    opened, brief = _open(args)
    entry = _by_hand(opened, brief, args.item)
    where = issues_at(Path(opened['worktree']))
    if where is None:
        return dict(repository=None, issue=None, next='There is no GitHub repository with issues: file a Tech Debt ticket')
    marker = marker_of(opened, brief)(entry['item']['id'])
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


def require_recorder(opened, brief):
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


def issue_at(opened, url):
    """The issue of this repository that a URL names, as GitHub has it now."""
    where = issues_at(Path(opened['worktree']))
    if where is None:
        raise Failure('leftover_issue', "This checkout's origin names no GitHub repository with issues")
    prefix = f"https://{where['host']}/{where['name']}/issues/"
    number = url[len(prefix):] if url.lower().startswith(prefix.lower()) else ''
    if not (number.isascii() and number.isdigit()):
        raise Failure('leftover_issue', f"Give the URL of an issue of {where['name']}")
    return runtime.issue_facts(Path(opened['worktree']), where, int(number))


def _issue(opened, url, marker):
    found = issue_at(opened, url)
    check_issue(found, url, marker)
    return found['url']


def _ticket(opened, identifier, marker, *, corrective):
    from ._permissions import project_of
    from .intake import resolve
    from .project import project_dir
    if not corrective and issues_at(Path(opened['worktree'])) is not None:
        raise Failure('leftover_ticket', 'This project has a GitHub repository: file an issue there')
    folder = project_dir(Path(opened['planning_root']), project_of(opened))
    _, fields, body = resolve(folder, component(identifier), 'Ticket ID')
    require_other_ticket(identifier, fields.get('status'), opened['ticket'])
    check_debt_ticket(body, identifier, marker, corrective=corrective)
    return identifier


def record_end(opened, entry, kind, at):
    _ledger.append(_folder(opened, create=True), leftover_end(entry, kind, at, len(ends(opened)) + 1))


def end(args):
    opened, brief = _open(args)
    root = Path(opened['delivery_root'])
    with locked(Path(opened['record']).parent), locked(root):
        require_recorder(opened, brief)
        kind = 'issue' if args.issue else 'ticket' if args.ticket else 'owner'
        entry = _by_hand(opened, brief, args.item, kind)
        if kind == 'owner' and entry['end']:
            return _view(opened, brief, entry)
        require_end(entry, kind)
        marker = marker_of(opened, brief)(entry['item']['id'])
        if kind == 'owner':
            at = '\n\n'.join(_text(opened, brief, entry))  # The text is kept with the question.
        else:
            at = _issue(opened, args.issue, marker) if args.issue else _ticket(opened, args.ticket, marker,
                                                                               corrective=entry['goes'] == 'fix')
        record_end(opened, entry, kind, at)
        return next(shown for shown in views(opened, brief) if shown['id'] == args.item)


def look(args):
    return _last_look.open_round(args)


def register(parser):
    from ._filing import file
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('look', help='open the last look at what the reviews left open, once every gate is approved')
    action.add_argument('record', type=Path)
    action.set_defaults(handler=look)
    action = actions.add_parser('file', help='file what a closed ticket leaves behind as issues of its repository')
    action.add_argument('record', type=Path)
    stage = action.add_mutually_exclusive_group(required=True)
    stage.add_argument('--check', action='store_true', help='print the exact texts, what each waits for, and their digest')
    stage.add_argument('--read', metavar='DIGEST', help='file the texts you read, by the digest that --check printed')
    action.add_argument('--unmerged', action='store_true', help='the run ends before the change is merged; the texts say so')
    action.add_argument('--send-again', action='store_true', help="you looked at the repository's newest issues, and the one whose answer "
                                                                 'was lost is not there')
    action.set_defaults(handler=file)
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
            where.add_argument('--ticket', metavar='ID', help='a Tech Debt ticket, where there is no GitHub repository; or the '
                                                             'corrective ticket of an item the owner wants fixed')
            where.add_argument('--with-owner', action='store_true')
        action.set_defaults(handler=handler)
