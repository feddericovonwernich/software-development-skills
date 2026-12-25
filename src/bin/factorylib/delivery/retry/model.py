"""RetryBudget decisions. Pure: retry records in, the budget and its next actions out."""
import re

from ...core import Failure
from ..assignment import REVIEW_LANES, REVIEW_MODES, REVIEWER_SEATS

STALL_LIMIT = 2
DISPOSITIONS = ("stalled", "resolved", "upgraded", "retained", "unknown", "strategy")
# An exact model id: OMP's `provider/model`, or a Claude Code id (runtime/_claude.MODEL; ADR-034).
MODEL_ID = re.compile(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f\ufeff]+|claude-[a-z0-9]+(?:[-.][a-z0-9]+)*')


def contextual_lane(lane):
    """Whether lane names one contextual review lane, {gate, scope, role}: the only lane whose capability slot can be
    out of reach, of its continuing original reviewer (ADR-035), so its reset may record capability: unreachable."""
    return (isinstance(lane, dict) and lane.keys() == {"gate", "scope", "role"}
            and all(isinstance(value, str) and value for value in lane.values())
            and REVIEW_MODES.get(lane["role"]) == "contextual")


def budget(records, configured_model):
    """The retry budget of one prerequisite after replaying its ledger: counts, held attempt and next actions.

    Raises a Failure when a record is not allowed by the records before it. Records from releases before
    objective history replay under their own rules (ADR-006). configured_model(model) returns the upgrade target
    for the harness `model` runs on, or None when the map names none; it is called only to offer a choice.

    A capability reservation binds the seat it was reserved for (ADR-034): `retainedSeat` is that seat, None for
    a reservation from before seats were bound. A lane that already runs its upgrade target retains it, in any
    round: `retry record` checks that target when it records the reservation; replay checks only the record.
    """
    stalls = total_stalls = round_stalls = incident_upgrades = historical_upgrades = strategies = 0
    upgrades = historical_strategies = 0
    current = 1
    retained = retained_seat = pending = reservation = None
    # The attempt the round's latest settlement resolved, while no later settlement or reset replaced it (#187).
    resolved = None
    # The seat and model the pending attempt's preparation bound, when that preparation records them (ADR-034).
    prepared = None
    legacy = True
    settled = set()
    for item in records:
        disposition = item["disposition"]
        # Old ledgers could spend a fresh budget after each repair. Replay those decisions
        # under their original rules, but project the entire history for new decisions.
        legacy = legacy and not item.get("objective_history") and disposition != "strategy"
        halted = (stalls if legacy else round_stalls) >= STALL_LIMIT
        if disposition == "reset":
            # A review lane whose capability slot cannot reach its continuing original reviewer is exhausted once its
            # strategy is spent: its reset names the lane and records so, as the owner approved it (#185).
            spent = upgrades or (item.get("capability") == "unreachable" and contextual_lane(item.get("lane")))
            if not (spent and strategies and not pending and item.get("round") == current + 1):
                raise Failure("retry_invalid", "A reset must follow a settled exhausted round")
            current += 1
            stalls = round_stalls = incident_upgrades = upgrades = strategies = 0
            resolved = None
            continue
        key = item["assignment"], item["attempt"]
        if key in settled or (pending and key != (pending["assignment"], pending["attempt"])):
            raise Failure("retry_held", "Settle the exact pending attempt; settled identities cannot be reused")
        if disposition in ("upgraded", "retained"):
            if pending or not halted or (incident_upgrades if legacy else upgrades):
                raise Failure("upgrade_not_allowed", "Only one capability reservation is allowed per round after two stalls")
            if disposition == "retained" and not _retains(item, current, retained, retained_seat):
                raise Failure("upgrade_not_allowed", "Only retain the verified model after an approved reset, "
                                                     "or the upgrade target the lane already runs")
            retained, retained_seat = item.get("model"), item.get("seat")
            if not isinstance(retained, str) or not MODEL_ID.fullmatch(retained):
                raise Failure("invalid_model", "Upgrade history must bind an exact model id")
            incident_upgrades += 1
            upgrades += 1
            historical_upgrades += disposition == "upgraded"
            pending = reservation = item
        elif disposition == "strategy":
            if not all(isinstance(item.get(key), str) and item[key].strip() for key in ("reason", "expected")):
                raise Failure("strategy_fields_required", "Record the materially different action and its expected result")
            if pending or not halted or strategies:
                raise Failure("strategy_not_allowed", "Only one different strategy is allowed per round after two stalls")
            strategies += 1
            historical_strategies += 1
            pending = reservation = item
        elif disposition == "prepared":
            if item.get("verified_progress") is True and not pending and halted and item.get("dispatch"):
                # A reviewer's progress follows the resolution it names (ADR-041); an objective's names none.
                if (("resolution" in item or item.get("seat") in REVIEWER_SEATS)
                        and not _follows(item.get("resolution"), resolved)):
                    raise Failure("retry_invalid", "A review's verified progress follows the resolution it names")
                pending = reservation = item
            elif pending and pending["disposition"] in ("upgraded", "retained", "strategy") and item.get("dispatch"):
                # A preparation that records its seat binds the reserved seat and, for a capability reservation,
                # the reserved model, as admit_dispatch checked (ADR-034); older preparations replay as they did.
                if "seat" in item and (pending.get("seat", item["seat"]) != item["seat"] or (
                        pending["disposition"] != "strategy" and item.get("model") != pending.get("model"))):
                    raise Failure("retry_invalid", "A preparation must bind the reserved seat and model")
                if item.get("continuation") and pending["disposition"] != "strategy":
                    raise Failure("retry_invalid", "A capability reservation starts a fresh session (ADR-035)")
                # The reservation's kind survives its preparation: a capability starts a fresh session (ADR-035).
                pending = reservation = {**pending, **item, "kind": pending.get("kind", pending["disposition"])}
            else:
                raise Failure("retry_duplicate", "Retry was not reserved or is already dispatched")
            if "seat" in item:
                # The route it bound: a preparation from before routes were recorded leaves it unknown (None).
                prepared = {"seat": item["seat"], "model": item.get("model"), "continuation": item.get("continuation")}
        elif disposition == "unknown":
            if pending and pending["disposition"] == "unknown":
                raise Failure("retry_duplicate", "Ambiguity already recorded")
            pending = {**(pending or {}), **item}
        else:
            # A settlement reports the model its preparation bound (ADR-034); one prepared before preparations
            # recorded it reports the retained model.
            if prepared is not None:
                required = prepared["model"]
            else:
                required = retained if reservation and reservation.get("seat") in (None, retained_seat) else None
            if not legacy and reservation and required:
                if not item.get("actual_model"):
                    raise Failure("upgrade_fields_required", "Record the verified actual model on settlement")
                if item["actual_model"] != required:
                    raise Failure("actual_model_mismatch", "Settlement requires the verified model bound to this retry")
            if disposition == "stalled":
                if halted and not (pending if legacy else reservation):
                    raise Failure("retry_halted", "Two stalls require a materially different action")
                stalls += 1
                total_stalls += 1
                round_stalls += 1
            else:
                stalls = incident_upgrades = 0
            # Only an attempt the halted budget admitted resolves it: its reservation or verified progress, with the
            # dispatch it was prepared for. An attempt dispatched before the halt never does (ADR-041).
            resolved = ({"assignment": item["assignment"], "attempt": item["attempt"], "dispatch": reservation["dispatch"]}
                        if disposition == "resolved" and reservation and reservation.get("dispatch") else None)
            settled.add(key)
            pending = reservation = prepared = None

    unknown = bool(pending and pending["disposition"] == "unknown")
    halted = round_stalls >= STALL_LIMIT
    # A strategy requires a halted round; only a reset clears its stalls and strategy together.
    exhausted = not pending and bool(upgrades and strategies)
    if unknown:
        actions = ["hold", "reconcile", "ask"]
    elif pending:
        actions = ["continue", "hold"]
    elif exhausted:
        actions = ["ask", "exhausted"]
    elif halted:
        actions = ["repair", "ask"]
        if not strategies:
            actions += ["narrow", "replace"]
        if not upgrades:
            actions.append("retain" if current > 1 and retained == configured_model(retained) else "upgrade")
    else:
        actions = ["repair", "narrow", "continue", "replace", "ask"]
    return {"round": current, "roundStalls": round_stalls, "historicalStrategies": historical_strategies,
            "consecutiveStalls": stalls, "upgradesUsed": upgrades, "unknown": unknown,
            "haltEquivalent": halted, "held": bool(pending), "pending": pending,
            "historicalUpgrades": historical_upgrades, "totalStalls": total_stalls, "strategiesUsed": strategies,
            "retainedModel": retained, "retainedSeat": retained_seat, "preparedBinding": prepared,
            "resolvedAttempt": resolved, "actions": actions, "exhausted": exhausted}


