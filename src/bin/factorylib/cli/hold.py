"""Record durable unknown-effect holds and evidence-backed resolutions."""

from pathlib import PurePosixPath

from .._layout import layout
from .._records import publish, render
from ..core import Failure, component
from ..delivery.ticket import (
    hold_effects, hold_evidence_path, hold_resolution, project_holds, read_hold_event, require_hold_authorization,
    require_new_hold, validate_hold_events,
)
from .retry import _lock, _root
from .round import locked


def _events(directory):
    events = []
    for sequence, path in enumerate(sorted(directory.iterdir()), 1):
        if path.name != f"event-{sequence:06}.md" or path.is_symlink() or not path.is_file():
            raise Failure("hold_invalid", "Hold ledger has an invalid path or sequence")
        fields, _ = read_hold_event(path)
        events.append(fields)
    _validate(events)
    return events


_validate = validate_hold_events


def _evidence(root, relative, digest):
    relative = hold_evidence_path(relative, digest)
    try:
        layout("verify", root, root.joinpath(*PurePosixPath(relative).parts), digest)
    except Failure:
        raise Failure("invalid_evidence", "Retained resolution evidence failed verification") from None
    return relative


def _verified(root):
    def verified(event):
        try:
            _evidence(root, event["evidence"], event["sha256"])
        except Failure:
            return False
        return True
    return verified


def _projection(events, root):
    return project_holds(events, _verified(root))


def _append(directory, events, fields):
    sequence = len(events) + 1
    fields["sequence"] = sequence
    events.append(fields)
    _validate(events)
    destination = directory / f"event-{sequence:06}.md"
    try:
        publish(destination, render(fields, "# Replay effect hold\n"))
    except FileExistsError:
        raise Failure("hold_collision", "Hold event already exists") from None
    return destination


def record(args):
    attempt = component(args.attempt)
    effects = hold_effects(args.effect)
    root = _root(args.record, args.root)
    directory = root / "holds"
    with locked(root), _lock(directory, create=True):
        events = _events(directory)
        require_new_hold(events, attempt)
        _append(directory, events, {"action": "record", "attempt": attempt, "effects": effects})
        return next(item for item in _projection(events, root) if item["attempt"] == attempt)


def resolve(args):
    attempt = component(args.attempt)
    require_hold_authorization(args.authorized)
    root = _root(args.record, args.root)
    directory = root / "holds"
    with locked(root), _lock(directory, create=True):
        evidence = _evidence(root, args.evidence, args.sha256)
        events = _events(directory)
        holds = {item["attempt"]: item for item in _projection(events, root)}
        current, previous = hold_resolution(holds, events, attempt)
        _append(directory, events, {"action": "resolve", "attempt": attempt, "authorized": True,
                                    "replaces": previous, "evidence": evidence, "sha256": args.sha256})
    return {"attempt": attempt, "effects": current["effects"], "state": "resolved",
            "resolution_evidence": {"path": evidence, "sha256": args.sha256}}


def holds_at(root):
    directory = root / "holds"
    if directory.is_symlink():
        raise Failure("unsafe_path", "Hold ledger is a symlink")
    if not directory.exists():
        return []
    with _lock(directory):
        return _projection(_events(directory), root)


def inspect(args):
    return {"holds": holds_at(_root(args.record, args.root))}


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("record")
    action.add_argument("record")
    action.add_argument("attempt")
    action.add_argument("--effect", action="append", required=True)
    action.set_defaults(handler=record)
    action = actions.add_parser("inspect")
    action.add_argument("record")
    action.set_defaults(handler=inspect)
    action = actions.add_parser("resolve")
    action.add_argument("record")
    action.add_argument("attempt")
    action.add_argument("--evidence", required=True)
    action.add_argument("--sha256", required=True)
    action.add_argument("--authorized", action="store_true", required=True)
    action.set_defaults(handler=resolve)
