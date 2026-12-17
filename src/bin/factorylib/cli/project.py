"""Read-only inspection of ticket-system projects."""

from pathlib import Path

from ..core import Failure, component, result
from ..planning import lifecycle, validate_project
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


def inspect(args):
    folder = project_dir(args.root, args.slug)
    note = folder / "project.md"
    if note.is_symlink() or not note.is_file():
        raise Failure("project_not_found", f"Project metadata does not exist: {args.slug}/project.md")
    metadata, body = read_note(note)
    key = validate_project(metadata)
    data = {"projectKey": key, "lifecycle": lifecycle(body), "metadata": metadata}
    judgment = ("Assess whether the Application Lifecycle records the agreed stage, core outcome, and operating boundaries",)
    return result(data, judgment_required=judgment)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("inspect", help="inspect a project without modifying it")
    action.add_argument("slug")
    action.set_defaults(handler=inspect)
    from ._bootstrap import register as register_bootstrap
    register_bootstrap(actions)