def review_resolution(state, accepted):
    """The resolution a halted review lane's next dispatch follows as verified progress (#187, ADR-041), or None.

    The round's latest settlement resolved the attempt the halted budget admitted (resolvedAttempt), and that exact
    dispatch's verdict of this lane was accepted: the lane's next review is a new obligation, after the materially
    different action worked, not another equivalent stalled launch. accepted: the (assignment, attempt, dispatch) of
    this lane's accepted verdicts under the prerequisite. The round's counts and reservations stay spent, and each
    resolution admits one dispatch: that dispatch's settlement replaces it.
    """
    resolved = state.get("resolvedAttempt")
    if (state["haltEquivalent"] and not state["held"] and resolved
            and (resolved["assignment"], resolved["attempt"], resolved["dispatch"]) in accepted):
        return resolved
    return None


def check_resolution(state, accepted):
    """Refuse a pending preparation whose named resolution no longer admits it: the work it was prepared for is not
    required any more (ADR-049). accepted is what review_resolution reads."""
    named = (state["pending"] or {}).get("resolution")
    if named and (named["assignment"], named["attempt"], named["dispatch"]) not in accepted:
        raise Failure("dispatch_stale", "The work this dispatch was prepared for is no longer required; settle it as "
                                        "never launched and record its attempt")


