"""Inspect and record immutable retry decisions for a pinned run."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re

from .._layout import layout, validation_pass
from .._records import publish, render
from ..core import Failure, component, resource
from ..delivery.retry import read_retry_record
from ..delivery.round import locked


_STALL_LIMIT = 2
_DISPOSITIONS = ("stalled", "resolved", "upgraded", "retained", "unknown", "strategy")
_MODEL_ID = re.compile(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f\ufeff]+')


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
        if path.name != f"record-{sequence:06}.md" or path.is_symlink() or not path.is_file():
            raise Failure("retry_invalid", "Retry ledger has an invalid path or sequence")
        fields, _ = read_retry_record(path)
        if (fields.get("prerequisite") != prerequisite or fields.get("sequence") != sequence):
            raise Failure("retry_invalid", "Retry ledger sequence or prerequisite is inconsistent")
        if (fields.get("disposition") not in (*_DISPOSITIONS, "prepared", "reset") or
                not isinstance(fields.get("assignment"), str) or type(fields.get("attempt")) is not int or
                fields["attempt"] < 1):
            raise Failure("retry_invalid", "Retry ledger contains an invalid record")
        if fields["disposition"] == "reset":
            from ._reset import verify_event
            verify_event(directory, fields, records)
        records.append(fields)
    return records


def _state(records):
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
        halted = (stalls if legacy else round_stalls) >= _STALL_LIMIT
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
            if not isinstance(retained, str) or not _MODEL_ID.fullmatch(retained):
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
    halted = round_stalls >= _STALL_LIMIT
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
            actions.append("retain" if current > 1 and retained == _upgrade_model() else "upgrade")
    else:
        actions = ["repair", "narrow", "continue", "replace", "ask"]
    return {"round": current, "roundStalls": round_stalls, "historicalStrategies": historical_strategies,
            "consecutiveStalls": stalls, "upgradesUsed": upgrades, "unknown": unknown,
            "haltEquivalent": halted, "held": bool(pending), "pending": pending,
            "historicalUpgrades": historical_upgrades, "totalStalls": total_stalls, "strategiesUsed": strategies,
            "retainedModel": retained, "actions": actions, "exhausted": exhausted}


@contextmanager
def dispatch_slot(root, prerequisite, assignment, attempt, dispatch, *, preparing=True, progress=False):
    """Admit verified progress only at prepare; bind it for subsequent inspection/reservation."""
    directory = root / "retries" / component(prerequisite)
    with _lock(directory, create=preparing):
        records = _records(directory, prerequisite)
        state = _state(records)
        pending = state["pending"]
        verified_progress = False
        if pending:
            if (state["unknown"] or (pending["assignment"], pending["attempt"]) != (assignment, attempt)
                    or pending.get("dispatch", dispatch) != dispatch):
                raise Failure("retry_held", "A different or ambiguous retry attempt is pending")
            if "dispatch" not in pending:
                if not preparing:
                    raise Failure("retry_held", "Retry not prepared for this dispatch")
        elif any((r["assignment"], r["attempt"]) == (assignment, attempt) for r in records):
            raise Failure("retry_halted", "Attempt already recorded")
        elif state["haltEquivalent"]:
            if not (preparing and progress is True):
                raise Failure("retry_halted", "Prerequisite halted; reserve another strategy or verify progress")
            verified_progress = True
        if verified_progress or (pending and "dispatch" not in pending):
            sequence = len(records) + 1
            fields = dict(sequence=sequence, prerequisite=prerequisite, assignment=assignment,
                          attempt=attempt, disposition="prepared", dispatch=dispatch)
            if verified_progress:
                fields.update(objective_history=True, verified_progress=True)
            publish(directory / f"record-{sequence:06}.md", render(fields, "# Retry dispatch\n"))
        yield state["retainedModel"]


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


def inspect(args):
    return project(_root(args.record, args.root), args.prerequisite)


def _upgrade_model():
    try:
        config = resource("bin/factory-models.json")
        return json.loads(config.read_text())["retryUpgradeModel"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Failure("upgrade_not_allowed", "Cannot read the configured upgrade model") from exc


def record(args):
    prerequisite, assignment = component(args.prerequisite), component(args.assignment)
    if args.attempt < 1:
        raise Failure("invalid_attempt", "Attempt must be positive")
    disposition = args.disposition
    reason = (args.reason or "").strip()
    expected = (args.expected or "").strip()
    if disposition in ("upgraded", "retained"):
        if not (reason and expected and all(value and value.strip() for value in
                                           (args.authorizer, args.model, args.prior_model, args.policy))):
            raise Failure("upgrade_fields_required", "Record authorizer, policy, prior and intended models, reason and expected result")
        if not _MODEL_ID.fullmatch(args.model):
            raise Failure("invalid_model", "Reserve an exact provider/model")
        if args.model != _upgrade_model() or (args.model == args.prior_model.strip()) != (disposition == "retained"):
            raise Failure("upgrade_not_allowed", "Use the configured upgrade target; retain only at the model ceiling")
    root = _root(args.record, args.root)
    directory = root / "retries" / prerequisite
    with locked(root), _lock(directory, create=True):
        records = _records(directory, prerequisite)
        fields = {
            "sequence": len(records) + 1, "prerequisite": prerequisite,
            "assignment": assignment, "attempt": args.attempt, "disposition": disposition, "objective_history": True,
        }
        if disposition in ("upgraded", "retained"):
            prior = _state(records)
            if prior["round"] > 1 and prior["retainedModel"] != args.prior_model.strip():
                raise Failure("upgrade_not_allowed", "Use the model retained from the previous round")
            fields.update(authorizer=args.authorizer.strip(), model=args.model,
                          prior_model=args.prior_model.strip(), policy=args.policy.strip())
        if reason:
            fields["reason"] = reason
        if expected:
            fields["expected"] = expected
        if args.actual_model and args.actual_model.strip():
            fields["actual_model"] = args.actual_model.strip()
        from .objective import check_settlement
        check_settlement(layout('open', args.record, '--worktree', args.root), fields, records)
        records.append(fields)
        state = _state(records)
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
    action.add_argument("--actual-model")
    action.add_argument("--reason")
    action.add_argument("--policy")
    action.set_defaults(handler=record)
    from ._reset import register
    register(actions)
