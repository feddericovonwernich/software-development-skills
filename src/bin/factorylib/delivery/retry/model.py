"""RetryBudget decisions. Pure: retry records in, the budget and its next actions out."""
import re

from ...core import Failure

STALL_LIMIT = 2
DISPOSITIONS = ("stalled", "resolved", "upgraded", "retained", "unknown", "strategy")
MODEL_ID = re.compile(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f\ufeff]+')


def budget(records, configured_model):
    """The retry budget of one prerequisite after replaying its ledger: counts, held attempt and next actions.

    Raises a Failure when a record is not allowed by the records before it. Records from releases before
    objective history replay under their own rules (ADR-006). configured_model returns the model a
    retained retry must still match; it is called only when that choice is offered.
    """
    stalls = total_stalls = round_stalls = incident_upgrades = historical_upgrades = strategies = 0
    upgrades = historical_strategies = 0
    current = 1
    retained = pending = reservation = None
    legacy = True
    settled = set()
    for item in records:
        disposition = item["disposition"]
        # Old ledgers could spend a fresh budget after each repair. Replay those decisions
        # under their original rules, but project the entire history for new decisions.
        legacy = legacy and not item.get("objective_history") and disposition != "strategy"
        halted = (stalls if legacy else round_stalls) >= STALL_LIMIT
        if disposition == "reset":
            if not (halted and upgrades and strategies and not pending and item.get("round") == current + 1):
                raise Failure("retry_invalid", "A reset must follow a settled exhausted round")
            current += 1
            stalls = round_stalls = incident_upgrades = upgrades = strategies = 0
            continue
        key = item["assignment"], item["attempt"]
        if key in settled or (pending and key != (pending["assignment"], pending["attempt"])):
            raise Failure("retry_held", "Settle the exact pending attempt; settled identities cannot be reused")
        if disposition in ("upgraded", "retained"):
            if pending or not halted or (incident_upgrades if legacy else upgrades):
                raise Failure("upgrade_not_allowed", "Only one capability reservation is allowed per round after two stalls")
            if disposition == "retained" and (current == 1 or not retained or item.get("model") != retained):
                raise Failure("upgrade_not_allowed", "Only retain the verified model after an approved reset")
            retained = item.get("model")
            if not isinstance(retained, str) or not MODEL_ID.fullmatch(retained):
                raise Failure("invalid_model", "Upgrade history must bind an exact provider/model")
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
                pending = reservation = item
            elif pending and pending["disposition"] in ("upgraded", "retained", "strategy") and item.get("dispatch"):
                pending = {**pending, **item}
            else:
                raise Failure("retry_duplicate", "Retry was not reserved or is already dispatched")
        elif disposition == "unknown":
            if pending and pending["disposition"] == "unknown":
                raise Failure("retry_duplicate", "Ambiguity already recorded")
            pending = {**(pending or {}), **item}
        else:
            if not legacy and reservation and retained:
                if not item.get("actual_model"):
                    raise Failure("upgrade_fields_required", "Record the verified actual model on settlement")
                if item["actual_model"] != retained:
                    raise Failure("actual_model_mismatch", "Settlement requires the verified model bound to this retry")
            if disposition == "stalled":
                if halted and not (pending if legacy else reservation):
                    raise Failure("retry_halted", "Two stalls require a materially different action")
                stalls += 1
                total_stalls += 1
                round_stalls += 1
            else:
                stalls = incident_upgrades = 0
            settled.add(key)
            pending = reservation = None

    unknown = bool(pending and pending["disposition"] == "unknown")
    halted = round_stalls >= STALL_LIMIT
    exhausted = halted and not pending and bool(upgrades and strategies)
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
            actions.append("retain" if current > 1 and retained == configured_model() else "upgrade")
    else:
        actions = ["repair", "narrow", "continue", "replace", "ask"]
    return {"round": current, "roundStalls": round_stalls, "historicalStrategies": historical_strategies,
            "consecutiveStalls": stalls, "upgradesUsed": upgrades, "unknown": unknown,
            "haltEquivalent": halted, "held": bool(pending), "pending": pending,
            "historicalUpgrades": historical_upgrades, "totalStalls": total_stalls, "strategiesUsed": strategies,
            "retainedModel": retained, "actions": actions, "exhausted": exhausted}
