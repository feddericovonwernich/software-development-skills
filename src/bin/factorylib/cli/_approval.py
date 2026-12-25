"""Verify an exact native decision in the scheduling owner’s original session, on the owner's harness."""
import os
from pathlib import Path

from . import _delegations, _runtime
from .. import runtime
from ..core import Failure
from ..delivery.ticket import check_session_header, owner_approval, require_one_answerer, require_returned_asks
from ..planning import answered_by, delegate_label, form_choices


def session(snapshot, owner, planning):
    status, pane = _runtime.owner(snapshot, owner, planning)
    if status != 'working':
        raise Failure('reset_held', 'Confirm the active scheduling owner in its planning pane')
    harness = runtime.harness(owner)
    ref = runtime.reference(snapshot[1][pane])
    if (ref is None or ref.harness != harness) and owner.get('session_id'):
        # A harness Herdr reports no session for (Claude Code) is identified by the owner's launch.
        ref = runtime.Reference(harness, 'id', owner['session_id'])
    kind, name = ref.kind, ref.value
    path = runtime.transcript(ref, planning) or Path(os.environ.get('SOFTWARE_FACTORY_OWNER_SESSION', ''))
    if (not path.is_absolute() or not path.is_file() or path.resolve() != path
            or path.suffix != '.jsonl' or path.is_relative_to(planning)):
        raise Failure('reset_held', 'Expected the scheduling owner’s original native session')
    try:
        header = runtime.session_header(path, harness, limit=-1)
    except (ValueError, AttributeError) as exc:
        raise Failure('reset_held', 'Cannot verify owner session header') from exc
    check_session_header(header, str(planning), kind, name)
    return path


def _counted(found, offered, standing):
    """These answers to one request, once Delegation says that they count for the owner, each with the delegate who gave it, if any."""
    who = answered_by(require_one_answerer(found), offered, standing, _delegations.now())
    kept = [{name: value for name, value in item.items() if name != 'delegate'} for item in found]
    return [dict(item, delegate=who) for item in kept] if who else kept


def verify(path, form, offset, *, field, label, offered=None, standing=None, compared=False):
    """The approval of this form. offered: the delegate that the request keeps, whose choice the form then shows; standing: reads
    the project's delegations. The caller holds their lock until it has recorded the answer. compared: whether the choices must be
    the form's where a harness shows them apart from it, as they must with an offer."""
    # The request names the transcript only by its path, which lies in its harness's own store.
    entries = runtime.approval_entries(path, offset, runtime.transcript_harness(path))
    extra = dict(delegate=delegate_label(offered, label) if offered else None, choices=form_choices(form) if offered or compared else None)
    return _counted([owner_approval(entries, form, field=field, label=label, session=str(path), **extra)], offered, standing)[0]


def verify_asks(path, asks, offset, *, key, field, label, offered=None, standing=None):
    """Verify every native ask of a request, which they all carry the key of: exactly these, in order, and each approved by the same
    answerer. offered and standing are those of `verify`."""
    entries = list(runtime.approval_entries(path, offset, runtime.transcript_harness(path)))
    returned = [ask['questions'][0] if 'questions' in ask else ask['html'] for ask in asks]
    require_returned_asks(entries, key, returned)
    delegate = delegate_label(offered, label) if offered else None
    return _counted([owner_approval(entries, ask['question'] if isinstance(ask, dict) else ask, field=field, label=label, session=str(path),
                                    delegate=delegate) for ask in returned], offered, standing)
