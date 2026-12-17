"""Collect sanitized feedback from original assignment files."""

from pathlib import Path

from ..core import Failure, parse_input, result
# entry_ids stays importable here for _allocate.
from ..delivery.assignment import authorized_assignments, entry_ids, feedback_entries, read_feedback


def _authorized(path):
    path = Path(path).absolute()
    if any(item.is_symlink() for item in reversed((path, *path.parents))) or not path.is_file():
        raise Failure("invalid_assignments", "Assignments JSON must be a regular file without symlinks")
    try:
        data = parse_input(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise Failure("invalid_assignments", "Cannot read authorized assignments JSON") from None
    return authorized_assignments(data)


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
        found, problems = feedback_entries(fields, path.stem, authorized, ids)
        entries.extend(found)
        violations.extend(problems)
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