def _follows(named, resolved):
    """Whether a preparation's named resolution is exactly the budget's resolved attempt, field for field."""
    return (resolved is not None and isinstance(named, dict) and set(named) == set(resolved)
            and type(named.get("attempt")) is int and named == resolved)


def _retains(item, current, retained, retained_seat):
    """Whether a `retained` record keeps a model it may: the model retained from an earlier round for its seat, or
    the model its lane ran, which `retry record` verified when it recorded it (after a reservation without a seat,
    whether that model reached the seat depended on its harness then). A record without a seat (before ADR-034)
    retains only after a reset."""
    seat = item.get("seat")
    if seat is None:
        return current > 1 and bool(retained) and item.get("model") == retained
    if current > 1 and retained and retained_seat == seat:
        return item.get("model") == retained
    return item.get("model") == item.get("prior_model")


def seat_model(state, seat, runs_on):
    """The model a dispatch of `seat` runs under this budget, or None for the seat's configured model.

    A capability reservation binds its seat (ADR-034), so its model never reaches another seat's lane. One recorded
    before seats were bound reaches every seat whose harness runs it: runs_on(seat, model) says whether it does.
    While an attempt is prepared, its seat runs the model the preparation bound.
    """
    binding = state.get("preparedBinding")
    if binding is not None and binding["seat"] == seat:
        # The prepared attempt keeps the model its preparation bound, whatever the map says now: an interrupted
        # preparation resumes with it, and the launch checks it against the seat's lane.
        return binding["model"]
    pending = state.get("pending") or {}
    if binding is None and "dispatch" in pending and "seat" not in pending:
        # A preparation from before preparations recorded their seat settles on the retained model, so its dispatch
        # keeps it on any seat, and the launch refuses a lane that cannot run it rather than dropping it.
        return state["retainedModel"]
    model = state["retainedModel"]
    if not model:
        return None
    bound = state.get("retainedSeat")
    if bound is not None:
        return model if bound == seat else None
    return model if runs_on(seat, model) else None


def check_ledger_path(name, sequence, regular):
    """Whether the ledger file at this sequence has its expected name and is a regular file."""
    if name != f"record-{sequence:06}.md" or not regular:
        raise Failure("retry_invalid", "Retry ledger has an invalid path or sequence")


def check_ledger_record(fields, prerequisite, sequence):
    """Whether a parsed ledger record belongs at this place of this prerequisite's ledger and is well formed."""
    if (fields.get("prerequisite") != prerequisite or fields.get("sequence") != sequence):
        raise Failure("retry_invalid", "Retry ledger sequence or prerequisite is inconsistent")
    if (fields.get("disposition") not in (*DISPOSITIONS, "prepared", "reset") or
            not isinstance(fields.get("assignment"), str) or type(fields.get("attempt")) is not int or
            fields["attempt"] < 1 or not isinstance(fields.get("seat", ""), (str, type(None)))):
        raise Failure("retry_invalid", "Retry ledger contains an invalid record")


