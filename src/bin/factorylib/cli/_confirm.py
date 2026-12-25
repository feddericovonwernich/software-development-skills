"""The owner confirms an intake once, on native forms that show its exact text, or takes that back (ADR-046)."""
import hashlib
from pathlib import Path
import secrets

from . import _approval, _confirmations, _delegations, _durable, _ledger, _runtime
from .. import runtime
from ..core import Failure, component
from ..planning import (
    CONFIRM, CONFIRM_FIELD, answered, applied_grant, by_owner, changed_lines, confirmation_asks, confirmation_event,
    delegable_confirmation, fitting, form_text, misplaced, require_same_scope,
    scope_violations, unconfirmation_event,
)
from ..planning.records import read_note
from .intake import linked, resolve
from .project import project_dir
from .schedule import _ownership

PLAIN = 'claude'  # Claude Code shows plain text only, and refuses a question that is much longer than its limit here.
LIMITS = {PLAIN: 1_900}
FORM_LIMIT = 16_000  # Characters of text, on one form of OMP and in one request.


def _confirmable(folder, project, identifier):
    """An intake as the owner would confirm it, and what it lacks for that."""
    path, _, _ = resolve(folder, identifier, 'Request Intake ID')
    raw = path.read_bytes()
    intake = _confirmations.seen(path, raw)
    meta, body = read_note(path, raw=raw)
    return intake, scope_violations(identifier, meta, body, project, folder.name, intake['text'], misplaced(raw))


def _waiting(root, slug):
    """The intakes that a Ready ticket comes from and that the owner has not confirmed as they are, and the tickets without one."""
    folder, found, broken = project_dir(root, slug), {}, {}
    for note in sorted((folder / 'tickets').glob('*.md')):
        try:
            metadata, body = read_note(note)
            if metadata.get('status') != 'Ready':
                continue
            path = linked(folder, body, 'Source intake', '')
            intake = _confirmations.seen(path, path.read_bytes())
            component(intake['id'])
        except (Failure, OSError) as exc:  # That ticket cannot start; the others still can.
            broken[note.stem] = [str(exc)]
            continue
        if _confirmations.answer(root, slug, intake)['answer'] != 'confirmed':
            found[intake['id']] = None
    return list(found), broken


def _project(root, slug):
    folder = project_dir(root, slug)
    return folder, read_note(folder / 'project.md')[0]


def _texts(root, slug, identifiers):
    return [{key: intake[key] for key in ('id', 'title', 'text')} for intake, _ in
            (_confirmable(*_project(root, slug), identifier) for identifier in identifiers)]


def _asks(events, data, key):
    harness, changes = data['harness'], changed_lines(events, data['intakes'])
    own = by_owner(events, data['intakes'])
    return confirmation_asks(form_text(data['intakes'], changes, own=own), data['slug'], key, plain=harness == PLAIN,
                             limit=LIMITS.get(harness, FORM_LIMIT), changes=changes, own=own, offered=data.get('delegate'))


def _session(root, owner):
    return _approval.session(_runtime.snapshot(), owner, Path(root))


def request(args):
    root, slug = args.root, args.slug
    folder, project = _project(root, slug)
    if bool(args.id) == args.ready or len(set(args.id)) != len(args.id):
        raise Failure('usage', 'Name each intake once, or use --ready for those that waiting tickets come from')
    with _ownership(root) as (owner, _, _), _ledger.held(root, slug):
        rows = []
        identifiers, lacking = _waiting(root, slug) if args.ready else ([component(name) for name in args.id], {})
        for identifier in identifiers:
            try:
                intake, violations = _confirmable(folder, project, identifier)
            except (Failure, OSError) as exc:
                if not args.ready:
                    raise
                lacking[identifier] = [str(exc)]
                continue
            if not violations:
                rows.append({key: intake[key] for key in ('id', 'title', 'text')})
            elif args.ready:
                lacking[identifier] = [item['message'] for item in violations]
            else:
                raise Failure('incomplete_scope', f"The intake {identifier} cannot be confirmed yet: "
                                                  + '; '.join(item['message'] for item in violations))
        if not rows:
            return dict(request=None, asks=[], intakes=[], left=[], lacking=lacking)
        shown, left = fitting(rows, FORM_LIMIT)
        events, session = _confirmations.events(root, slug), _session(root, owner)
        data = dict(slug=slug, run=owner['run'], ledger=len(events), intakes=shown, harness=runtime.transcript_harness(session),
                    session=str(session), offset=session.stat().st_size, nonce=secrets.token_hex(16))
        offered, alone = _delegations.offering(root, lambda: slug, lambda: delegable_confirmation(events, [row['id'] for row in shown]))
        data.update(offered)
        data['pages'] = len(_asks(events, data, '0' * 64))
        raw = _ledger.encode(data)
        key = hashlib.sha256(raw).hexdigest()
        kept = _ledger.folder(root, 'intakes', slug, create=True)
        _durable._publish(_durable._private(kept / 'requests', True) / f'{key}.json', raw)
        return dict(request=key, asks=_asks(events, data, key), intakes=[row['id'] for row in shown], left=left, lacking=lacking, **alone)


