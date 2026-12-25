"""What the owner allows the factory without asking: grant by native form, withdraw, record and check (ADR-045)."""
import hashlib
from html import escape
from pathlib import Path
import secrets

from . import _approval, _confirmations, _delegations, _durable, _ledger, _permissions, _runtime
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import TICKET_ORCHESTRATOR, WORKER
from ..delivery.ticket import filing_where
from ..planning import (
    APPROVE_PERMISSIONS, FILE_ISSUES, PERMISSIONS_FIELD, applied_grant, delegable_grant, form_facts, grant_event, kept_permissions, merge_checks,
    parse_permission_request, permission_names, permission_state, issue_repository, permissions_record, permissions_view,
    require_fresh_request, with_delegate, withdrawal_event,
)
from .intake import resolve
from .project import project_dir
from .recovery import planning_branch
from .round import locked
from .schedule import _ownership


def _form(state, data, key):
    facts = ''.join(f'<p>{escape(heading)}:</p><ul>{"".join(f"<li>{escape(line)}</li>" for line in lines)}</ul>'
                    for heading, lines in form_facts(state, data))
    record = '' if data['tickets'] else (f"<p>The factory writes this in {_permissions.RECORD} of the project and commits that "
                                         f"file on the branch {escape(data['branch'])}.</p>")
    offered = data.get('delegate')
    form = (f"<form><p>Permission request {key}</p><p>{data['slug']} / what this factory may do without asking you</p>"
            f"{facts}{record}<p>Always {'with the owner' if offered else 'yours'}: new accounts, keys or tokens; live or external services not approved yet; deleting "
            'what cannot be recovered; weakening a guard, a review or a gate; an administrator bypass or a change to branch '
            'protection. You can withdraw any of this at any time.</p>'
            '<fieldset><legend>Allow this?</legend>'
            f'<label><input type="radio" name="{PERMISSIONS_FIELD}" value="deny" checked>Keep asking me</label>'
            f'<label><input type="radio" name="{PERMISSIONS_FIELD}" value="approve">{APPROVE_PERMISSIONS}</label></fieldset></form>')
    return with_delegate(form, offered, field=PERMISSIONS_FIELD, label=APPROVE_PERMISSIONS)


def _filing(root, owner, tickets, names):
    """Where file-issues would file, and the titles the owner sees for a ticket that is closed."""
    if FILE_ISSUES not in names:
        return {}
    from .leftover import titles_to_file
    places, titles = [], []
    for ticket in tickets or [None]:
        record = _permissions.delivery_record(root, owner['run'], ticket)
        places.append(_permissions.issues_at(_permissions.filing_checkout(root, owner['run'], ticket)))
        titles += titles_to_file(layout('open', str(record))) if record else []
    if any(filing_where(place) != filing_where(places[0]) for place in places):
        raise Failure('invalid_permissions', 'These tickets file their issues in different repositories: ask for each alone')
    return dict(repository=issue_repository(names, filing_where(places[0])), titles=titles)


def _observed(root, slug, owner, events, tickets, names):
    """What a request binds, and must still hold when the owner's answer is applied."""
    views = [permissions_view(text) for text in (_permissions.committed(root, slug), _permissions.on_disk(root, slug))]
    return dict(slug=slug, run=owner['run'], ledger=len(events), before=None if tickets else _permissions.on_disk(root, slug),
                views=views if tickets else None,
                # Only where the form shows it: one that grants the start itself does not rest on an earlier grant.
                launch=[ticket for ticket in tickets if 'next-ticket' not in names and _permissions.answer(
                    root, slug, 'next-ticket', ticket=ticket, run=owner['run'])['answer'] == 'allowed'],
                **_filing(root, owner, tickets, names),
                branch=None if tickets else planning_branch(root),
                session=str(_approval.session(_runtime.snapshot(), owner, Path(root))))


def _intakes(root, slug, tickets):
    found = {ticket: _confirmations.source(root, slug, ticket) for ticket in tickets}
    return {ticket: {key: intake[key] for key in ('id', 'title')} for ticket, intake in found.items()}


