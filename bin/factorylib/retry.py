"""Inspect and record immutable retry decisions for a pinned run."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re

from ._layout import layout
from ._records import publish, render
from .core import Failure, component, load_note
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
        fields, _ = load_note(path)
        if (fields.get("prerequisite") != prerequisite or fields.get("sequence") != sequence):
            raise Failure("retry_invalid", "Retry ledger sequence or prerequisite is inconsistent")
        if (fields.get("disposition") not in ("stalled", "resolved", "upgraded", "unknown", "prepared") or
                not isinstance(fields.get("assignment"), str) or type(fields.get("attempt")) is not int or
                fields["attempt"] < 1):
            raise Failure("retry_invalid", "Retry ledger contains an invalid record")
        records.append(fields)
    return records


def _state(records):
    stalls = upgrades = 0
    pending = None
    settled = set()
    for item in records:
        disposition = item["disposition"]
        key = item["assignment"], item["attempt"]
        if key in settled or (pending and key != (pending["assignment"], pending["attempt"])):
            raise Failure("retry_held", "Settle the exact pending attempt; settled identities cannot be reused")
        if disposition == "upgraded":
            if pending or stalls < 2 or upgrades:
                raise Failure("upgrade_not_allowed", "One upgrade is allowed after two stalls and before resolution")
            upgrades += 1
            pending = item
        elif disposition == "prepared":
            if not pending or pending["disposition"] != "upgraded" or not item.get("dispatch"):
                raise Failure("retry_duplicate", "Upgrade was not reserved or is already dispatched")
            pending = {**pending, **item}
        elif disposition == "unknown":
            if pending and pending["disposition"] == "unknown":
                raise Failure("retry_duplicate", "Ambiguity already recorded")
            pending = {**(pending or {}), **item}
        else:
            if disposition == "stalled":
                if stalls >= 2 and not pending:
                    raise Failure("retry_halted", "Two stalls require a materially different action or resolution")
                stalls += 1
            else:
                stalls = upgrades = 0
            settled.add(key)
            pending = None
    unknown = bool(pending and pending["disposition"] == "unknown")
    return {"consecutiveStalls": stalls, "upgradesUsed": upgrades, "unknown": unknown,
            "haltEquivalent": stalls >= 2, "held": bool(pending), "pending": pending}


@contextmanager
def dispatch_slot(root, prerequisite, assignment, attempt, dispatch, *, preparing=True):
    directory = root / "retries" / component(prerequisite)
    with _lock(directory, create=preparing):
        records = _records(directory, prerequisite)
        state = _state(records)
        pending = state["pending"]
        if pending:
            if (state["unknown"] or (pending["assignment"], pending["attempt"]) != (assignment, attempt)
                    or pending.get("dispatch", dispatch) != dispatch):
                raise Failure("retry_held", "A different or ambiguous upgrade attempt is pending")
            if "dispatch" not in pending:
                if not preparing:
                    raise Failure("retry_held", "Upgrade not prepared for this dispatch")
                sequence = len(records) + 1
                fields = dict(sequence=sequence, prerequisite=prerequisite, assignment=assignment,
                              attempt=attempt, disposition="prepared", dispatch=dispatch)
                publish(directory / f"record-{sequence:06}.md", render(fields, "# Upgrade dispatch\n"))
        elif state["haltEquivalent"] or any((r["assignment"], r["attempt"]) == (assignment, attempt) for r in records):
            raise Failure("retry_halted", "Prerequisite halted or attempt already settled")
        yield pending and pending["model"]


def inspect(args):
    prerequisite = component(args.prerequisite)
    root = _root(args.record, args.root)
    directory = root / "retries" / prerequisite
    parent = directory.parent
    if parent.is_symlink():
        raise Failure("unsafe_path", "Retry ledger parent is a symlink")
    if not directory.exists() and not directory.is_symlink() and (not parent.exists() or parent.is_dir()):
        records = []
    else:
        with _lock(directory):
            records = _records(directory, prerequisite)
    return {"prerequisite": prerequisite, "records": records, **_state(records)}


def record(args):
    prerequisite, assignment = component(args.prerequisite), component(args.assignment)
    if args.attempt < 1:
        raise Failure("invalid_attempt", "Attempt must be positive")
    upgraded = args.disposition == "upgraded"
    if upgraded and not all(value and value.strip() for value in
                            (args.authorizer, args.model, args.expected, args.prior_model, args.reason, args.policy)):
        raise Failure("upgrade_fields_required", "Record authorizer, policy, prior and intended models, reason and expected result")
    # JavaScript also treats the byte-order mark as whitespace at launch.
    if upgraded and not re.fullmatch(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f\ufeff]+', args.model):
        raise Failure("invalid_model", "Reserve an exact provider/model")
    root = _root(args.record, args.root)
    directory = root / "retries" / prerequisite
    with locked(root), _lock(directory, create=True):
        records = _records(directory, prerequisite)
        pending = _state(records)["pending"]
        fields = {
            "sequence": len(records) + 1, "prerequisite": prerequisite,
            "assignment": assignment, "attempt": args.attempt, "disposition": args.disposition,
        }
        if upgraded:
            fields.update(authorizer=args.authorizer.strip(), model=args.model.strip(), expected=args.expected.strip(),
                          prior_model=args.prior_model.strip(), policy=args.policy.strip(), reason=args.reason.strip())
        if args.actual_model and args.actual_model.strip():
            fields["actual_model"] = args.actual_model.strip()
        if pending and pending.get("model") and args.disposition in ("resolved", "stalled") and not fields.get("actual_model"):
            raise Failure("upgrade_fields_required", "Record the verified actual model on settlement")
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
    action.add_argument("--disposition", choices=("stalled", "resolved", "upgraded", "unknown"), required=True)
    action.add_argument("--authorizer")
    action.add_argument("--model")
    action.add_argument("--expected")
    action.add_argument("--prior-model")
    action.add_argument("--actual-model")
    action.add_argument("--reason")
    action.add_argument("--policy")
    action.set_defaults(handler=record)
