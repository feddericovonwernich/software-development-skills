"""Preflight and initialize a new project scaffold."""

import fcntl
import os
from pathlib import Path
import re

from .._records import publish, render
from ..core import Failure, parse_input
from ..planning.records import read_note

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY = re.compile(r"[A-Z][A-Z0-9]*\Z")
PI = {"name": "Process Improvement", "level": "ticket"}


def _fail(message):
    raise Failure("bootstrap_invalid", message)


def _types(value):
    if value is None:
        value = {"E": {"name": "Epic", "level": "epic"}, "T": {"name": "Task", "level": "ticket"}}
    elif isinstance(value, str):
        try:
            value = parse_input(value)
        except ValueError:
            _fail("--types must be a JSON object")
    if not isinstance(value, dict) or not value:
        _fail("Ticket types must be a non-empty JSON object")
    types = dict(value)
    if "R" in types:
        _fail("R is reserved for Request Intake and cannot be configured as a ticket type")
    if "PI" in types and types.pop("PI") != PI:
        _fail("PI is reserved for Process Improvement tickets")
    for code, definition in types.items():
        if not isinstance(code, str) or not KEY.fullmatch(code) or not isinstance(definition, dict):
            _fail("Ticket type codes and definitions are invalid")
        if not isinstance(definition.get("name"), str) or not definition["name"].strip() or definition.get("level") not in ("epic", "ticket"):
            _fail(f"Ticket type definition is invalid: {code}")
    if {definition["level"] for definition in types.values()} != {"epic", "ticket"}:
        _fail("At least one ordinary epic and one ordinary ticket type are required")
    types["PI"] = PI
    return types


def _inside(path, root):
    try:
        return path.is_relative_to(root) and path != root
    except AttributeError:
        return path != root and root in path.parents


def _preflight(args):
    slug = args.slug
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        _fail("Project slug must be lowercase kebab-case")
    if not isinstance(args.name, str) or not args.name.strip():
        _fail("Project name must not be empty")
    if not isinstance(args.key, str) or not KEY.fullmatch(args.key):
        _fail("Project key must contain uppercase alphanumeric characters only")
    types = _types(args.types)

    root = args.root
    if args.reuse_root:
        if args.workspace_slug is not None or args.reuse is not None:
            _fail("--reuse-root cannot be combined with --workspace-slug or --reuse")
        workspace = root.parent
        workspace_slug = root.name
    else:
        workspace_slug = args.workspace_slug or slug
        if not SLUG.fullmatch(workspace_slug):
            _fail("Workspace slug must be lowercase kebab-case")
        if not args.workspace.is_absolute() or args.workspace.is_symlink():
            _fail("Workspace root must be an absolute path, not a symlink")
        workspace = args.workspace.resolve(strict=True)
    tickets = root / "obsidian-vault" / "tickets-system"
    vault = root / "obsidian-vault"
    for directory in (root, vault, tickets) if args.reuse_root else (root, workspace, vault, tickets):
        if directory.is_symlink() or not directory.is_dir() or not os.access(directory, os.W_OK):
            _fail("Planning and workspace roots must be existing writable directories")
    workspace_dest = workspace / workspace_slug
    project_dest = tickets / slug
    if not _inside(workspace_dest.resolve(), workspace) or not _inside(project_dest.resolve(), tickets.resolve()):
        _fail("Project destinations must be strict descendants of their configured roots")
    if _inside(workspace_dest.resolve(), vault.resolve()):
        _fail("Implementation workspace must be outside the Obsidian vault")
    if not args.reuse_root and (workspace_dest.resolve() == project_dest.resolve()
                                or _inside(workspace_dest.resolve(), project_dest.resolve())
                                or _inside(project_dest.resolve(), workspace_dest.resolve())):
        _fail("Workspace and tickets-system destinations must be distinct")
    for destination in (workspace_dest, project_dest):
        if os.path.lexists(destination) and destination.is_symlink():
            _fail("Project destinations cannot be symlinks")
    reuse = root if args.reuse_root else args.reuse
    if reuse is not None:
        if (not reuse.is_absolute() or not os.path.lexists(reuse) or reuse.resolve() != workspace_dest.resolve()
                or reuse.is_symlink() or not reuse.is_dir()):
            _fail("--reuse must name the exact existing workspace project directory")
    elif os.path.lexists(workspace_dest):
        _fail("Workspace project already exists; explicit --reuse is required")
    if os.path.lexists(project_dest):
        _fail("Tickets-system project already exists")

    for existing in tickets.iterdir():
        if existing.is_symlink():
            _fail("Cannot verify project-key uniqueness through a symlink")
        note = existing / "project.md"
        if not existing.is_dir() or not os.path.lexists(note):
            continue
        if note.is_symlink():
            _fail("Cannot verify project-key uniqueness through a symlink")
        try:
            metadata, _ = read_note(note)
        except Failure:
            _fail("Cannot verify project-key uniqueness because existing project metadata is invalid")
        if metadata.get("projectKey") == args.key:
            _fail("Project key is already in use")

    policy = tickets
    try:
        ticket_rules = (policy / "TICKETS-CONSTITUTION.md").read_text(encoding="utf-8")
        requirement_rules = (policy / "REQUIREMENTS-CONSTITUTION.md").read_text(encoding="utf-8")
        (policy / "OBSIDIAN-USAGE.md").read_text(encoding="utf-8")
    except OSError:
        _fail("Required ticket-system policies are unavailable")
    if ("Per-type" not in ticket_rules or "nextTicketNumbers" not in ticket_rules
            or "nextIntakeNumber: 1" not in requirement_rules):
        _fail("Vault policies do not support per-type tickets and separate intake numbering")

    metadata = {
        "name": args.name.strip(), "projectKey": args.key, "ticketTypes": types,
        "nextTicketNumbers": {code: 1 for code in types}, "nextIntakeNumber": 1,
    }
    from .project import validate
    validate(metadata)
    return workspace_dest, project_dest, metadata


