"""Collect sanitized feedback from original assignment files."""

from pathlib import Path
import re

from ..core import Failure, component, parse_input, result
from ..delivery.assignment import read_feedback

_FIELDS = {"id", "actor_role", "run", "ticket", "observation", "impact", "affected_tool"}
_SECRET = re.compile(r"(?i)(?:\b(?:password|secret|api[_ -]?key|token|authorization)\s*[:=]\s*\S+|\bBearer\s+\S+)")


def _text(value):
    return (isinstance(value, str) and bool(value.strip()) and "\n" not in value and "\r" not in value
            and "..." not in value and not _SECRET.search(value))


def entry_ids(value):
    ids = [item.strip() for item in value.split(',')]
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*:[1-9][0-9]*', item) for item in ids):
        raise Failure('invalid_feedback', 'Expected distinct comma-separated assignment:sequence IDs')
    return set(ids)


def _authorized(path):
    path = Path(path).absolute()
    if any(item.is_symlink() for item in reversed((path, *path.parents))) or not path.is_file():
        raise Failure("invalid_assignments", "Assignments JSON must be a regular file without symlinks")
    try:
        data = parse_input(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise Failure("invalid_assignments", "Cannot read authorized assignments JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("assignments"), list):
        raise Failure("invalid_assignments", "Assignments JSON must contain an assignments list")
    rows = {}
    for item in data["assignments"]:
        if not isinstance(item, dict) or any(not _text(item.get(key)) for key in ("assignment", "writer", "run", "ticket", "role")):
            raise Failure("invalid_assignments", "Authorized assignment entry is incomplete")
        try:
            identifier = component(item["assignment"])
        except Failure:
            raise Failure("invalid_assignments", "Authorized assignment identifier is invalid") from None
        if identifier in rows:
            raise Failure("invalid_assignments", "Duplicate authorized assignment")
        rows[identifier] = {key: item[key] for key in ("writer", "run", "ticket", "role")}
    return rows


def _collect(root, assignments=None):
    root = Path(root).absolute()
    if any(path.is_symlink() for path in reversed((root, *root.parents))):
        raise Failure("invalid_feedback_root", "Feedback root must not contain symlinks")
    if not root.exists():
        return result({"entries": []})
    if not root.is_dir():
        raise Failure("invalid_feedback_root", "Feedback root must be a directory")
    authorized = _authorized(assignments) if assignments is not None else None
    entries, violations, ids = [], [], set()
    for path in sorted(root.glob("*.md")):
        if path.is_symlink() or not path.is_file():
            violations.append({"code": "unsafe_feedback", "message": "Feedback original is not a regular file"})
            continue
        try:
            fields, _ = read_feedback(path)
        except Failure:
            violations.append({"code": "invalid_feedback", "message": "Invalid feedback original"})
            continue
        assignment, writer = fields.get("assignment"), fields.get("writer")
        base = {key: fields.get(key) for key in ("run", "ticket", "role")}
        if (not isinstance(assignment, str) or path.stem != assignment or not isinstance(writer, str) or
                not all(_text(value) for value in base.values())):
            violations.append({"code": "invalid_feedback", "message": "Invalid assignment identity"})
            continue
        try:
            component(assignment)
        except Failure:
            violations.append({"code": "invalid_feedback", "message": "Invalid assignment identity"})
            continue
        if authorized is not None and (assignment not in authorized or authorized[assignment] != {"writer": writer, **base}):
            violations.append({"code": "unauthorized_feedback", "message": "Feedback assignment is not authorized"})
            continue
        items = fields.get("entries")
        if not isinstance(items, list) or not items:
            violations.append({"code": "invalid_feedback", "message": "Feedback entries are missing"})
            continue
        for item in items:
            if not isinstance(item, dict) or set(item) - (_FIELDS | {"suggestion"}) or not _FIELDS <= set(item):
                violations.append({"code": "invalid_feedback", "message": "Invalid feedback entry"})
                continue
            identifier = item.get("id")
            if (not isinstance(identifier, str) or not re.fullmatch(re.escape(assignment) + r":[1-9][0-9]*", identifier)
                    or identifier in ids):
                violations.append({"code": "duplicate_feedback_id", "message": "Invalid or duplicate feedback ID"})
                continue
            projected = {key: item.get(key) for key in _FIELDS}
            if (projected["run"] != base["run"] or projected["ticket"] != base["ticket"] or
                    projected["actor_role"] != f"{writer}/{base['role']}" or
                    not all(_text(value) for key, value in projected.items() if key != "id") or
                    ("suggestion" in item and not _text(item["suggestion"]))):
                violations.append({"code": "invalid_feedback", "message": "Feedback entry is not sanitized or lacks authorized context"})
                continue
            ids.add(identifier)
            projected["assignment"], projected["writer"] = assignment, writer
            if "suggestion" in item:
                projected["suggestion"] = item["suggestion"]
            entries.append(projected)
    return result({"entries": entries if not violations else []}, violations=violations)


def collect(args):
    return _collect(args.feedback_root)


def validate(args):
    return _collect(args.feedback_root, args.assignments)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("collect")
    action.add_argument("feedback_root", type=Path)
    action.set_defaults(handler=collect)
    action = actions.add_parser("validate")
    action.add_argument("feedback_root", type=Path)
    action.add_argument("--assignments", required=True)
    action.set_defaults(handler=validate)
