"""Bootstrap."""
import re

from ...core import Failure
from .project import PROCESS_IMPROVEMENT, process_improvement_type, validate_project

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY = re.compile(r"[A-Z][A-Z0-9]*\Z")


def _bootstrap_invalid(message):
    raise Failure("bootstrap_invalid", message)


def default_types():
    """The ticket types a new project gets when none are given."""
    return {"E": {"name": "Epic", "level": "epic"}, "T": {"name": "Task", "level": "ticket"}}


def bootstrap_types(value):
    """The ticket types a new project registers, PI included; Failure('bootstrap_invalid') when the requested ones are invalid."""
    if not isinstance(value, dict) or not value:
        _bootstrap_invalid("Ticket types must be a non-empty JSON object")
    types = dict(value)
    if "R" in types:
        _bootstrap_invalid("R is reserved for Request Intake and cannot be configured as a ticket type")
    if "PI" in types and not process_improvement_type(types.pop("PI")):
        _bootstrap_invalid("PI is reserved for Process Improvement tickets")
    for code, definition in types.items():
        if not isinstance(code, str) or not KEY.fullmatch(code) or not isinstance(definition, dict):
            _bootstrap_invalid("Ticket type codes and definitions are invalid")
        if not isinstance(definition.get("name"), str) or not definition["name"].strip() or definition.get("level") not in ("epic", "ticket"):
            _bootstrap_invalid(f"Ticket type definition is invalid: {code}")
    if {definition["level"] for definition in types.values()} != {"epic", "ticket"}:
        _bootstrap_invalid("At least one ordinary epic and one ordinary ticket type are required")
    types["PI"] = PROCESS_IMPROVEMENT
    return types


def require_project_identity(slug, name, key):
    """Whether a new project's slug, name and key are well formed; Failure('bootstrap_invalid') otherwise."""
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        _bootstrap_invalid("Project slug must be lowercase kebab-case")
    if not isinstance(name, str) or not name.strip():
        _bootstrap_invalid("Project name must not be empty")
    if not isinstance(key, str) or not KEY.fullmatch(key):
        _bootstrap_invalid("Project key must contain uppercase alphanumeric characters only")


def require_reuse_root_alone(workspace_slug, reuse):
    """Whether reusing the planning root names no other workspace; Failure('bootstrap_invalid') otherwise."""
    if workspace_slug is not None or reuse is not None:
        _bootstrap_invalid("--reuse-root cannot be combined with --workspace-slug or --reuse")


def require_workspace_slug(workspace_slug):
    """Whether a workspace slug is lowercase kebab-case; Failure('bootstrap_invalid') otherwise."""
    if not SLUG.fullmatch(workspace_slug):
        _bootstrap_invalid("Workspace slug must be lowercase kebab-case")


def strictly_inside(path, root):
    """Whether path lies strictly below root."""
    try:
        return path.is_relative_to(root) and path != root
    except AttributeError:
        return path != root and root in path.parents


def new_project(name, key, types):
    """The metadata of a new project: its types, each with a first per-type counter, and separate intake numbering."""
    return {
        "name": name.strip(), "projectKey": key, "ticketTypes": types,
        "nextTicketNumbers": {code: 1 for code in types}, "nextIntakeNumber": 1,
    }


def require_scaffold(parsed, metadata):
    """Whether published project metadata is the requested scaffold; Failure('bootstrap_verification') otherwise."""
    if validate_project(parsed) != metadata["projectKey"] or any(parsed.get(key) != value for key, value in metadata.items()):
        raise Failure("bootstrap_verification", "Published project metadata did not match the requested scaffold")