def _identity(path):
    stat = path.lstat()
    return stat.st_dev, stat.st_ino


def _cleanup(created):
    remaining = []
    for path, identity in reversed(created):
        try:
            if path.is_symlink() or _identity(path) != identity:
                remaining.append(str(path))
                continue
            path.rmdir()
        except OSError:
            remaining.append(str(path))
    return remaining


def _report(workspace, project, metadata):
    return {"workspaceProject": str(workspace), "workspaceSlug": workspace.name,
            "ticketsProject": str(project), "projectKey": metadata["projectKey"],
            "ticketTypes": metadata["ticketTypes"]}


def check(args):
    return _report(*_preflight(args))


def init(args):
    _, project, _ = _preflight(args)
    parent = project.parent
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    lock_fd = os.open(parent, flags)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        identity = os.fstat(lock_fd)
        if parent.is_symlink() or (parent.stat().st_dev, parent.stat().st_ino) != (identity.st_dev, identity.st_ino):
            _fail("Tickets-system parent changed during bootstrap preflight")
        workspace, project, metadata = _preflight(args)
        if project.parent != parent:
            _fail("Tickets-system parent changed during bootstrap preflight")
        created = []
        try:
            if not args.reuse_root and args.reuse is None:
                workspace.mkdir()
                created.append((workspace, _identity(workspace)))
            project.mkdir()
            created.append((project, _identity(project)))
            for name in ("epics", "tickets"):
                directory = project / name
                directory.mkdir()
                created.append((directory, _identity(directory)))
            note = project / "project.md"
            publish(note, render(metadata, f"# {metadata['name']}\n"))
            parsed, _ = read_note(note)
            from .project import validate
            if validate(parsed) != metadata["projectKey"] or any(parsed.get(key) != value for key, value in metadata.items()):
                raise Failure("bootstrap_verification", "Published project metadata did not match the requested scaffold")
        except Exception as exc:
            remaining = _cleanup(created)
            detail = f"Project initialization failed: {exc}"
            if remaining:
                detail += "; cleanup left paths requiring reconciliation: " + ", ".join(remaining)
            raise Failure("bootstrap_failed", detail) from exc
        return _report(workspace, project, metadata)
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def register(actions):
    for name, handler in (("check", check), ("init", init)):
        action = actions.add_parser(name, help="preflight project scaffold" if name == "check" else "initialize project scaffold")
        action.add_argument("slug")
        action.add_argument("--key", required=True)
        action.add_argument("--name", required=True)
        location = action.add_mutually_exclusive_group(required=True)
        location.add_argument("--workspace", type=Path)
        location.add_argument("--reuse-root", action="store_true", help="reuse the planning checkout as the implementation directory")
        action.add_argument("--workspace-slug")
        action.add_argument("--reuse", type=Path)
        action.add_argument("--types")
        action.set_defaults(handler=handler)
