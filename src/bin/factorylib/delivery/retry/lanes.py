"""Which retry budget each lane spends, and which lanes a capability reservation can reach (ADR-035).

Each review lane, one reviewer role of one gate decision, has its own budget; these rules decide admission to a
budget at preparation and the seats a reservation may name, from the delivery's registrations.
"""
from ...core import Failure
from ..assignment import REVIEW_LANES


def _lane(row):
    return row["gate"], row["scope"], row["role"]


def current_lanes(rows):
    """Each review lane's latest registration: its prerequisite is the lane's budget now (ADR-035)."""
    latest = {}
    for row in rows:
        if row["role"] in REVIEW_LANES and row.get("prerequisite"):
            latest[_lane(row)] = row
    return latest


def governed_rows(prerequisite, rows):
    """The registrations a prerequisite governs now: its producers', and its review lanes' while they remain on it."""
    latest = current_lanes(rows)
    return [row for row in rows if row.get("prerequisite") == prerequisite
            and (row["role"] not in REVIEW_LANES or latest[_lane(row)]["prerequisite"] == prerequisite)]


def check_review_budget(lane, prerequisite, rows, seat_of, *, reserved_seat=None, pending=None):
    """Each review lane has its own retry budget (ADR-035): one reviewer role of one gate decision.

    lane is the (gate, scope, role) being prepared under prerequisite; rows are the delivery's registrations, in
    order, each with its gate, scope, role and prerequisite. A review lane keeps the prerequisite it was last
    dispatched under for the whole decision: an exhausted lane is the owner's decision. A review lane joins no
    prerequisite that governs another lane, and no producer joins one that governs a review lane.

    Cutover: a reservation recorded before ADR-035 for a seat none of the prerequisite's lanes runs now (it has had
    some; a lane that left it no longer runs there) is prepared where it was reserved (reserved_seat, the pending capability reservation's seat, prepared or not); a
    prerequisite that already governs the lane keeps it, as one shared before ADR-035 does; and it keeps the
    producers of a gate and scope it already governs, so their objective keeps its repair roles. pending(prerequisite)
    says whether a budget holds a pending attempt: the cutover does not move a lane off a budget that holds one.
    """
    lane, role = tuple(lane), lane[2]
    seat = seat_of(lane[0], role)
    under = {_lane(row) for row in rows if row.get("prerequisite") == prerequisite}
    governing = {_lane(row) for row in governed_rows(prerequisite, rows)}
    if under and reserved_seat == seat and seat not in {seat_of(other[0], other[2]) for other in governing}:
        latest = current_lanes(rows).get(lane)
        if latest and latest["prerequisite"] != prerequisite and pending and pending(latest["prerequisite"]):
            raise Failure("retry_held", f"Settle the pending attempt of {latest['prerequisite']} before the reservation "
                                        f"recorded on {prerequisite} moves the lane back there (ADR-035)")
        return
    if role in REVIEW_LANES:
        latest = current_lanes(rows).get(lane)
        if latest and latest["prerequisite"] != prerequisite:
            raise Failure("prerequisite_switched", f"The {role} review of {lane[0]} {lane[1]} retries under its own "
                                                   f"prerequisite {latest['prerequisite']} (ADR-035): dispatch it "
                                                   "there, or ask the owner once it is exhausted")
    if lane in under:
        return
    if role in REVIEW_LANES:
        others = under
    else:
        others = {other for other in under if other[2] in REVIEW_LANES}
        if any(other[2] not in REVIEW_LANES and other[:2] == lane[:2] for other in under):
            return
    if others:
        names = ', '.join(' '.join(other) for other in sorted(others))
        raise Failure("prerequisite_shared", f"Each review lane has its own retry budget (ADR-035): this prerequisite "
                                             f"governs {names}; dispatch {role} under its own")


def check_governs(prerequisite, rows):
    """Refuse a new reservation under a prerequisite whose every lane is dispatched under another now (ADR-035):
    nothing could spend it. A prerequisite that never governed a lane is unstructured, and passes."""
    if any(row.get("prerequisite") == prerequisite for row in rows) and not governed_rows(prerequisite, rows):
        raise Failure("retry_superseded", "Every lane this prerequisite governed is dispatched under another now "
                                          "(ADR-035): reserve under the lane's own prerequisite")


def governed_seats(prerequisite, rows, seat_of):
    """The seats of the lanes this prerequisite governs now (governed_rows), and the contextual series among them.

    rows are the delivery's round entries, each with its gate, scope, role and prerequisite. Returns (seats,
    series): series maps a contextual reviewer's seat to the (gate, scope) series it would continue; seats
    excludes a seat that only a contextual reviewer takes.
    """
    mine = governed_rows(prerequisite, rows)
    series = {}
    for row in mine:
        if row["role"] == "contextual-a":
            series.setdefault(seat_of(row["gate"], row["role"]), set()).add((row["gate"], row["scope"]))
    seats = {seat_of(row["gate"], row["role"]) for row in mine if row["role"] != "contextual-a"}
    return seats, series


def check_reserved_seat(seat, prerequisite, rows, seat_of, reachable):
    """Whether a capability reservation for `seat` starts a fresh session for a lane this budget governs (ADR-035).

    rows and seat_of as for governed_seats; reachable(gate, scope) is whether a capability reservation can reach the
    next dispatch of that contextual series (cli/retry.lane_reservable): False while its original continues, None
    while the series is held. The seat must be one of a governed lane. A contextual reviewer's seat is admitted when
    any of its series can take the slot, held while none can but one is unreconciled, and refused otherwise: a
    continuing session takes no retry model, and once the strategy is spent the review goes to the owner. A budget
    that governs nothing registered yet (an unstructured ledger) names any seat, but a contextual reviewer's seat
    still asks the series registered for it.
    """
    check_governs(prerequisite, rows)
    seats, series = governed_seats(prerequisite, rows, seat_of)
    if not seats and not series:
        series = {seat: {(row["gate"], row["scope"]) for row in rows
                         if row["role"] == "contextual-a" and seat_of(row["gate"], row["role"]) == seat}}
    elif seat not in seats and seat not in series:
        raise Failure("upgrade_not_allowed", f"A capability reservation is for a lane this budget governs: reserve "
                                             f"{' or '.join(sorted(seats | set(series)))}, not {seat}")
    keys = series.get(seat)
    if seat in seats or not keys:
        return
    answers = {reachable(*key) for key in sorted(keys)}
    if True in answers:
        return
    if None in answers:
        raise Failure("review_held", "Reconcile the contextual series before reserving")
    raise Failure("upgrade_not_allowed", "The original contextual reviewer continues its live session, which takes no "
                                         "retry model, so a capability reservation cannot reach it (ADR-035): continue "
                                         "it, or ask the owner once the strategy is spent")
