"""The owner names one delegate per project, whose answers then count for the owner and are recorded as theirs (ADR-053)."""
from datetime import datetime, timezone
import hashlib
from html import escape
from pathlib import Path
import secrets

from . import _approval, _delegations, _durable, _ledger, _runtime
from ..core import Failure, component
from ..delivery.assignment import names_session
from ..planning import (
    ANSWERS, MOST_DAYS, NAME_DELEGATE, NAMING_FIELD, USUAL_DAYS, applied_grant, delegate_name, delegated_answers, delegation, delegation_end,
    delegation_event, end_delegation, parse_delegation_request, require_fresh_naming, shown_moment,
)
from .project import project_dir
from .schedule import _ownership


def _form(data, key, before):
    """before: the delegation that this one replaces, or None."""
    name, lines = data['name'], ''.join(f'<li>{escape(kind)}: {escape(ANSWERS[kind])}</li>' for kind in data['answers'])
    replaced = f"<p>It replaces {before['name']}, until {shown_moment(before['until'])}.</p>" if before else ''
    return (f"<form><p>Delegate request {key}</p><p>{data['slug']} / who may answer for you</p>"
            f'<p>Name: {name}. A person or an assistant outside this factory: no coordinator, ticket owner or worker.</p>'
            f"<p>{name} may do this for you until {shown_moment(data['until'])} ({data['days']} days):</p><ul>{lines}</ul>{replaced}"
            '<p>Always yours: naming a delegate; the permissions of the whole project; giving back what you took back; closing a ticket '
            'without its last look; saying that an old writer is inactive or an old delivery is over; new accounts, keys or live services; '
            'deleting what cannot be recovered; weakening a guard, a review or a gate.</p>'
            f'<p>These answers count like yours, and are recorded as given by {name}. You can take this back at any time; what was answered '
            'before stays. The factory cannot check who picks a choice in this terminal.</p>'
            '<fieldset><legend>Name this delegate?</legend>'
            f'<label><input type="radio" name="{NAMING_FIELD}" value="deny" checked>Name nobody</label>'
            f'<label><input type="radio" name="{NAMING_FIELD}" value="approve">{NAME_DELEGATE}</label></fieldset></form>')


def _shown(events, data, key):
    """The form as it was made: what it replaces is what was in force then."""
    return _form(data, key, delegation(events[:data['ledger']], data['asked']))


def _observed(slug, owner, events, root):
    return dict(slug=slug, run=owner['run'], ledger=len(events), session=str(_approval.session(_runtime.snapshot(), owner, Path(root))))


def request(args):
    root, slug = args.root, args.slug
    project_dir(root, slug)
    asked = datetime.now(timezone.utc)
    named = dict(name=delegate_name(args.name, names_session(args.name)), answers=delegated_answers(args.answers), days=args.days,
                 until=delegation_end(asked, args.days))
    with _ownership(root) as (owner, _, _), _ledger.held(root, slug):
        events = _delegations.events(root, slug)
        data = dict(_observed(slug, owner, events, root), **named, asked=_delegations.moment(asked), nonce=secrets.token_hex(16))
        data['offset'] = Path(data['session']).stat().st_size
        raw = _ledger.encode(data)
        key = hashlib.sha256(raw).hexdigest()
        _durable._publish(_durable._private(_delegations.folder(root, slug, create=True) / 'requests', True) / f'{key}.json', raw)
        return dict(request=key, form=_shown(events, data, key))


def _requested(root, slug, key):
    folder = _delegations.folder(root, slug)
    path = folder / 'requests' / f'{component(key)}.json' if folder else None
    raw = _durable._read(path, private=True) if path and path.is_file() else b''
    if hashlib.sha256(raw).hexdigest() != key:
        raise Failure('delegation_request', 'Use the request that `factory delegate request` returned for this project')
    return parse_delegation_request(raw)


def form(args):
    """The exact form of a request, for a customer channel that admits only the factory's own forms."""
    return dict(form=_shown(_delegations.events(args.root, args.slug), _requested(args.root, args.slug, args.request), args.request))


def apply(args):
    root, slug = args.root, args.slug
    data = _requested(root, slug, args.request)
    with _ownership(root) as (owner, _, _), _ledger.held(root, slug):
        events = _delegations.events(root, slug)
        event = applied_grant(events, args.request)
        if event is None:
            require_fresh_naming(data, _observed(slug, owner, events, root))
            approval = _approval.verify(Path(data['session']), _shown(events, data, args.request), data['offset'],
                                        field=NAMING_FIELD, label=NAME_DELEGATE)
            event = delegation_event(data, len(events) + 1, args.request, approval)
            _ledger.append(_delegations.folder(root, slug), event)
            events.append(event)
        return dict(sequence=event['sequence'], **_standing(events))


def withdraw(args):
    """End the delegation at once. It always leaves an event, so that a naming form from before it does not count."""
    root, slug = args.root, args.slug
    project_dir(root, slug)
    with _ledger.held(root, slug):
        events = _delegations.events(root, slug)
        event = end_delegation(len(events) + 1, args.reason)
        _ledger.append(_delegations.folder(root, slug, create=True), event)
        return dict(sequence=event['sequence'], **_standing([*events, event]))


def _standing(events):
    """The delegation in force: who, for what and until when; or None, and how the last one ended."""
    found = delegation(events, _delegations.now())
    if found:
        return dict(delegate={name: found[name] for name in ('name', 'answers', 'until')})
    last = events[-1] if events else None
    return dict(delegate=None, reason='The owner has named nobody' if not last else f"Withdrawn: {last['reason']}" if last['kind'] == 'withdrawal'
                else f"The delegation of {last['name']} ended at {shown_moment(last['until'])}")


def show(args):
    project_dir(args.root, args.slug)
    return _standing(_delegations.events(args.root, args.slug))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('request', help='make the form with which the owner names a delegate')
    action.add_argument('slug')
    action.add_argument('--name', required=True, help='the person or the assistant, as the records will name them')
    action.add_argument('--answers', action='append', required=True, metavar='KIND', help=f"what they may answer; repeatable: {', '.join(ANSWERS)}")
    action.add_argument('--days', type=int, default=USUAL_DAYS, metavar='N', help=f'how long, from 1 to {MOST_DAYS} days ({USUAL_DAYS})')
    action.set_defaults(handler=request)
    for name, handler in (('form', form), ('apply', apply)):
        action = actions.add_parser(name)
        action.add_argument('slug')
        action.add_argument('--request', required=True)
        action.set_defaults(handler=handler)
    action = actions.add_parser('withdraw', help='end the delegation, at once and without a form')
    action.add_argument('slug')
    action.add_argument('--reason', required=True)
    action.set_defaults(handler=withdraw)
    action = actions.add_parser('show', help='who may answer for the owner, for what and until when')
    action.add_argument('slug')
    action.set_defaults(handler=show)
