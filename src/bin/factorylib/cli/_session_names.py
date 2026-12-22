"""The writer `dispatch prepare` names for the session it prepares (ADR-044). It walks the delivery's round ledgers
and the contextual series, and asks the Assignment's naming."""
from pathlib import Path

from .._layout import layout
from ..core import Failure
from ..delivery.assignment import read_dispatch, session_name
from ..delivery.ticket import read_brief
from ._review_continuation import continuing_writer
from .handoff import writer_ledger
from .round import layout_args


def prepared_writer(opened, fields, role, attempt, worktree):
    """The writer of the dispatch of role and attempt in this round: the one an interrupted preparation already
    published there, the contextual original while it continues, or the lane's next session in its decision."""
    try:
        dispatch = Path(layout(*layout_args(Path(fields['record']), fields['gate'], fields['round'], fields['scope']),
                               '--role', role, '--attempt', str(attempt), '--worktree', str(worktree))['dispatch'])
    except (KeyError, TypeError) as exc:
        raise Failure('invalid_round', 'Round is missing required fields') from exc
    if dispatch.is_file() and not dispatch.is_symlink():
        recorded = read_dispatch(dispatch)[0].get('writer')
        if isinstance(recorded, str) and recorded:
            return recorded  # An interrupted preparation resumes as it was prepared.
    brief, _ = read_brief(Path(opened['ticket_run']))
    original = continuing_writer(opened, brief, fields['gate'], fields['scope']) if role == 'contextual-a' else None
    root = Path(opened['delivery_root'])
    writers = []
    for link in brief['rounds']:
        ledger = writer_ledger(link, root, opened['record'])
        writers += [(ledger['gate'], ledger['scope'], item['role'], item['writer']) for item in ledger['assignments']]
    return session_name(opened['ticket'], fields['gate'], fields['scope'], role, writers, original=original)
