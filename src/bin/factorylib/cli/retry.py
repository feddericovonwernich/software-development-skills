"""Inspect and record immutable retry decisions for a pinned run."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

from .._layout import layout, validation_pass
from .._records import publish, render
from ..core import Failure, component
from ..delivery.retry import (
    DISPOSITIONS as _DISPOSITIONS, RESERVATIONS, admit_dispatch, budget, check_ledger_path, check_ledger_record,
    check_governs, check_record_request, check_registered, check_reserved_seat, check_resolution, governed, governed_rows,
    interrupted_preparation, next_record, read_retry_record, registration, review_resolution, seat_model,
)
from ..delivery.assignment import REVIEW_LANES, lane_seat
from . import _lanes
from .round import locked




@contextmanager
def _lock(directory, create=False):
    parent = directory.parent
    if parent.is_symlink():
        raise Failure("unsafe_path", "Retry record parent is a symlink")
    if create:
        parent.mkdir(exist_ok=True)
        if parent.is_symlink() or not parent.is_dir():
            raise Failure("unsafe_path", "Retry record parent is unsafe")
        directory.mkdir(exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():
        raise Failure("retry_missing", "Retry ledger does not exist")
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if create else fcntl.LOCK_SH)
        with validation_pass():
            yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _root(record, worktree):
    opened = layout("open", str(Path(record).resolve()), "--worktree", str(worktree))
    return Path(opened["delivery_root"])


def _records(directory, prerequisite):
    records = []
    for sequence, path in enumerate(sorted(directory.iterdir()), 1):
        check_ledger_path(path.name, sequence, not path.is_symlink() and path.is_file())
        fields, _ = read_retry_record(path)
        check_ledger_record(fields, prerequisite, sequence)
        if fields["disposition"] == "reset":
            from ._reset import verify_event
            verify_event(directory, fields, records)
        records.append(fields)
    return records


def _state(records):
    # Replay never fails on the map: an upgrade target it no longer names only withholds that choice (ADR-034).
    return budget(records, _lanes.projected_upgrade)


def reserved_model(state, seat):
    """The model a dispatch of `seat` runs under a budget, or None for its configured model (ADR-034)."""
    return seat_model(state, seat, _lanes.runs_on)


@contextmanager
def dispatch_slot(root, prerequisite, assignment, attempt, dispatch, seat, *, preparing=True, progress=False,
                  continuation=False, earned=None):
    """Admit verified progress only at prepare; bind it for subsequent inspection/reservation. earned is
    (opened, accepted) where a success of the halted budget may admit the dispatch: accepted() names the attempts whose
    success counts, a lane's accepted verdicts (ADR-041) or the completed producer attempt whose work is required again
    (ADR-049). It is read under the ledger's lock, also for a preparation that already names its success.

    Yields the model a dispatch of `seat` must run, or None for its configured one: a reservation binds its seat.
    A continuation keeps its live session and the model it runs, so it never takes a retry model; admit_dispatch
    decides what it may spend (ADR-035).
    """
    directory = root / "retries" / component(prerequisite)
    with _lock(directory, create=preparing):
        records = _records(directory, prerequisite)
        state = _state(records)
        model = None if continuation else reserved_model(state, seat)
        if model:
            # The seat may have moved to another harness since the reservation: refuse before anything is published
            # or claimed (ADR-034).
            _lanes.lane(seat, model=model)
        resolution = registered = None
        if earned is not None and state["resolvedAttempt"] and (
                not state["pending"] or "resolution" in state["pending"]) and progress is not True:
            opened, accepted = earned
            counted = accepted()
            check_resolution(state, counted)
            resolution = review_resolution(state, counted)
            registered = lambda: bool(registrations(opened, assignment=(assignment, attempt)))
        fields = admit_dispatch(prerequisite, records, state, assignment, attempt, dispatch,
                                preparing=preparing, progress=progress, seat=seat, model=model,
                                continuation=continuation, resolution=resolution, registered=registered)
        if fields:
            publish(directory / f"record-{fields['sequence']:06}.md", render(fields, "# Retry dispatch\n"))
        yield model


def _registered(item):
    return registration(item.get("dispatch"), item.get("prerequisite"), item.get("assignment"), item.get("attempt"))


def check_registered_preparations(root, round_file, assignments):
    """Refuse to supersede round_file while a retry preparation bound to it is unregistered (ADR-035): replay the
    preparation, or retire it (retry record --disposition stalled; it never launched), first. A registration of
    the same identity under another prerequisite is another dispatch: only the bound dispatch path counts."""
    directory = Path(round_file).parent
    registered = {_registered(item) for item in assignments}
    ledgers = Path(root) / "retries"
    for ledger in sorted(ledgers.iterdir()) if ledgers.is_dir() else ():
        pending = project(root, ledger.name)["pending"] or {}
        dispatch = pending.get("dispatch")
        if dispatch and Path(dispatch).is_relative_to(directory) and registration(
                dispatch, ledger.name, pending.get("assignment"), pending.get("attempt")) not in registered:
            raise Failure("retry_unregistered", f"Retry {ledger.name} prepared {pending.get('assignment')} attempt "
                                                f"{pending.get('attempt')} on {round_file} without registering it: "
                                                "replay that dispatch prepare, or retire the attempt with retry record "
                                                "--disposition stalled (it never launched; with --actual-model, the "
                                                "model its preparation bound, if any), before opening a newer round")


def project(root, prerequisite):
    """Project the append-only objective ledger under the pinned delivery root."""
    prerequisite = component(prerequisite)
    directory = Path(root) / "retries" / prerequisite
    parent = directory.parent
    if parent.is_symlink():
        raise Failure("unsafe_path", "Retry ledger parent is a symlink")
    if not directory.exists() and not directory.is_symlink() and (not parent.exists() or parent.is_dir()):
        records = []
    else:
        with _lock(directory):
            records = _records(directory, prerequisite)
    return {"prerequisite": prerequisite, "records": records, **_state(records)}


def registrations(opened, *, prerequisite=None, assignment=None):
    """The round ledger entries of the pinned delivery, with their gate and scope, optionally filtered."""
    from .handoff import writer_ledger
    from ..delivery.ticket import read_brief
    brief_path = Path(opened["ticket_run"])
    if not brief_path.is_file():
        return []
    brief, _ = read_brief(brief_path)
    root = Path(opened["delivery_root"])
    rows = []
    for link in brief["rounds"]:
        fields = writer_ledger(link, root, opened["record"])
        for item in fields["assignments"]:
            if prerequisite is not None and item.get("prerequisite") != prerequisite:
                continue
            if assignment is not None and (item["assignment"], item["attempt"]) != assignment:
                continue
            rows.append(dict(gate=fields["gate"], scope=fields["scope"], round=fields["round"], mode=fields.get("mode"),
                             role=item["role"],
                             assignment=item["assignment"], attempt=item["attempt"],
                             prerequisite=item.get("prerequisite"), dispatch=item.get("dispatch"),
                             accepted=bool(item.get("outcome_sha256"))))
    return rows


def lane_verdicts(opened, prerequisite, lane):
    """The (assignment, attempt, dispatch) of one review lane's accepted verdicts under prerequisite (ADR-041)."""
    return {(row["assignment"], row["attempt"], row["dispatch"]) for row in registrations(opened, prerequisite=prerequisite)
            if (row["gate"], row["scope"], row["role"]) == tuple(lane) and row["accepted"]}


