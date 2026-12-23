"""Whether a contextual dispatch continues its live original reviewer, and what preparation admits (ADR-019,
ADR-035). GateRound's ledger facts decide both; this module walks the series to ask it."""
from pathlib import Path

from ..core import Failure
from ..delivery.assignment import lane_seat
from ..delivery.gate import impossible_contextual, unsettled
from ._review_recovery import _INVALID, _assignments, _facts, series_facts
from .retry import project as retry_state, reserved_model


def _continues(ledger, writer):
    return bool(ledger) and writer == ledger['predecessor'] and ledger['continuable']


def continues(opened, brief, target, *, active=False):
    """Whether a contextual dispatch continues the live original reviewer of its series (ADR-035).

    The series decides it, as GateRound's ledger facts state it: its writer wrote the last closed assignment, and
    that assignment can be continued (accepted, not retired). The same walk answers at preparation, inspection and
    reservation, submission, and resume after an interruption (active). A continuation never takes a retry model
    or a capability reservation; on a halted budget it needs the strategy like any retry.
    """
    try:
        facts = series_facts(opened, target, _assignments(opened, brief, target), active=active)
    except (Failure, *_INVALID) as exc:
        raise Failure('review_held', f'Reconcile the contextual series: {exc}') from exc
    return _continues(_facts(facts), target['writer'])


def original_continues(opened, brief, gate, scope):
    """Whether the original contextual reviewer of the (gate, scope) series continues: the route review resolve
    would take for its next assignment, from the ledger and the original's runtime (ADR-035). A lost or retired
    original is replaced by a fresh session; an unreconciled one is held."""
    from ._review_recovery import _decide
    target = dict(run=opened['run'], ticket=opened['ticket'], gate=gate, scope=scope, round=float('inf'),
                  attempt=float('inf'), dispatch=None)
    try:
        facts = series_facts(opened, target, _assignments(opened, brief, target))
        route = _decide(opened, dict(target, active=False), facts)
    except (Failure, *_INVALID) as exc:
        raise Failure('review_held', f'Reconcile the contextual series before reserving: {exc}') from exc
    if route['action'] == 'hold':
        raise Failure('review_held', f"Reconcile the contextual series before reserving: {route['reason']}")
    # A runtime hold is reconciled first; then GateRound's ledger decides: a retired or never-started original is
    # replaced, even while its runtime still shows it working.
    ledger = _facts(facts)
    continuable = bool(ledger) and ledger['continuable']
    if continuable and route['action'] == 'wait' and unsettled(facts['previous']):
        raise Failure('review_held', f"Reconcile the contextual series before reserving: {route['reason']}")  # ADR-043
    return route['action'] in ('continue', 'wait') and continuable


def _continuing(opened, brief, gate, scope):
    """The (gate, scope) series' ledger facts while its original continues, else None (ADR-035). Only an original
    GateRound's ledger finds continuable can (impossible_contextual): a retired or never-started one never does, whatever
    its runtime shows. A series whose ledger cannot be walked raises review_held: preparation refuses it too
    (admit_preparation). One held only by its original's runtime is walked: preparation admits it and review resolve
    holds the dispatch, so the original may still continue. While the original's turn is not settled, whether it will be continued or replaced is unknown, so
    no writer is safe to name: that raises review_held too (ADR-043)."""
    from ._review_recovery import _decide
    target = dict(run=opened['run'], ticket=opened['ticket'], gate=gate, scope=scope, round=float('inf'),
                  attempt=float('inf'), dispatch=None)
    facts = series_ledger(opened, brief, gate, scope)
    if not facts or not _facts(facts)['continuable']:
        return None  # GateRound's ledger alone: a retired or never-started original can only be replaced.
    try:
        route = _decide(opened, dict(target, active=False), facts)
    except (Failure, *_INVALID) as exc:
        route = dict(action='hold', reason=f'The original reviewer cannot be observed: {exc}')
    if route['action'] not in ('continue', 'wait', 'hold'):
        return None
    if unsettled(facts['previous']):
        raise Failure('review_held', f"Reconcile the contextual series before continuing it: {route['reason']}")
    return facts


def preparation_hold(opened, brief, gate, scope):
    """Why no contextual dispatch of the (gate, scope) series can be prepared now, or None: its ledger cannot be walked,
    or _continuing refuses to name a writer. Only an unsettled turn makes that answer depend on the runtime."""
    try:
        facts = series_ledger(opened, brief, gate, scope)
        if facts and unsettled(facts['previous']):
            _continuing(opened, brief, gate, scope)
    except Failure as exc:
        if exc.code != 'review_held':
            raise
        return str(exc)
    return None


def continuing_assignment(opened, brief, gate, scope):
    """The assignment a continuation of the (gate, scope) series' original must differ from while the original
    continues, from the same series facts as preparation (any prerequisite, never-launched dispatches skipped), or
    None when it does not continue (ADR-035)."""
    facts = _continuing(opened, brief, gate, scope)
    return facts['assignment'] if facts else None


def continuing_writer(opened, brief, gate, scope):
    """The name of the (gate, scope) series' original contextual reviewer while it continues, or None: the next
    contextual dispatch of the series keeps it (ADR-044). The same walk as continuing_assignment and original_continues."""
    ledger = _facts(_continuing(opened, brief, gate, scope))
    return ledger['predecessor'] if ledger else None


def series_ledger(opened, brief, gate, scope, *, round=float('inf'), writer=None):
    """The (gate, scope) contextual series' ledger facts up to round, the walk preparation needs (admit_preparation),
    or None without one. A walk that fails raises review_held: no contextual dispatch of the series is reserved or
    prepared until it is reconciled (ADR-035). Reservation, status and preparation all ask it."""
    target = dict(run=opened['run'], ticket=opened['ticket'], gate=gate, scope=scope, round=round,
                  attempt=float('inf'), dispatch=None, writer=writer)
    try:
        return series_facts(opened, target, _assignments(opened, brief, target))
    except (Failure, *_INVALID) as exc:
        raise Failure('review_held', f'Reconcile the contextual series before reserving or preparing: {exc}') from exc


def admit_preparation(opened, brief, fields, args):
    """Refuse at `dispatch prepare` a contextual dispatch that no route could admit (ADR-019).

    The same ledger walk as review resolve, without the runtime: an unreconciled series, or a dispatch
    GateRound finds impossible under every route. Other lanes, and a fresh writer, pass unchanged.
    Returns whether the dispatch continues a session of its series (see continues).
    """
    if args.role != 'contextual-a':
        return False
    facts = series_ledger(opened, brief, fields['gate'], fields['scope'], round=fields['round'], writer=args.writer)
    if facts is None:
        return False
    continuing = _continues(_facts(facts), args.writer)
    # The model this dispatch would run: a retry model reaches only the seat it was reserved for (ADR-034), and only
    # a new session (ADR-035).
    model = None if continuing else reserved_model(retry_state(Path(opened['delivery_root']), args.prerequisite),
                                                   lane_seat(fields['gate'], args.role))
    held = impossible_contextual(_facts(facts), dict(writer=args.writer, round=fields['round'],
                                                     assignment=args.assignment, model=model))
    if held:
        raise Failure(held['cause'], f"{held['reason']} (required action: {held['required_action']})")
    return continuing
