"""Verify an exact native decision in the scheduling owner’s original session, on the owner's harness."""
import os
from pathlib import Path

from . import _runtime
from .. import runtime
from ..core import Failure
from ..delivery.ticket import check_session_header, owner_approval, require_returned_asks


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


def verify(path, form, offset, *, field, label):
    # The request names the transcript only by its path, which lies in its harness's own store.
    entries = runtime.approval_entries(path, offset, runtime.transcript_harness(path))
    return owner_approval(entries, form, field=field, label=label, session=str(path))


def verify_asks(path, asks, offset, *, key, field, label):
    """Verify every native ask of a request, which they all carry the key of: exactly these, in order, and each approved."""
    entries = list(runtime.approval_entries(path, offset, runtime.transcript_harness(path)))
    returned = [ask['questions'][0] if 'questions' in ask else ask['html'] for ask in asks]
    require_returned_asks(entries, key, returned)
    return [owner_approval(entries, ask['question'] if isinstance(ask, dict) else ask, field=field, label=label, session=str(path))
            for ask in returned]