def lane_reservable(ask, gate, scope, role):
    """Whether a capability reservation can reach this lane's next dispatch, which it starts as a fresh session
    (ADR-035): not a contextual reviewer whose original continues. None while its series is held, until reconciled.
    ask(gate, scope) is _original_continues(opened)."""
    if role != "contextual-a":
        return True
    try:
        return not ask(gate, scope)
    except Failure as exc:
        if exc.code == "review_held":
            return None
        raise


def _series_walks(prerequisite, rows, predecessor):
    """The lanes prerequisite governs, and for each contextual series among them its predecessor (continuing_assignment)
    or the review_held refusal of a series whose ledger cannot be walked."""
    governed, walks = governed_rows(prerequisite, rows), {}
    for gate, scope in sorted({(row["gate"], row["scope"]) for row in governed if row["role"] == "contextual-a"}):
        try:
            walks[gate, scope] = predecessor(gate, scope)
        except Failure as exc:
            if exc.code != "review_held":
                raise
            walks[gate, scope] = exc
    return governed, walks


def _hold(governed, walks):
    held = [walk for walk in walks.values() if isinstance(walk, Failure)]
    spendable = len(held) < len(walks) or any(row["role"] != "contextual-a" for row in governed)
    return None if spendable else (held[0] if held else None)