def admit_dispatch(prerequisite, records, state, assignment, attempt, dispatch, *, preparing, progress, seat,
                   model=None, continuation=False, resolution=None, registered=None):
    """Whether this dispatch may take the attempt's retry slot, and the prepared record to append (None if none).

    state is the budget of records. Verified progress is admitted only while preparing a halted
    prerequisite; a reserved retry is bound to its dispatch at preparation, which must run the seat it reserved and
    the model it reserved. model is the model this dispatch of seat runs under the budget (seat_model), None for its
    configured one; the prepared record keeps both, and its settlement reports that model (ADR-034).

    A continuation of a live contextual reviewer (ADR-035) keeps its session and model: it never spends a capability
    reservation, which starts a fresh session. A preparation binds whether it continues, and is resumed only on
    that route.

    resolution is review_resolution's answer for a review lane: like an objective's verified progress, it admits the
    preparation of a halted prerequisite, and the prepared record names it, so replay checks it (#187). Like a
    reservation, it names an attempt no round registered (check_new_identity; registered() says whether one did).
    """
    pending = state["pending"]
    verified_progress = False
    if pending:
        if (state["unknown"] or (pending["assignment"], pending["attempt"]) != (assignment, attempt)
                or pending.get("dispatch", dispatch) != dispatch):
            raise Failure("retry_held", "A different or ambiguous retry attempt is pending")
        if pending.get("seat", seat) != seat:
            raise Failure("retry_held", f"The reserved retry is for seat {pending['seat']}, not {seat}; prepare it "
                                        "for the lane it was reserved for")
        binding = state.get("preparedBinding")
        if ("dispatch" in pending and binding is not None and binding.get("continuation") is not None
                and binding["continuation"] != continuation):
            raise Failure("retry_held", "This attempt was prepared as "
                                        + ("a continuation" if binding.get("continuation") else "a fresh session")
                                        + "; settle it as never launched and prepare another attempt")
        if continuation and pending.get("kind", pending["disposition"]) in ("upgraded", "retained"):
            raise Failure("model_mismatch", "A capability reservation starts a fresh session; the live original "
                                            "reviewer continues on its own model and takes no capability reservation "
                                            "(ADR-035). Settle this attempt and follow the lane's retry or owner route")
        if (preparing and "dispatch" not in pending and pending["disposition"] in ("upgraded", "retained")
                and model != pending.get("model")):
            raise Failure("retry_held", f"Seat {seat} does not run the reserved model {pending.get('model')}; prepare "
                                        "it for a lane whose harness runs that model")
        if "dispatch" not in pending:
            if not preparing:
                raise Failure("retry_held", "Retry not prepared for this dispatch")
    elif any((r["assignment"], r["attempt"]) == (assignment, attempt) for r in records):
        raise Failure("retry_halted", "Attempt already recorded")
    elif state["haltEquivalent"]:
        if not (preparing and (progress is True or resolution)):
            raise Failure("retry_halted", "Prerequisite halted; reserve another strategy or verify progress. Where "
                                          "objective inspect reports resetAvailable, the owner can renew the budget")
        if progress is not True:
            check_new_identity(registered, "Prepare verified progress for a new assignment or attempt")
        verified_progress = True
    if verified_progress or (pending and "dispatch" not in pending):
        fields = dict(sequence=len(records) + 1, prerequisite=prerequisite, assignment=assignment,
                      attempt=attempt, disposition="prepared", dispatch=dispatch, seat=seat)
        if model:
            fields["model"] = model
        fields["continuation"] = bool(continuation)
        if verified_progress:
            fields.update(objective_history=True, verified_progress=True)
            if resolution and progress is not True:
                fields["resolution"] = dict(resolution)
        return fields
    return None


RESERVATIONS = ("upgraded", "retained", "strategy")


def check_new_identity(registered, message):
    """A reservation, or a review's verified progress, takes a new attempt: an identity some round already registered
    would let that registration settle it (ADR-035, ADR-041). registered() reads whether one did, only when asked."""
    if registered is not None and registered():
        raise Failure("assignment_reused", message)


