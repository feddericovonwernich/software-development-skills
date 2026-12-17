"""Verify an exact native decision in the scheduling owner’s original session."""
import os
from pathlib import Path

from . import _runtime
from ..core import Failure
from ..delivery.ticket import check_session_header, owner_approval
from ..runtime import session_entries, session_header


def session(snapshot, owner, planning):
    status, pane = _runtime.owner(snapshot, owner, planning)
    if status != 'working':
        raise Failure('reset_held', 'Confirm the active scheduling owner in its planning pane')
    kind, name = _runtime.reference(snapshot[1][pane])
    path = Path(name if kind == 'path' else os.environ.get('SOFTWARE_FACTORY_OWNER_SESSION', ''))
    if (not path.is_absolute() or not path.is_file() or path.resolve() != path
            or path.suffix != '.jsonl' or path.is_relative_to(planning)):
        raise Failure('reset_held', 'Expected the scheduling owner’s original OMP session')
    try:
        header = session_header(path, limit=-1)
    except (ValueError, AttributeError) as exc:
        raise Failure('reset_held', 'Cannot verify owner session header') from exc
    check_session_header(header, str(planning), kind, name)
    return path


def verify(path, form, offset, *, field, label):
    return owner_approval(session_entries(path, offset), form, field=field, label=label, session=str(path))
