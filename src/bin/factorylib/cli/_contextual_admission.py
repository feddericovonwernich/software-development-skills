"""Contextual dispatches at preparation and launch (ADR-019, ADR-034): what the series ledger alone admits, and
the model a continuation keeps."""
from pathlib import Path

from ..core import Failure
from ..delivery.assignment import lane_seat
from ..delivery.gate import impossible_contextual
from ._review_recovery import _INVALID, _assignments, _facts, next_route, series_facts
from .retry import project as retry_state, reserved_model


def _series_ledger(opened, brief, fields):
    """The ledger facts of the contextual series of a round's gate and scope, before its next assignment, or None."""
    target = dict(run=opened['run'], ticket=opened['ticket'], gate=fields['gate'], scope=fields['scope'],
                  round=fields['round'], attempt=float('inf'), dispatch=None)
    try:
        facts = series_facts(opened, target, _assignments(opened, brief, target))
    except (Failure, *_INVALID) as exc:
        raise Failure('review_held', f'Reconcile the contextual series before preparing: {exc}') from exc
    return _facts(facts)


def continuation(opened, brief, fields, writer):
    """(model,) when a contextual dispatch of `writer` continues the original reviewer of its series, the retry
    model that reviewer was launched with (None for none); None when it does not continue one.

    A continuation keeps its session and its model, whatever the budget would give a new session (ADR-034).
    """
    ledger = _series_ledger(opened, brief, fields)
    if ledger is None or writer != ledger['predecessor'] or not ledger['continuable']:
        return None
    return (ledger['model'],)


def admit_preparation(opened, brief, fields, args):
    """Refuse at `dispatch prepare` a contextual dispatch that no route could admit (ADR-019), and return its
    continuation binding (see continuation) for dispatch_slot.

    The same ledger walk as review resolve, without the runtime: an unreconciled series, or a dispatch
    GateRound finds impossible under every route. Other lanes, and a fresh writer, pass unchanged, unless a
    capability reservation would give the slot a model the live original reviewer cannot run (ADR-034).
    """
    if args.role != 'contextual-a':
        return None
    ledger = _series_ledger(opened, brief, fields)
    if ledger is None:
        return None
    seat = lane_seat(fields['gate'], args.role)
    state = retry_state(Path(opened['delivery_root']), args.prerequisite)
    continues = (ledger['model'],) if args.writer == ledger['predecessor'] and ledger['continuable'] else None
    model = continues[0] if continues else reserved_model(state, seat)
    held = impossible_contextual(ledger, dict(writer=args.writer, round=fields['round'], assignment=args.assignment,
                                              model=model))
    if held:
        raise Failure(held['cause'], f"{held['reason']} (required action: {held['required_action']})")
    pending = state['pending']
    if (ledger['continuable'] and pending and pending['disposition'] in ('upgraded', 'retained')
            and 'dispatch' not in pending and (pending['assignment'], pending['attempt']) == (args.assignment, args.attempt)
            and pending.get('seat', seat) == seat and pending['model'] != ledger['model']
            and (continues or next_route(opened, brief, fields)['action'] in ('continue', 'wait', 'hold'))):
        # The live original continues on the model it was launched with: this reservation can run in no dispatch
        # of this series now. Refuse before the slot is bound, while it can still be withdrawn.
        raise Failure('model_mismatch', f"The original contextual reviewer continues on the model it was launched with "
                      f"({ledger['model'] or 'its seat model'}), not the reserved {pending['model']}: withdraw the "
                      f"reservation (retry record {args.prerequisite} --assignment {args.assignment} --attempt "
                      f"{args.attempt} --disposition withdrawn --reason TEXT) and reserve one the continuation can use "
                      "(required action: withdraw)")
    return continues