def governed(registrations):
    """What one prerequisite's budget governs: the lanes and the (gate, scope) decisions dispatched under it.

    registrations are the round ledger entries registered under the prerequisite, with their gate and scope.
    """
    lanes = sorted({item["role"] for item in registrations})
    decisions = []
    for item in registrations:
        decision = {"gate": item["gate"], "scope": item["scope"]}
        if decision not in decisions:
            decisions.append(decision)
    return {"lanes": lanes, "governs": decisions}


def registration(dispatch, prerequisite, assignment, attempt):
    """One registration's exact identity: its dispatch path, prerequisite, assignment and attempt."""
    return dispatch, prerequisite, assignment, attempt


def interrupted_preparation(pending, fields, registered, *, superseded=False):
    """Whether fields settle a pending attempt that never launched (ADR-035): a preparation whose exact registration
    (registration()) is not in registered, or, on a superseded key (one that governs no lane), a reservation never
    prepared. Launch needs that registration; callers hold the delivery lock, which a preparation holds until it
    registers. registered: the delivery's registrations, as registration() tuples."""
    pending = pending or {}
    if (pending.get("assignment"), pending.get("attempt")) != (fields["assignment"], fields["attempt"]):
        return False
    if pending.get("dispatch"):
        return registration(pending["dispatch"], fields["prerequisite"], fields["assignment"],
                            fields["attempt"]) not in registered
    return superseded and pending.get("disposition") in RESERVATIONS


def check_registered(fields, registrations, dispatched, *, interrupted=False):
    """Refuse a new retry record for an attempt its prerequisite does not dispatch, or a reviewer's verdict as a stall.

    registrations are the ledger entries with the record's assignment and attempt, under any prerequisite,
    each with its role and whether its outcome was accepted; dispatched are the entries registered under
    the record's prerequisite. An attempt dispatched under another prerequisite is refused. A settlement of a
    prerequisite that dispatches attempts needs this one among them; a reservation precedes its dispatch.
    A rejected review is not a producer stall (ADR-017): an accepted verdict is never stalled. New records
    only: the ledger's history replays under its own rules (ADR-006). An attempt that never launched (interrupted) is
    retired as a stall and nothing else, whatever its identity's other registrations.
    """
    if interrupted:
        if fields["disposition"] != "stalled":
            raise Failure("retry_unregistered", "An attempt that never launched is retired only as a stall")
        return
    mine = [item for item in registrations if item["prerequisite"] == fields["prerequisite"]]
    if registrations and not mine:
        raise Failure("retry_unregistered", "The attempt is dispatched under another prerequisite")
    if not mine and dispatched and fields["disposition"] not in RESERVATIONS:
        raise Failure("retry_unregistered", "Record retries only for an attempt dispatched under this prerequisite")
    if fields["disposition"] == "stalled" and any(item["role"] in REVIEW_LANES and item["accepted"] for item in mine):
        raise Failure("review_not_stall", "A rejected review is not a stall: record the disposition of its verdict "
                                          "with review dispose")


def check_record_request(attempt, disposition, reason, expected, authorizer, model, prior_model, policy, seat,
                         configured_model):
    """Whether `retry record` may record this disposition, before its ledger is read.

    reason and expected are already stripped. configured_model(prior_model) returns the configured upgrade target
    of the reserved seat's lane, which ran prior_model; it is called only for an upgrade or retention whose fields
    are complete, and raises a Failure when the prior model cannot have run on that lane.
    """
    if attempt < 1:
        raise Failure("invalid_attempt", "Attempt must be positive")
    if disposition in ("upgraded", "retained"):
        if not (reason and expected and all(value and value.strip() for value in
                                           (authorizer, model, prior_model, policy, seat))):
            raise Failure("upgrade_fields_required", "Record authorizer, policy, seat, prior and intended models, "
                                                     "reason and expected result")
        if not MODEL_ID.fullmatch(model) or not MODEL_ID.fullmatch(prior_model.strip()):
            raise Failure("invalid_model", "Name the prior and reserved models by their exact ids")
        target = configured_model(prior_model.strip())
        if model != target:
            raise Failure("upgrade_not_allowed", f"Use the configured upgrade target of this lane, {target}")
        if (model == prior_model.strip()) != (disposition == "retained"):
            raise Failure("upgrade_not_allowed", "The lane already runs its upgrade target: reserve it as retained"
                          if disposition == "upgraded" else "Retain only the upgrade target the lane already runs")


