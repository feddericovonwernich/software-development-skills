"""Inspect and record immutable retry decisions for a pinned run."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path

from .._layout import layout, validation_pass
from .._records import publish, render
from ..core import Failure, component, resource
from ..delivery.retry import DISPOSITIONS as _DISPOSITIONS, MODEL_ID as _MODEL_ID, budget, read_retry_record
from ..delivery.round import locked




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
    return budget(records, _upgrade_model)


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
