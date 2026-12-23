"""The project: its metadata, lifecycle and the reserved Process Improvement type."""
import re

from ...core import Failure


def _invalid(message):
    raise Failure("invalid_project", message)


# The reserved Process Improvement type, exactly as every project registers it (ADR-009).
PROCESS_IMPROVEMENT = {"name": "Process Improvement", "level": "ticket"}


def process_improvement_type(definition):
    """Whether a project's PI type definition is the reserved Process Improvement type, and nothing more."""
    return definition == PROCESS_IMPROVEMENT


def _positive_int(value):
    return type(value) is int and value > 0


def validate_project(metadata):
    """Whether project metadata is valid: its projectKey, or Failure('invalid_project') naming the fault."""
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
        if code == "PI" and not process_improvement_type(definition):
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


def lifecycle(body):
    """The Application Lifecycle a project note records ('' when absent)."""
    match = re.search(r"(?im)^#{1,6} Application Lifecycle\s*$", body)
    if not match:
        return ""
    tail = body[match.end():]
    next_heading = re.search(r"(?m)^#{1,6} ", tail)
    return tail[:next_heading.start() if next_heading else len(tail)].strip()


_LOG = 'DEVELOPMENT-LOG.md'


def _inside(path):
    """Whether a path is a relative Markdown path of a repository, outside hidden folders such as the factory's."""
    parts = path.split('/') if isinstance(path, str) else ()
    return bool(parts) and parts[-1].endswith('.md') and all(
        part and not part.startswith('.') and '\\' not in part and part.isprintable() for part in parts)


def development_log(metadata, tracked, linked):
    """Where a project's development log goes in one checkout (ADR-047): {path, source}, and what was found if undecided.

    tracked are the files of that name in the checkout, and linked(path) says whether a link stands anywhere on a path.
    """
    declared = metadata.get('developmentLog')
    found = [path for path in tracked if path.split('/')[-1] == _LOG and _inside(path)]
    if 'developmentLog' in metadata:
        if not _inside(declared):
            _invalid('developmentLog must be a relative path of a Markdown file, outside hidden folders')
        path, source = declared, 'declared'
    elif len(found) == 1:
        path, source = found[0], 'existing'
    else:
        return dict(path=None, source='undecided', found=found)
    if linked(path):
        raise Failure('unsafe_path', f'The development log goes through a link: {path}')
    return dict(path=path, source=source)


def policies_support_numbering(ticket_rules, requirement_rules):
    """Whether the vault's governing policies support per-type tickets and separate intake numbering."""
    return ('Per-type' in ticket_rules and 'nextTicketNumbers' in ticket_rules
            and 'nextIntakeNumber: 1' in requirement_rules)