def request(args):
    folder = project_dir(args.root, args.slug)
    tickets = [component(ticket) for ticket in args.ticket]
    if len(set(tickets)) != len(tickets):
        raise Failure('invalid_permissions', 'Name each ticket once')
    for ticket in tickets:
        resolve(folder, ticket, 'Ticket ID')
    names = permission_names(args.grant)
    # The owner sees which intake each ticket starts from: the grant holds for that one only.
    intakes = _intakes(args.root, args.slug, tickets) if 'next-ticket' in names else {}
    checks = merge_checks(names, args.check)
    with _ownership(args.root) as (owner, _, _):
        ledger = _permissions.directory(args.root, args.slug, create=True)
        with locked(ledger):
            events = _permissions.ledger(args.root, args.slug)
            data = _observed(args.root, args.slug, owner, events, tickets, names)
            data.update(tickets=tickets, permissions=names, checks=checks, intakes=intakes, nonce=secrets.token_hex(16),
                        offset=Path(data['session']).stat().st_size)
            offered, alone = _delegations.offering(args.root, lambda: args.slug, lambda: delegable_grant(events, data))
            data.update(offered)
            raw = _ledger.encode(data)
            key = hashlib.sha256(raw).hexdigest()
            _durable._publish(_durable._private(ledger / 'requests', True) / f'{key}.json', raw)
            return dict(request=key, form=_form(permission_state(events), data, key), **alone)


def _requested(root, slug, key):
    ledger = _permissions.directory(root, slug)
    path = ledger / 'requests' / f'{component(key)}.json' if ledger else None
    if path is None or not path.is_file():
        raise Failure('permission_request', 'Use the request that `factory permission request` returned for this project')
    raw = _durable._read(path, private=True)
    if hashlib.sha256(raw).hexdigest() != key:
        raise Failure('permission_request', 'The permission request changed')
    return ledger, parse_permission_request(raw)


def form(args):
    """The exact form of a request, for a customer channel that admits only the factory's own forms."""
    _, data = _requested(args.root, args.slug, args.request)
    events = _permissions.ledger(args.root, args.slug)[:data['ledger']]
    return dict(form=_form(permission_state(events), data, args.request))


def apply(args):
    ledger, data = _requested(args.root, args.slug, args.request)
    with _ownership(args.root) as (owner, _, _), locked(ledger):
        events = _permissions.ledger(args.root, args.slug)
        event = applied_grant(events, args.request)
        if event is None:
            observed = _observed(args.root, args.slug, owner, events, data['tickets'], data['permissions'])
            require_fresh_request(data, dict(observed, intakes=_intakes(args.root, args.slug, data['intakes'])))
            approval = _approval.verify(Path(data['session']), _form(permission_state(events), data, args.request),
                                        data['offset'], field=PERMISSIONS_FIELD, label=APPROVE_PERMISSIONS,
                                        offered=data.get('delegate'), standing=lambda: _delegations.events(args.root, args.slug))
            text = None if data['tickets'] else permissions_record(data['permissions'], data['checks'], args.request)
            event = grant_event(dict(data, record=text), len(events) + 1, args.request, approval)
            _ledger.append(ledger, event)
            events.append(event)
        report = dict(sequence=event['sequence'], tickets=event['tickets'], permissions=event['permissions'],
                      checks=event['checks'], **_delegations.credited(event['approval']))
        if not event['tickets']:
            if any(later['kind'] != 'declined' and not later['tickets'] for later in events[event['sequence']:]):
                raise Failure('permission_stale', 'A later choice of the owner replaced this one; run `factory permission record`')
            try:
                report['record'] = _permissions.carry(args.root, args.slug, events)
            except Failure as exc:
                raise Failure(exc.code, f'The approval is kept, but the project record does not carry it yet, so the factory '
                                        f'still asks: {exc}. Repeat this command once that is resolved') from exc
        return report