def strategy_hold(prerequisite, rows, predecessor):
    """Why no lane this prerequisite governs could spend a strategy reservation now, or None (ADR-035): every one is a
    contextual reviewer whose series cannot be walked, which no preparation admits until it is reconciled. A fresh or
    producer lane, or a contextual one whose series walks, can spend it. One answer for retry record and inspect.
    predecessor(gate, scope) is continuing_assignment for that series; it raises review_held for one not walked."""
    return _hold(*_series_walks(prerequisite, rows, predecessor))


def check_continuing_assignment(assignment, prerequisite, rows, predecessor):
    """Refuse a reservation naming the assignment a continuation of a contextual lane this prerequisite governs must
    differ from (series._continuation_fault): the attempt could never launch while the original continues.
    predecessor(gate, scope) is that assignment from the series, under any prerequisite, or None; it raises
    review_held for a series whose ledger cannot be walked. When no governed lane could spend the reservation
    (strategy_hold), nothing is reserved until the series is reconciled, as status routes the lane; otherwise an
    unwalked series' own preparation waits for its reconciliation."""
    governed, walks = _series_walks(prerequisite, rows, predecessor)
    held = _hold(governed, walks)
    if held:
        raise held
    if assignment in walks.values():
        raise Failure("assignment_reused", f"The original contextual reviewer continues: a continuation needs an "
                                           f"assignment distinct from {assignment}")


def reserved_seat(root, prerequisite):
    """The seat of the budget's pending capability reservation, prepared or not (its replayed kind), or None."""
    pending = project(root, prerequisite)["pending"] or {}
    if pending.get("kind", pending.get("disposition")) in ("upgraded", "retained"):
        return pending.get("seat")
    return None


def reachable(opened):
    """reachable(gate, scope) for check_reserved_seat: lane_reservable of that contextual series."""
    ask = _original_continues(opened)
    return lambda gate, scope: lane_reservable(ask, gate, scope, "contextual-a")


def eligible(state, reservable):
    """The budget's actions with the capability step only where it can be spent: one answer for retry inspect and the
    review status (ADR-035). reservable: whether any lane it governs can take it, None while unknown."""
    if reservable is not False:
        return state["actions"]
    return [action for action in state["actions"] if action not in ("upgrade", "retain")]


def lanes(opened, prerequisite):
    """The (gate, scope, role) lanes prerequisite governs now (governed_rows)."""
    return {(row["gate"], row["scope"], row["role"]) for row in governed_rows(prerequisite, registrations(opened))}


def reservable_seats(opened, prerequisite):
    """The seats a capability reservation under prerequisite may name now, as check_reserved_seat answers for each
    lane it governs (ADR-035), and the seats only a held contextual series governs: neither reservable nor refused."""
    ask, answers = _original_continues(opened), {}
    for gate, scope, role in sorted(lanes(opened, prerequisite)):
        answers.setdefault(lane_seat(gate, role), set()).add(lane_reservable(ask, gate, scope, role))
    found = sorted(seat for seat, answer in answers.items() if True in answer)
    held = sorted(seat for seat, answer in answers.items() if None in answer and True not in answer)
    return found, held


