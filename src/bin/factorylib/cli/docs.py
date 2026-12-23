"""Inspect living project documentation without changing it."""

from pathlib import Path

from ..core import Failure, component, result
from ..planning import doc_links, implementation_references, missing_sections, placeholder, strictly_inside
from ..planning.records import read_note


def symlinked_below(path, root):
    """Whether path, or a directory between it and root, is a symlink.

    root itself and what lies above it are not checked: where a root sits is the environment's choice,
    and only the links inside it can redirect a target (ADR-010).
    """
    return any(part.is_symlink() for part in (path, *path.parents) if strictly_inside(part, root))


def inspect(args):
    slug = component(args.slug)
    roots = {}
    for spec in args.implementation_root:
        name, _, value = spec.partition('=')
        root = Path(value)
        if component(name) in roots or not root.is_absolute() or root.resolve() != root or not root.is_dir():
            raise Failure('invalid_root', 'Use unique NAME=/canonical/checkout implementation roots')
        roots[name] = root
    vault = args.root / "obsidian-vault"
    directory = vault / "docs" / slug
    for path in (vault, vault / "docs", directory):
        if path.is_symlink():
            raise Failure("unsafe_path", "Documentation path contains a symlink")
    if not directory.is_dir():
        raise Failure("docs_not_found", f"Project documentation does not exist: {slug}")

    files = [p for p in directory.rglob("*.md") if not symlinked_below(p.parent, args.root)]
    if not files:
        raise Failure("docs_not_found", f"No Markdown documentation found for: {slug}")
    issues, judgments, inspected = [], [], []
    for path in sorted(files):
        if path.is_symlink():
            issues.append((path, f"Symlinked document: {path.relative_to(vault)}"))
            continue
        text = path.read_text(encoding="utf-8")
        metadata, body = read_note(path) if text.startswith("---\n") else ({}, text)
        missing = missing_sections(metadata.get("kind"), body)
        inspected.append(path.relative_to(vault).as_posix())
        if missing is None:
            judgments.append(f"Classify document kind and assess requirement coverage: {path.relative_to(vault)}")
        else:
            for heading in missing:
                issues.append((path, f"Missing {heading} section: {path.relative_to(vault)}"))
        for target in doc_links(body):
            relative = Path(target if Path(target).suffix else target + ".md")
            resolved = vault / relative
            unsafe = relative.is_absolute() or ".." in relative.parts or symlinked_below(resolved, args.root)
            if unsafe or not resolved.is_file() or not resolved.resolve().is_relative_to(vault.resolve()):
                issues.append((path, f"Broken documentation link target {target} in {path.relative_to(vault)}"))
        for reference in implementation_references(body):
            name, separator, value = reference.partition(':')
            root = roots.get(name) if separator else args.root
            if root is None:
                issues.append((path, f"Unknown implementation root: {name}"))
                continue
            relative = Path(value if separator else reference)
            target = root / relative
            unsafe = relative.is_absolute() or ".." in relative.parts or symlinked_below(target, root)
            if not placeholder(reference) and (unsafe or not target.is_file()):
                issues.append((path, f"Missing or unsafe implementation reference target {reference}"))

    data = {"project": slug, "documents": inspected}
    violations = [{"code": "docs_invalid", "message": message, "path": path.relative_to(args.root).as_posix()} for path, message in issues]
    return result(data, judgment_required=judgments or ("Assess whether documented requirements are covered by the current architecture",), violations=violations)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("validate", help="inspect project documentation")
    action.add_argument("slug")
    action.add_argument("--implementation-root", action="append", default=[], metavar="NAME=PATH")
    action.set_defaults(handler=inspect)
