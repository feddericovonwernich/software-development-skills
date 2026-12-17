"""Inspect living project documentation without changing it."""

from pathlib import Path
import re

from ..core import Failure, component, result
from ..planning.records import read_note

HEADERS = {
    "architecture-overview": ("Purpose", "Source Requirements", "Architecture Drivers", "System Context", "Implementation References"),
    "interface-contract": ("Summary", "Provider", "Consumers", "Request / Input", "Response / Output", "Implementation References"),
    "module": ("Purpose", "Responsibilities", "Interfaces", "Related Requirements", "Implementation References"),
    "flow": ("Purpose", "Trigger", "Main Path", "Edge and Failure Paths", "Related Requirements", "Implementation References"),
    "adr": ("Status", "Context", "Decision", "Consequences", "Implementation References"),
}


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

    files = [p for p in directory.rglob("*.md") if not any(parent.is_symlink() for parent in p.parents if parent != args.root)]
    if not files:
        raise Failure("docs_not_found", f"No Markdown documentation found for: {slug}")
    issues, judgments, inspected = [], [], []
    for path in sorted(files):
        if path.is_symlink():
            issues.append(f"Symlinked document: {path.relative_to(vault)}")
            continue
        text = path.read_text(encoding="utf-8")
        metadata, body = read_note(path) if text.startswith("---\n") else ({}, text)
        kind = metadata.get("kind")
        inspected.append(path.relative_to(vault).as_posix())
        if not isinstance(kind, str) or kind not in HEADERS:
            judgments.append(f"Classify document kind and assess requirement coverage: {path.relative_to(vault)}")
        else:
            present = set(re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", body))
            for heading in HEADERS[kind]:
                if heading not in present:
                    issues.append(f"Missing {heading} section: {path.relative_to(vault)}")
        for target in re.findall(r"\[\[(docs/[^\]#|]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]", body):
            target = target.strip()
            relative = Path(target if Path(target).suffix else target + ".md")
            resolved = vault / relative
            unsafe = relative.is_absolute() or ".." in relative.parts or any(
                parent.is_symlink() for parent in (resolved, *resolved.parents) if parent != vault.parent
            )
            if unsafe or not resolved.is_file() or not resolved.resolve().is_relative_to(vault.resolve()):
                issues.append(f"Broken documentation link target {target} in {path.relative_to(vault)}")
        section = re.search(r"(?ims)^#{1,6}\s+Implementation References\s*$([\s\S]*?)(?=^#{1,6}\s|\Z)", body)
        if section:
            for reference in re.findall(r"`([^`]+)`", section.group(1)):
                name, separator, value = reference.partition(':')
                root = roots.get(name) if separator else args.root
                if root is None:
                    issues.append(f"Unknown implementation root: {name}")
                    continue
                relative = Path(value if separator else reference)
                target = root / relative
                unsafe = relative.is_absolute() or ".." in relative.parts or any(
                    parent.is_symlink() for parent in (target, *target.parents) if parent != args.root.parent
                )
                if "<" not in reference and (unsafe or not target.is_file()):
                    issues.append(f"Missing or unsafe implementation reference target {reference}")

    data = {"project": slug, "documents": inspected}
    violations = [{"code": "docs_invalid", "message": issue} for issue in issues]
    return result(data, judgment_required=judgments or ("Assess whether documented requirements are covered by the current architecture",), violations=violations)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("validate", help="inspect project documentation")
    action.add_argument("slug")
    action.add_argument("--implementation-root", action="append", default=[], metavar="NAME=PATH")
    action.set_defaults(handler=inspect)