def next_record(records, prerequisite, assignment, attempt, disposition, *, reason, expected, authorizer, model,
                prior_model, policy, actual_model, configured_model, seat=None, runs_on=None, registered=None):
    """The retry record `retry record` appends to records; an upgrade must continue the model its seat retained
    from the previous round.

    reason and expected are already stripped; the request passed check_record_request. registered() reads whether
    some round registered this assignment and attempt.
    """
    fields = {
        "sequence": len(records) + 1, "prerequisite": prerequisite,
        "assignment": assignment, "attempt": attempt, "disposition": disposition, "objective_history": True,
    }
    if disposition in ("upgraded", "retained"):
        prior = budget(records, configured_model)
        kept = seat_model(prior, seat, runs_on)
        if prior["round"] > 1 and kept and kept != prior_model.strip():
            raise Failure("upgrade_not_allowed", "Use the model retained from the previous round")
        fields.update(authorizer=authorizer.strip(), model=model, seat=seat,
                      prior_model=prior_model.strip(), policy=policy.strip())
    if reason:
        fields["reason"] = reason
    if expected:
        fields["expected"] = expected
    if actual_model and actual_model.strip():
        fields["actual_model"] = actual_model.strip()
    if disposition in RESERVATIONS:
        check_new_identity(registered, "Reserve the retry for a new assignment or attempt")
    return fields


# Resets: an owner-approved request renews an exhausted round.

def attempt_settlement(records, latest):
    """The ledger record that settles an objective's latest attempt, as its disposition requires, or None."""
    for r in reversed(records):
        if r['disposition'] == 'reset' or (r['assignment'], r['attempt']) != (latest['assignment'], latest['attempt']):
            continue
        if latest['disposition'] == 'IMPEDIMENT':
            return r if r['disposition'] == 'resolved' and r.get('reason') and r.get('expected') else None
        if latest['disposition'] == 'NO_PROGRESS':
            return r if r['disposition'] == 'stalled' else None
        return r if r['disposition'] in ('resolved', 'stalled') else None


def partial_consumed(attempts):
    """Whether partial work on the latest checkpoint already funded a continuation.

    Changing roles or reopening a dependency cannot mint another allowance.
    """
    latest = attempts[-1]
    consumed = {a.get('progress_from') for a in attempts}
    return any(a.get('step') == latest.get('step') and a['disposition'] == 'PARTIAL'
               and a['outcome_sha256'] in consumed for a in attempts[:-1])


def check_objective_settlement(fields, history, halted, effects_unknown):
    """Refuse a terminal ledger entry that would strand or miscount an accepted attempt of its objective.

    history() yields the objective attempts of the ticket; halted() says whether the ledger is
    already halt-equivalent, effects_unknown() whether an external effect is unreconciled.
    """
    if fields['disposition'] not in ('resolved', 'stalled'):
        return
    attempts = []
    for item in history():
        if item['prerequisite'] != fields['prerequisite']:
            continue
        attempts.append(item)
        if any(item[name] != fields[name] for name in ('assignment', 'attempt')):
            continue
        if item['disposition'] == 'PENDING' and item['gate'] in ('code', 'final'):
            raise Failure('objective_pending', 'Reconcile the original before recording its terminal disposition')
        if item['disposition'] == 'NO_PROGRESS' and fields['disposition'] != 'stalled':
            raise Failure('recovery_required', 'NO_PROGRESS must count against the objective stall budget')
        if item['disposition'] == 'COMPLETE' and fields['disposition'] == 'stalled':
            raise Failure('recovery_required', 'A completed checkpoint is not a stall')
        if (item['disposition'] == 'PARTIAL' and fields['disposition'] == 'resolved'
                and partial_consumed(attempts) and not halted()):
            raise Failure('recovery_required', 'Record repeated partial work on the same checkpoint as stalled')
        if item['disposition'] == 'IMPEDIMENT':
            if fields['disposition'] != 'resolved' or not fields.get('reason') or not fields.get('expected'):
                raise Failure('recovery_required', 'Record verified repair or authority with --reason and --expected')
            if effects_unknown():
                raise Failure('objective_held', 'Reconcile unknown effects before recording recovery')