def inspect(args):
    """The budget, the lanes it governs, and the seats its capability slot can reach while it is offered: without one,
    the slot is not offered, and a halted round that has spent its strategy is the owner's (ADR-035)."""
    state = project(_root(args.record, args.root), args.prerequisite)
    opened = layout("open", str(Path(args.record).resolve()), "--worktree", str(args.root))
    rows = registrations(opened)
    current = governed_rows(state["prerequisite"], rows)
    result = {**state, **governed(current)}
    lanes = {(row["gate"], row["scope"], row["role"]) for row in current}
    if len(lanes) == 1 and next(iter(lanes))[2] in REVIEW_LANES:
        # Whether the lane's next dispatch follows its round's resolution as verified progress (#187).
        lane, = lanes
        result["resolvedProgress"] = bool(review_resolution(state, lane_verdicts(opened, state["prerequisite"], lane)))
    elif len({lane[:2] for lane in lanes}) == 1 and not any(lane[2] in REVIEW_LANES for lane in lanes):
        # The same for the producer of one decision, whose completed work a review made necessary again (ADR-049).
        from ._rework import required_again
        from ..delivery.ticket import read_brief
        gate, scope, _ = next(iter(lanes))
        if state["resolvedAttempt"] and review_resolution(state, required_again(
                opened, read_brief(Path(opened["ticket_run"]))[0], gate, scope, state["prerequisite"])):
            result["resolvedProgress"] = True
    if not current and any(row.get("prerequisite") == state["prerequisite"] for row in rows):
        # Every lane it governed is dispatched under another now: it takes no new reservation (ADR-035).
        result["superseded"] = True
        result["actions"] = [action for action in state["actions"]
                             if action not in ("narrow", "replace", "upgrade", "retain")]
        return result
    from ._checked import routed_checker
    if not routed_checker(opened, current):
        result["offRoute"] = True  # No attempt of this checker can be prepared again (ADR-051).
        result["actions"] = [action for action in state["actions"]
                             if action not in ("narrow", "replace", "upgrade", "retain")]
        return result
    if result["lanes"] and any(action in state["actions"] for action in ("narrow", "replace")):
        held = strategy_hold(state["prerequisite"], rows, _predecessor(opened))
        if held:
            # No lane it governs could spend a strategy until the contextual series is reconciled (ADR-035).
            result["strategyHeld"] = str(held)
            result["actions"] = [action for action in result["actions"] if action not in ("narrow", "replace")]
    if result["lanes"] and any(action in state["actions"] for action in ("upgrade", "retain")):
        result["reservableSeats"], held = reservable_seats(opened, state["prerequisite"])
        if held:
            result["heldSeats"] = held
        result["actions"] = eligible(dict(state, actions=result["actions"]),
                                     bool(result["reservableSeats"]) or (None if held else False))
    return result


def _check_prior(records, seat, prior):
    """The prior model of an upgrade or retention is the model the seat's lane runs under this budget: the model it
    retained, or the seat's own (ADR-034). The orchestrator names it; it cannot choose it."""
    current = reserved_model(_state(records), seat) or _lanes.lane(seat)["model"]
    if prior != current:
        raise Failure("upgrade_not_allowed", f"A lane of {seat} runs {current} under this budget; name it as "
                                             "--prior-model")


def _original_continues(opened):
    """The series route's answer, from the ledger and the original's runtime, to whether a contextual series'
    original continues (ADR-035)."""
    from ._review_continuation import original_continues
    from ..delivery.ticket import read_brief
    brief = []

    def ask(gate, scope):
        if not brief:
            brief.append(read_brief(Path(opened["ticket_run"]))[0])
        return original_continues(opened, brief[0], gate, scope)
    return ask


