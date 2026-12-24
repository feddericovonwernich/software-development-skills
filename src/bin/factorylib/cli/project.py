"""Read-only inspection of ticket-system projects."""

from pathlib import Path

from ..core import Failure, component, result
from ..planning import development_log, lifecycle, validate_project
from ..planning.records import read_note
from ..runtime import git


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


def _project(args):
    note = project_dir(args.root, args.slug) / "project.md"
    if note.is_symlink() or not note.is_file():
        raise Failure("project_not_found", f"Project metadata does not exist: {args.slug}/project.md")
    metadata, body = read_note(note)
    return validate_project(metadata), metadata, body


def log(args):
    """Where the development log goes in the checkout where the change is made, which can be another repository."""
    _, metadata, _ = _project(args)
    checkout = Path(args.checkout or args.root).resolve()
    if git(checkout, "rev-parse", "--show-toplevel").stdout.rstrip("\n") != str(checkout):
        raise Failure("invalid_checkout", f"Name the root of the checkout where the log goes: {checkout}")
    tracked = git(checkout, "ls-files", "-z", "--", ":(glob)**/DEVELOPMENT-LOG.md").stdout.split("\0")[:-1]

    def unusable(path):
        place = checkout / path
        above = [part for part in place.parents if part.is_relative_to(checkout) and part != checkout]
        if any(part.is_symlink() for part in (place, *above)):
            return "goes through a link"
        if place.exists() and not place.is_file() or any(part.exists() and not part.is_dir() for part in above):
            return "cannot be a file there"
        return None
    data = development_log(metadata, tracked, unusable)
    judgment = () if data["path"] else (
        "Read the project's rules about its structure and choose a place they accept; then have the owner add it to project.md "
        "as developmentLog",)
    return result(data, judgment_required=judgment)


def inspect(args):
    key, metadata, body = _project(args)
    data = {"projectKey": key, "lifecycle": lifecycle(body), "metadata": metadata}
    judgment = ("Assess whether the Application Lifecycle records the agreed stage, core outcome, and operating boundaries",)
    return result(data, judgment_required=judgment)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("inspect", help="inspect a project without modifying it")
    action.add_argument("slug")
    action.set_defaults(handler=inspect)
    action = actions.add_parser("log", help="where the project's development log goes")
    action.add_argument("slug")
    action.add_argument("--checkout", type=Path, help="the checkout where the change is made, if it is not the root")
    action.set_defaults(handler=log)
    from ._bootstrap import register as register_bootstrap
    register_bootstrap(actions)