def withdraw(args):
    """Take permissions back. It counts from its event, whatever happens to the record."""
    folder = project_dir(args.root, args.slug)
    names = permission_names(args.name)
    tickets = [component(args.ticket)] if args.ticket else []
    if tickets:
        resolve(folder, args.ticket, 'Ticket ID')
    ledger = _permissions.directory(args.root, args.slug, create=True)
    with locked(ledger):
        events = _permissions.ledger(args.root, args.slug)
        before = text = None
        state = permission_state([*events, withdrawal_event(len(events) + 1, tickets, names, args.reason, None, None)])
        approval = state['project']['approval']
        if not tickets and approval:
            current = _permissions.on_disk(args.root, args.slug)
            if _permissions.carries_published(events, current):
                before = current
            view = permissions_view(current)
            if view is None or view['approval'] != approval:
                view = permissions_view(_permissions.published(events)[-1])
            kept = kept_permissions(state, view)
            text = permissions_record(kept, state['project']['checks'] if 'merge' in kept else [], approval)
        event = withdrawal_event(len(events) + 1, tickets, names, args.reason, before, text)
        _ledger.append(ledger, event)
        report = dict(sequence=event['sequence'], tickets=tickets, withdrawn=names)
        if text is not None:
            try:
                report['record'] = _permissions.carry(args.root, args.slug, [*events, event])
            except (Failure, OSError) as exc:
                report['record'] = dict(state='unchanged', reason=str(exc), next='The withdrawal already counts. Commit the '
                                        'record later with `factory permission record`')
        return report


def record(args):
    ledger = _permissions.directory(args.root, args.slug, create=True)
    project_dir(args.root, args.slug)
    with locked(ledger):
        return _permissions.carry(args.root, args.slug, _permissions.ledger(args.root, args.slug))


def decline(args):
    """Note that the owner declined the offer, so that no later start repeats it."""
    project_dir(args.root, args.slug)
    with _ownership(args.root):
        ledger = _permissions.directory(args.root, args.slug, create=True)
        with locked(ledger):
            events = _permissions.ledger(args.root, args.slug)
            if permission_state(events)['project']['approval'] is not None:
                raise Failure('invalid_permissions', 'The owner has granted permissions; take them back with withdraw')
            _ledger.append(ledger, dict(schema=1, sequence=len(events) + 1, kind='declined'))
    return _permissions.standing(args.root, args.slug)


def check(args):
    if args.target.endswith('.json'):
        if args.ticket:
            raise Failure('usage', 'A delivery record already names its ticket')
        found = _permissions.pinned(layout('open', str(Path(args.target).absolute())), args.action)
    else:
        import os
        if os.environ.get('SOFTWARE_FACTORY_COMPONENT') in (TICKET_ORCHESTRATOR, WORKER):
            # Its checkout is a delivery's, whose copy of the record is not the project's, and its ticket can have limits.
            raise Failure('permission_target', "A ticket's lane names its delivery record instead of the project")
        found = _permissions.answer(args.root, args.target, args.action, ticket=args.ticket and component(args.ticket),
                                    run=os.environ.get('SOFTWARE_FACTORY_RUN_ID') or None)
    return result(found)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('check', help='whether the owner allows an action now: allowed, ask or owner')
    action.add_argument('action')
    action.add_argument('target', metavar='SLUG|RECORD', help='a project, or the delivery.json of a pinned ticket')
    action.add_argument('--ticket')
    action.set_defaults(handler=check)
    action = actions.add_parser('request', help='make the form with which the owner grants permissions')
    action.add_argument('slug')
    action.add_argument('--ticket', action='append', default=[], help='grant for this ticket only; repeatable')
    action.add_argument('--grant', action='append', required=True, metavar='NAME')
    action.add_argument('--check', action='append', default=[], metavar='SOURCE/NAME', help='a check a merge needs green')
    action.set_defaults(handler=request)
    for name, handler in (('form', form), ('apply', apply)):
        action = actions.add_parser(name)
        action.add_argument('slug')
        action.add_argument('--request', required=True)
        action.set_defaults(handler=handler)
    action = actions.add_parser('withdraw', help='take permissions back, at once and without a form')
    action.add_argument('slug')
    action.add_argument('name', nargs='+')
    action.add_argument('--ticket')
    action.add_argument('--reason', required=True)
    action.set_defaults(handler=withdraw)
    for name, handler in (('record', record), ('decline', decline)):
        action = actions.add_parser(name)
        action.add_argument('slug')
        action.set_defaults(handler=handler)
