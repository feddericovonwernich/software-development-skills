"""The ledger of a project's delegations, and what a form offers the delegate (ADR-053)."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib

from . import _durable, _ledger
from ..core import Failure, component
from ..planning import (
    answerer, damaged_delegations, delegation, moment, named_as_asked, offer, parse_delegation_event, parse_delegation_request,
)

KIND = 'delegations'


def now():
    return moment(datetime.now(timezone.utc))


def folder(root, slug, *, create=False):
    return _ledger.folder(root, KIND, slug, create=create)


def events(root, slug):
    """Every delegation and withdrawal of the project, in order, each delegation with the request the owner answered."""
    path = folder(root, slug)
    found = _ledger.events(path, parse_delegation_event, damaged_delegations())
    for event in found:
        if event['kind'] == 'delegation' and not named_as_asked(event, requested(path, event['request']), slug):
            raise damaged_delegations()
    return found


def requested(path, key):
    """The naming request with this key, whose bytes the key names; None when there is none or it changed."""
    source = path / 'requests' / f'{component(key)}.json' if path else None
    raw = _durable._read(source, private=True) if source and source.is_file() else b''
    return parse_delegation_request(raw) if hashlib.sha256(raw).hexdigest() == key else None


def offering(root, slug, allows):
    """({'delegate': what the request keeps for them} or {}, {'no_delegate': why the form is the owner's alone} or {}).

    It never refuses: the owner can always answer. slug finds the project. allows says what the delegation must hold for this
    request, as the aggregate that owns it decides: (its kinds, ''), or ([], why only the owner can answer).
    """
    base = _durable.store(root, create=False)
    if base is None or not (base / KIND).is_dir():
        return {}, {}
    try:
        found, moment_ = events(root, slug()), now()
        current = delegation(found, moment_)
        if not current:
            return {}, {}
        kinds, why = allows()
    except (Failure, OSError) as exc:
        return {}, dict(no_delegate=str(exc))
    offered = offer(found, kinds, moment_)
    if offered:
        return dict(delegate=offered), {}
    return {}, dict(no_delegate=why or f"The owner did not let their delegate answer this: {', '.join(kinds)}")


@contextmanager
def fenced(root, slug, offered):
    """Hold the delegations still while an answer is verified and recorded: yields what reads them. A form without the delegate's
    choice needs none, and the owner's own answer never depends on whether the project was found."""
    if not offered:
        yield None
        return
    try:
        name = slug()
    except (Failure, OSError) as exc:
        failed = exc

        def unread():
            raise failed
        yield unread
        return
    with _ledger.held(root, name, wait=_ledger.WAIT):
        yield lambda: events(root, name)


def credited(approval):
    """What the result of an apply says when the delegate gave the answer."""
    return dict(answered_by=answerer(approval)) if approval.get('delegate') else {}
