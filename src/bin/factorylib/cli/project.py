"""Read-only inspection of ticket-system projects."""

from pathlib import Path
import re

from ..core import Failure, component, result
from ..planning.records import read_note


def project_dir(root, slug):
    slug = component(slug)
    base = Path(root) / "obsidian-vault" / "tickets-system"
    path = base / slug
    for parent in (Path(root), Path(root) / "obsidian-vault", base, path):
        if parent.is_symlink():
            raise Failure("unsafe_path", f"Project path contains a symlink: {parent}")
    if not path.is_dir():
        raise Failure("project_not_found", f"Project does not exist: {slug}")
    return path


def _invalid(message):
    raise Failure("invalid_project", message)


def _positive_int(value):
    return type(value) is int and value > 0


def _lifecycle(body):
    match = re.search(r"(?im)^#{1,6} Application Lifecycle\s*$", body)
    if not match:
        return ""
    tail = body[match.end():]
    next_heading = re.search(r"(?m)^#{1,6} ", tail)
    return tail[:next_heading.start() if next_heading else len(tail)].strip()


def validate(metadata):
    if not isinstance(metadata.get("name"), str) or not metadata["name"].strip():
        _invalid("name must be a non-empty project name")
    key = metadata.get("projectKey")
    if not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", key):
        _invalid("projectKey must be an uppercase project identifier")
    types = metadata.get("ticketTypes")
    if not isinstance(types, dict) or not types:
        _invalid("ticketTypes must be a non-empty mapping")
    for code, definition in types.items():
        if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", code) or not isinstance(definition, dict):
            _invalid("ticketTypes contains an invalid type definition")
        if not isinstance(definition.get("name"), str) or not definition["name"].strip() or definition.get("level") not in ("epic", "ticket"):
            _invalid(f"Invalid ticket type definition: {code}")
        if code == "R" and definition != {"name": "Request Intake", "level": "ticket"}:
            _invalid("Legacy R type must represent Request Intake")
        if code == "PI" and (definition.get("name") != "Process Improvement" or definition.get("level") != "ticket"):
            _invalid("PI is reserved for Process Improvement tickets")

    if ("nextTicketNumbers" in metadata) == ("nextTicketNumber" in metadata):
        _invalid("Project must use exactly one ticket counter schema")
    per_type = metadata.get("nextTicketNumbers")
    shared = metadata.get("nextTicketNumber")
    if "nextIntakeNumber" in metadata and not _positive_int(metadata["nextIntakeNumber"]):
        _invalid("nextIntakeNumber must be a positive integer")
    if "nextTicketNumbers" in metadata:
        expected = set(types) - {"R"}
        if not isinstance(per_type, dict) or set(per_type) != expected or not all(_positive_int(n) for n in per_type.values()):
            _invalid("nextTicketNumbers must contain a positive counter for each configured non-R type")
        if "R" in types:
            _invalid("Per-type projects cannot configure the reserved R type")
    elif not _positive_int(shared):
        _invalid("nextTicketNumber must be a positive integer")
    if "R" in types and "nextIntakeNumber" in metadata:
        _invalid("Mixed R ticket and intake numbering metadata requires reconciliation")
    return key


def inspect(args):
    folder = project_dir(args.root, args.slug)
    note = folder / "project.md"
    if note.is_symlink() or not note.is_file():
        raise Failure("project_not_found", f"Project metadata does not exist: {args.slug}/project.md")
    metadata, body = read_note(note)
    key = validate(metadata)
    lifecycle = _lifecycle(body)
    data = {"projectKey": key, "lifecycle": lifecycle, "metadata": metadata}
    judgment = ("Assess whether the Application Lifecycle records the agreed stage, core outcome, and operating boundaries",)
    return result(data, judgment_required=judgment)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("inspect", help="inspect a project without modifying it")
    action.add_argument("slug")
    action.set_defaults(handler=inspect)
    from ._bootstrap import register as register_bootstrap
    register_bootstrap(actions)