def _predecessor(opened):
    """continuing_assignment for opened's series, reading the ticket brief once."""
    from ._review_continuation import continuing_assignment
    from ..delivery.ticket import read_brief
    brief = []

    def ask(gate, scope):
        if not brief:
            brief.append(read_brief(Path(opened["ticket_run"]))[0])
        return continuing_assignment(opened, brief[0], gate, scope)
    return ask


def record(args):
    prerequisite, assignment = component(args.prerequisite), component(args.assignment)
    disposition = args.disposition
    reason = (args.reason or "").strip()
    expected = (args.expected or "").strip()
    # An upgrade is the exact upgrade target of the reserved seat's harness (ADR-030, ADR-034).
    configured = _lanes.seat_upgrade(args.seat) if args.seat else _lanes.projected_upgrade
    check_record_request(args.attempt, disposition, reason, expected, args.authorizer, args.model,
                         args.prior_model, args.policy, args.seat, configured)
    root = _root(args.record, args.root)
    directory = root / "retries" / prerequisite
    with locked(root), _lock(directory, create=True):
        records = _records(directory, prerequisite)
        if disposition in ("upgraded", "retained"):
            _check_prior(records, args.seat, args.prior_model.strip())
        opened = layout('open', args.record, '--worktree', args.root)
        fields = next_record(records, prerequisite, assignment, args.attempt, disposition, reason=reason,
                             expected=expected, authorizer=args.authorizer, model=args.model,
                             prior_model=args.prior_model, policy=args.policy, actual_model=args.actual_model,
                             configured_model=_lanes.projected_upgrade, seat=args.seat, runs_on=_lanes.runs_on,
                             registered=lambda: bool(registrations(opened, assignment=(assignment, args.attempt))))
        if disposition in RESERVATIONS:
            from ._checked import require_routed_checker
            require_routed_checker(opened, governed_rows(prerequisite, registrations(opened)))
        if disposition in ("upgraded", "retained"):
            check_reserved_seat(args.seat, prerequisite, registrations(opened), lane_seat, reachable(opened))
        elif disposition in RESERVATIONS:
            check_governs(prerequisite, registrations(opened))
            check_continuing_assignment(assignment, prerequisite, registrations(opened), _predecessor(opened))
        from .objective import check_settlement
        check_settlement(opened, fields, records)
        rows = registrations(opened)
        interrupted = interrupted_preparation(
            _state(records)["pending"], fields, {_registered(row) for row in rows},
            superseded=any(row["prerequisite"] == prerequisite for row in rows) and not governed_rows(prerequisite, rows))
        records.append(fields)
        state = _state(records)
        check_registered(fields, registrations(opened, assignment=(assignment, args.attempt)),
                         registrations(opened, prerequisite=prerequisite), interrupted=interrupted)
        destination = directory / f"record-{len(records):06}.md"
        publish(destination, render(fields, "# Retry record\n"))
    return {"path": str(destination), "prerequisite": prerequisite, **state}


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("inspect")
    action.add_argument("record")
    action.add_argument("prerequisite")
    action.set_defaults(handler=inspect)
    action = actions.add_parser("record")
    action.add_argument("record")
    action.add_argument("prerequisite")
    action.add_argument("--assignment", required=True)
    action.add_argument("--attempt", type=int, required=True)
    action.add_argument("--disposition", choices=_DISPOSITIONS, required=True)
    action.add_argument("--authorizer")
    action.add_argument("--model")
    action.add_argument("--expected")
    action.add_argument("--prior-model")
    action.add_argument("--seat", choices=_lanes.WORKER_SEATS,
                        help="For an upgrade or retention: the seat of the lane it reserves (dispatch inspect reports it)")
    action.add_argument("--actual-model")
    action.add_argument("--reason")
    action.add_argument("--policy")
    action.set_defaults(handler=record)
    from ._reset import register
    register(actions)
