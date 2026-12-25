"""Record a decision the factory takes with the owner's standing permission, each in an ADR its reviewers judge (ADR-045)."""
from contextlib import nullcontext
import hashlib
from pathlib import Path

from . import _permissions
from .._layout import layout
from ..core import Failure
from ..delivery.ticket import (
    decision_view, in_force, read_brief, recorded, require_closable_decisions, require_complete_adr, require_no_handoff,
    require_pinned_intake, withdrawn,
)
from ..planning import adr_gaps, read_note
from .round import locked, replace, validate_history


def adr_bytes(root, adr):
    """An ADR's bytes in the checkout, or None. A symlink is not the document."""
    path = Path(root) / adr
    if path.resolve() != Path(root).resolve() / adr or not path.is_file():
        return None
    return path.read_bytes()


def view(opened, brief):
    """The decisions in force with the digest of each ADR as the checkout has it."""
    entries = in_force(brief.get('decisions', []))
    raw = {entry['adr']: adr_bytes(opened['worktree'], entry['adr']) for entry in entries}
    return decision_view(entries, {adr: text and hashlib.sha256(text).hexdigest() for adr, text in raw.items()})


def gaps(opened, view):
    """What the ADR of each decision lacks, by its path."""
    texts = {entry['adr']: adr_bytes(opened['worktree'], entry['adr']) for entry in view}
    return {adr: adr_gaps(read_note(Path(adr), raw=raw)[1] if raw.startswith(b'---\n') else raw.decode('utf-8', 'replace'))
            for adr, raw in texts.items() if raw is not None}


def require_complete(opened, view):
    found = gaps(opened, view)
    for entry in view:
        require_complete_adr(entry, found.get(entry['adr']))


def closed_over(opened, brief, *, last, inputs, delivered):
    """The decisions a closure binds, refused unless its last review judged them. delivered(adr) is an ADR's digest."""
    found = view(opened, brief)
    require_closable_decisions(
        brief.get('decisions', []), found, reviewed_at=brief['rounds'].index(last), bound=bound_digests(inputs),
        delivered={entry['adr']: delivered(entry['adr']) for entry in found}, gaps=gaps(opened, found))
    return found


def bound_digests(inputs, *names):
    return {item['sha256'] for name in names or ('requirements', 'artifact') for item in inputs[name]}


def _change(args, change, fence=lambda opened: nullcontext()):
    from .artifact import owner_reports
    from .run import _brief_owner
    opened = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
    path = Path(opened['ticket_run'])
    if not opened['factory_run']:
        raise Failure('permission_required', f"{_permissions.STANDALONE}: ask them for the decision")
    with locked(Path(opened['record']).parent), locked(path.parent):
        brief, body = read_brief(path)
        validate_history(brief)
        owner = _brief_owner(opened, brief)['owner']
        require_no_handoff(*owner_reports(opened, brief), 'decision')
        with fence(opened) as allowed:
            brief['decisions'] = change(opened, brief.get('decisions', []), owner, len(brief['rounds']), allowed)
            replace(path, brief, body)
        return dict(decisions=view(opened, brief))


def record(args):
    def fence(opened):
        require_pinned_intake(read_brief(Path(opened['ticket_run']))[0], 'record a decision')
        return _permissions.fence(opened['planning_root'], _permissions.project_of(opened),
                                  lambda: _permissions.pinned(opened, 'decide'))

    def change(opened, decisions, owner, rounds, allowed):
        found = recorded(decisions, args.question, args.adr, owner, rounds, replaces=args.replaces, approval=allowed.get('approval'))
        if adr_bytes(opened['worktree'], found[-1]['adr']) is None:
            raise Failure('decision_adr_missing', 'Write the ADR in the ticket checkout first')
        require_complete(opened, found[-1:])
        return found
    return _change(args, change, fence)


def withdraw(args):
    return _change(args, lambda opened, decisions, owner, rounds, _: withdrawn(decisions, args.number, args.reason, owner, rounds))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('record', help='record a decision taken with the owner\'s permission `decide`')
    action.add_argument('record')
    action.add_argument('--question', required=True)
    action.add_argument('--adr', required=True, metavar='PATH', help="the ADR's path in the ticket checkout")
    action.add_argument('--replaces', type=int, metavar='N')
    action.set_defaults(handler=record)
    action = actions.add_parser('withdraw', help='drop a decision that no longer applies')
    action.add_argument('record')
    action.add_argument('number', type=int)
    action.add_argument('--reason', required=True)
    action.set_defaults(handler=withdraw)