def _requested(root, slug, key):
    found = _confirmations.requested(_ledger.folder(root, 'intakes', slug), key)
    if found is None:
        raise Failure('confirmation_request', 'Use the request that `factory intake confirm-request` returned for this project')
    return found


def form(args):
    """The exact asks of a request again, for a customer channel that admits only the factory's own forms."""
    data = _requested(args.root, args.slug, args.request)
    return dict(asks=_asks(_confirmations.events(args.root, args.slug)[:data['ledger']], data, args.request))


def apply(args):
    root, slug = args.root, args.slug
    data = _requested(root, slug, args.request)
    with _ownership(root) as (owner, _, _), _ledger.held(root, slug):
        events = _confirmations.events(root, slug)
        event = applied_grant(events, args.request)
        if event is None:
            require_same_scope(data, dict(
                run=owner['run'], session=str(_session(root, owner)), ledger=len(events),
                intakes=_texts(root, slug, [row['id'] for row in data['intakes']])))
            approvals = _approval.verify_asks(Path(data['session']), _asks(events, data, args.request), data['offset'], key=args.request,
                                              field=CONFIRM_FIELD, label=CONFIRM, offered=data.get('delegate'),
                                              standing=lambda: _delegations.events(root, slug))
            event = confirmation_event(data, len(events) + 1, args.request, approvals)
            if not answered(event, data, slug):  # The ledger would count as damaged with it.
                raise Failure('confirmation_request', 'The answers do not each name a call of their own; make a new request')
            _ledger.append(_ledger.folder(root, 'intakes', slug), event)
        credited = _delegations.credited(event['approvals'][0])
        by = ", given by the owner's delegate" if credited else ''  # The note can be public, so it holds no name.
        return dict(sequence=event['sequence'], intakes=[row['id'] for row in event['intakes']], **credited,
                    evidence=f'- Confirming phrase/event: "{CONFIRM}" on the form of the factory, confirmation '
                             f"{event['sequence']} of {slug} in run {event['run']}{by}")


def withdraw(args):
    """Take a confirmation back. It counts at once."""
    root, slug, identifier = args.root, args.slug, component(args.id)
    project_dir(root, slug)
    with _ledger.held(root, slug):
        events = _confirmations.events(root, slug)
        if not any(row['id'] == identifier for event in events for row in event.get('intakes', ())):
            raise Failure('confirmation_missing', f'No confirmation of {identifier} is recorded here')
        event = unconfirmation_event(len(events) + 1, identifier, args.reason)
        _ledger.append(_ledger.folder(root, 'intakes', slug), event)
        return dict(sequence=event['sequence'], id=identifier, answer='withdrawn')


def register(actions):
    action = actions.add_parser('confirm-request', help='make the forms with which the owner confirms the exact text of intakes')
    action.add_argument('slug')
    action.add_argument('id', nargs='*')
    action.add_argument('--ready', action='store_true', help='every intake that a Ready ticket comes from and that is not confirmed')
    action.set_defaults(handler=request)
    for name, handler in (('confirm-form', form), ('confirm-apply', apply)):
        action = actions.add_parser(name)
        action.add_argument('slug')
        action.add_argument('--request', required=True)
        action.set_defaults(handler=handler)
    action = actions.add_parser('withdraw', help='take a confirmation back, at once and without a form')
    action.add_argument('slug')
    action.add_argument('id')
    action.add_argument('--reason', required=True)
    action.set_defaults(handler=withdraw)
