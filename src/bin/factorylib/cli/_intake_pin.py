"""Pin the confirmed text of a delivery's intake in its brief: at `run init`, or once the owner confirms it (ADR-046)."""
from contextlib import contextmanager
import hashlib
from pathlib import Path

from . import _confirmations, _ledger, _permissions
from .._layout import layout
from .._records import publish
from ..core import Failure
from ..delivery.ticket import (
    brief_intake, pending_intake, pinned_intake, read_brief, read_ticket_dispatch, require_no_handoff, require_pinnable,
)
from ..planning import intake_of
from .project import project_dir


@contextmanager
def settled(opened, planning, named, *, assigned=True):
    """What the brief says of the intake, while the confirmation behind it holds still: (its pin or None, Intake's answer).

    named is the ID that the ticket's dispatch names, or None from a release that named none: the ticket's link then says it.
    A delivery that was not assigned to anyone cannot wait: nobody could pin it later.
    """
    from .ticket import _project
    if not opened['factory_run']:
        yield None, None
        return
    if not planning:  # Its handoff, its replacement and its pin would all miss the ticket.
        raise Failure('intake_unknown', f"The planning checkout has no note for {opened['ticket']}; the coordinator restores it and its source "
                                        'intake there, and then the same command goes on')
    root, slug = opened['planning_root'], _permissions.project_of(opened)
    with _ledger.held(root, slug, wait=_ledger.WAIT):
        intake = _confirmations.source(root, slug, opened['ticket'])
        if (str(intake['path']), intake['replay_owner']) != (planning['source'], planning['replay_owner']):
            raise Failure('invalid_route', "The ticket's intake or its replay owner changed while this ran; run this command again")
        found = _confirmations.answer(root, slug, intake)
        if not named and not intake_of(intake['id'], _project(project_dir(root, slug))):
            raise Failure('intake_unknown', f"{intake['path']} has no Request Intake ID of this project, and no dispatch names one; the coordinator "
                                            'restores it, and then the same command goes on')
        if not assigned:
            _confirmations.require(found)
        if named and intake['id'] != named:
            yield pending_intake(named), other_intake(named, intake['id'])
        elif found['answer'] != 'confirmed':
            yield pending_intake(intake['id']), found
        else:
            pin = pinned_intake(intake['id'], intake['text_sha256'], by_delegate='approval' in found)
            _retain(Path(opened['delivery_root']) / pin['text'], intake['text'])
            yield pin, found


def other_intake(named, linked):
    """The answer for a ticket that links to another intake than the one its start named."""
    return dict(id=named, answer='changed', reason=f'The ticket now links to the intake {linked}, and its dispatch names {named}',
                next=f'Put the link to {named} back; what comes from another intake is another ticket')


def _retain(path, text):
    try:
        publish(path, text)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != text.encode():
            raise Failure('original_mismatch', f'{path} does not hold the confirmed text it is named after') from None


def confirmed_by(pin):
    """What a brief adds in words when the owner's delegate confirmed the text it is pinned to."""
    return (", which the owner's delegate confirmed. A new account, key or live service, a deletion that cannot be undone and a weaker "
            'check still need the owner, also when the text names them') if pin.get('delegate') else ''


def pin_words(pin):
    """The same, for a brief that says nothing of its pin in words otherwise."""
    said = pin and confirmed_by(pin)
    return f"\n\nThe intake {pin['id']} is pinned to {pin['text']}{said}.\n" if said else ''


def named_intake(dispatch):
    """The ID of the intake that a ticket's dispatch names, or None."""
    return (read_ticket_dispatch(Path(dispatch))[0].get('intake') or {}).get('id')


def pinned_text(opened, pin):
    """The text a brief pins, verified against its digest."""
    path = Path(opened['delivery_root']) / pin['text']
    raw = None if path.is_symlink() or not path.is_file() else path.read_bytes()
    if raw is None or hashlib.sha256(raw).hexdigest() != pin['sha256']:
        raise Failure('intake_missing', f'The delivery no longer holds the confirmed text it is pinned to: {path}')
    return raw.decode()


def pin(args):
    from .artifact import owner_reports
    from .run import _brief_owner
    from .round import locked, replace, validate_history
    from .ticket import check_planning
    opened = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
    path = Path(opened['ticket_run'])
    with locked(Path(opened['record']).parent), locked(path.parent):
        brief, body = read_brief(path)
        validate_history(brief)
        waiting = require_pinnable(brief_intake(brief), brief)
        if waiting is None:
            return dict(intake=brief['intake'])
        _brief_owner(opened, brief)
        require_no_handoff(*owner_reports(opened, brief), 'intake')
        planning = check_planning(opened, brief)  # No round rests on the earlier ones yet, and the correction can change them.
        with settled(opened, planning, waiting) as (intake, found):
            if intake['state'] != 'pinned':
                raise Failure('confirmation_required', f"{found['reason']}. {found['next']}", {'intake': found})
            brief.update(planning=planning, intake=intake)
            replace(path, brief, f"{body}\n\nThe intake {intake['id']} is pinned to {intake['text']}{confirmed_by(intake)}. Source: {planning['source']}. "
                                 f"Replay owner: {planning['replay_owner'] or 'none'}.\n")
        return dict(intake=intake)


def register(actions):
    action = actions.add_parser('pin-intake', help='pin the text of the intake once the owner confirmed it')
    action.add_argument('record')
    action.set_defaults(handler=pin)
