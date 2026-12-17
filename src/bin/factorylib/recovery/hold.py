"""Record durable unknown-effect holds and evidence-backed resolutions."""

from pathlib import Path, PurePosixPath
import re

from .._layout import layout
from .._records import publish, render
from ..core import Failure, component
from ..delivery.ticket import read_hold_event
from .retry import _lock, _root
from ..delivery.round import locked


def _effect(value):
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
        raise Failure("invalid_effect", "Effect name must be a non-empty single line")
    return value.strip()


def _events(directory):
    events = []
    for sequence, path in enumerate(sorted(directory.iterdir()), 1):
        if path.name != f"event-{sequence:06}.md" or path.is_symlink() or not path.is_file():
            raise Failure("hold_invalid", "Hold ledger has an invalid path or sequence")
        fields, _ = read_hold_event(path)
        events.append(fields)
    _validate(events)
    return events


def _validate(events):
    recorded, resolved = set(), {}
    for sequence, fields in enumerate(events, 1):
        attempt, action = fields.get("attempt"), fields.get("action")
        try:
            component(attempt)
        except Failure:
            raise Failure("hold_invalid", "Hold ledger contains an invalid attempt") from None
        if fields.get("sequence") != sequence or action not in ("record", "resolve"):
            raise Failure("hold_invalid", "Hold ledger sequence or action is inconsistent")
        if action == "record":
            effects = fields.get("effects")
            if (attempt in recorded or not isinstance(effects, list) or not effects or
                    any(not isinstance(value, str) or not value.strip() for value in effects) or
                    len(set(effects)) != len(effects)):
                raise Failure("hold_invalid", "Hold ledger contains an invalid or reused attempt")
            recorded.add(attempt)
        else:
            if (attempt not in recorded or fields.get("replaces") != resolved.get(attempt) or
                    fields.get("authorized") is not True or
                    not isinstance(fields.get("evidence"), str) or
                    not re.fullmatch(r"[0-9a-f]{64}", str(fields.get("sha256", "")))):
                raise Failure("hold_invalid", "Hold resolution record is malformed")
            resolved[attempt] = sequence


def _evidence(root, relative, digest):
    if not isinstance(relative, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Failure("invalid_digest", "Evidence SHA-256 must be lowercase hexadecimal")
    path = PurePosixPath(relative)
    if (path.is_absolute() or not relative or any(part in ("", ".", "..") for part in path.parts) or
            path.as_posix() != relative or "evidence" not in path.parts[:-1] or path.parts[0] == "holds"):
        raise Failure("invalid_path", "Resolution requires independent retained evidence under an evidence directory")
    try:
        layout("verify", root, root.joinpath(*path.parts), digest)
    except Failure:
        raise Failure("invalid_evidence", "Retained resolution evidence failed verification") from None
    return path.as_posix()


def _projection(events, root):
    holds = {}
    for event in events:
        attempt = event["attempt"]
        if event["action"] == "record":
            holds[attempt] = {"attempt": attempt, "effects": list(event["effects"]), "state": "unknown"}
        else:
            try:
                _evidence(root, event["evidence"], event["sha256"])
            except Failure:
                holds[attempt]["state"] = "unknown"
            else:
                holds[attempt]["state"] = "resolved"
    return [holds[key] for key in sorted(holds)]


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
    effects = [_effect(value) for value in args.effect]
    if len(set(effects)) != len(effects):
        raise Failure("duplicate_effect", "Effect names must be unique per attempt")
    root = _root(args.record, args.root)
    directory = root / "holds"
    with locked(root), _lock(directory, create=True):
        events = _events(directory)
        if any(event["attempt"] == attempt for event in events):
            raise Failure("attempt_used", "Replay attempt already has an immutable hold record")
        _append(directory, events, {"action": "record", "attempt": attempt, "effects": effects})
        return next(item for item in _projection(events, root) if item["attempt"] == attempt)


def resolve(args):
    attempt = component(args.attempt)
    if not args.authorized:
        raise Failure("authorization_required", "An explicit authorization is required to resolve a hold")
    root = _root(args.record, args.root)
    directory = root / "holds"
    with locked(root), _lock(directory, create=True):
        evidence = _evidence(root, args.evidence, args.sha256)
        events = _events(directory)
        holds = {item["attempt"]: item for item in _projection(events, root)}
        current = holds.get(attempt)
        if current is None or current["state"] != "unknown":
            raise Failure("hold_not_open", "Attempt has no unresolved effect hold")
        previous = next((event["sequence"] for event in reversed(events)
                         if event["attempt"] == attempt and event["action"] == "resolve"), None)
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
