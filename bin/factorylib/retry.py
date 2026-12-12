"""Inspect and record immutable retry decisions for a pinned run."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

from ._layout import layout
from ._records import publish, render
from .core import Failure, component, load_note


@contextmanager
def _lock(directory, create=False):
    if create:
        parent = directory.parent
        if parent.is_symlink():
            raise Failure("unsafe_path", "Retry record parent is a symlink")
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
        if (fields.get("disposition") not in ("stalled", "resolved", "upgraded", "unknown") or
                not isinstance(fields.get("assignment"), str) or type(fields.get("attempt")) is not int or
                fields["attempt"] < 1):
            raise Failure("retry_invalid", "Retry ledger contains an invalid record")
        records.append(fields)
    return records


def _state(records):
    stalls = upgrades = 0
    unknown = False
    for item in records:
        disposition = item["disposition"]
        if disposition == "resolved":
            stalls = upgrades = 0
            unknown = False
        elif disposition == "stalled":
            stalls += 1
        elif disposition == "upgraded":
            upgrades += 1
        elif disposition == "unknown":
            unknown = True
    return {"consecutiveStalls": stalls, "upgradesUsed": upgrades, "unknown": unknown,
            "haltEquivalent": stalls >= 2, "held": unknown}


def inspect(args):
    prerequisite = component(args.prerequisite)
    root = _root(args.record, args.root)
    directory = root / "retries" / prerequisite
    parent = directory.parent
    if parent.is_symlink():
        raise Failure("unsafe_path", "Retry ledger parent is a symlink")
    if not parent.exists() and not directory.exists():
        records = []
    elif not directory.exists():
        raise Failure("retry_invalid", "Retry ledger parent exists without its prerequisite directory")
    else:
        with _lock(directory):
            records = _records(directory, prerequisite)
    return {"prerequisite": prerequisite, "records": records, **_state(records)}


def record(args):
    prerequisite, assignment = component(args.prerequisite), component(args.assignment)
    if args.attempt < 1:
        raise Failure("invalid_attempt", "Attempt must be positive")
    upgraded = args.disposition == "upgraded"
    if upgraded and not all(value and value.strip() for value in (args.authorizer, args.model, args.expected)):
        raise Failure("upgrade_fields_required", "Upgraded retries require authorizer, intended model, and falsifiable expected result")
    if args.disposition != "resolved" and args.disposition != "unknown" and args.disposition != "stalled" and not upgraded:
        raise Failure("invalid_disposition", "Unknown retry disposition")
    root = _root(args.record, args.root)
    directory = root / "retries" / prerequisite
    with _lock(directory, create=True):
        records = _records(directory, prerequisite)
        state = _state(records)
        if state["unknown"] and args.disposition != "resolved":
            raise Failure("retry_held", "Unknown attempt state must be reconciled before another retry")
        if any(item.get("assignment") == assignment and item.get("attempt") == args.attempt for item in records):
            raise Failure("retry_duplicate", "Assignment and attempt are already recorded for this prerequisite")
        if args.disposition == "stalled" and state["consecutiveStalls"] >= 2:
            raise Failure("retry_halted", "Two stalls require a materially different action or resolution")
        if upgraded and (state["consecutiveStalls"] < 2 or state["upgradesUsed"]):
            raise Failure("upgrade_not_allowed", "One authorized upgrade is allowed only after two stalls and before resolution")
        fields = {
            "sequence": len(records) + 1, "prerequisite": prerequisite,
            "assignment": assignment, "attempt": args.attempt, "disposition": args.disposition,
        }
        if upgraded:
            fields.update(authorizer=args.authorizer.strip(), model=args.model.strip(), expected=args.expected.strip())
        destination = directory / f"record-{len(records) + 1:06}.md"
        publish(destination, render(fields, "# Retry record\n"))
        records.append(fields)
    return {"path": str(destination), "prerequisite": prerequisite, **_state(records)}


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
    action.set_defaults(handler=record)
