"""Verify and retain delivery evidence."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile

from .._layout import layout
from .._records import producer
from ..core import HOME, Failure
from ..delivery.gate import read_round


def _digest(value):
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise Failure("invalid_digest", "SHA-256 must be 64 lowercase hexadecimal characters")


def _reject_symlinks(path, message, *, code="unsafe_path"):
    current = Path(path).absolute()
    for item in reversed((current, *current.parents)):
        if item.is_symlink():
            raise Failure(code, message)


def _round_dir(record, relative, leaf, worktree):
    path = PurePosixPath(relative)
    if path.is_absolute() or not relative or any(part in ("", ".", "..") for part in path.parts):
        raise Failure("invalid_path", "Destination must be relative to the pinned delivery root")
    parts = path.parts
    index = next((i for i, part in enumerate(parts) if re.fullmatch(r"round-[0-9]{2,}", part)), -1)
    if index not in (1, 2) or index + 1 >= len(parts) or parts[index + 1] != leaf:
        raise Failure("invalid_path", f"Destination must be under a round {leaf} directory")
    gate, scope = parts[0], parts[1] if index == 2 else None
    if index == 2 and scope not in ("plan",) and not re.fullmatch(r"slice-[0-9]{2,6}", scope):
        raise Failure("invalid_path", "Invalid round scope")
    opened = layout("open", record, "--worktree", worktree)
    options = ["paths", record, gate, str(int(parts[index][6:]))]
    if scope:
        options += ["--scope", scope]
    info = layout(*options, "--worktree", worktree)
    root, expected = Path(opened["delivery_root"]), Path(info[leaf])
    target = root.joinpath(*parts)
    if target.parent != expected and expected not in target.parents:
        raise Failure("invalid_path", f"Destination is outside round {leaf}")
    current = root
    for part in target.relative_to(root).parts[:-1]:
        current /= part
        if current.is_symlink():
            raise Failure("unsafe_path", "Destination contains a symlink")
    round_path = Path(info["round"])
    if round_path.is_symlink() or not round_path.is_file():
        raise Failure("invalid_round", "Pinned round record is unavailable")
    fields, _ = read_round(round_path)
    actual_scope = fields.get("scope")
    expected_scope = scope if scope is not None else actual_scope
    if (fields.get("record") != str(Path(record).resolve()) or fields.get("run") != info["run"] or
            fields.get("ticket") != info["ticket"] or fields.get("gate") != gate or
            fields.get("scope") != expected_scope or
            (scope is None and actual_scope not in ("ticket", "cumulative")) or
            fields.get("round") != int(parts[index][6:]) or not isinstance(fields.get("assignments"), list)):
        raise Failure("invalid_round", "Round record does not match pinned layout")
    return root, expected, target, round_path


def capture(args):
    root, directory, target, _ = _round_dir(args.record, args.relative_dest, "evidence", args.root)
    return _capture(root, directory, Path(args.source), target)


def _capture(root, directory, source, target=None):
    _reject_symlinks(directory, "Evidence directory contains a symlink")
    _reject_symlinks(source, "Evidence source contains a symlink")
    if not source.is_file():
        raise Failure("invalid_source", "Evidence source must be a regular file")
    parent = target.parent if target else directory
    parent.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():
        raise Failure("unsafe_path", "Pinned evidence directory is unavailable")
    temporary = None
    digest = hashlib.sha256()
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=parent, delete=False) as output:
            temporary = Path(output.name)
            with source.open("rb") as original:
                for chunk in iter(lambda: original.read(65536), b""):
                    digest.update(chunk)
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        automatic = target is None
        if automatic:
            target = directory / digest.hexdigest() / source.name
            _reject_symlinks(target, "Evidence destination contains a symlink")
            target.parent.mkdir(exist_ok=True)
        try:
            os.link(temporary, target)
        except FileExistsError:
            if not automatic or target.is_symlink() or not target.is_file():
                raise Failure("already_exists", "Evidence originals are immutable") from None
            with target.open('rb') as retained:
                if hashlib.file_digest(retained, 'sha256').digest() != digest.digest():
                    raise Failure('digest_mismatch', 'Retained evidence has changed')
    except OSError:
        raise Failure("evidence_write", "Evidence capture failed") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"path": target.relative_to(root).as_posix(), "sha256": digest.hexdigest(), **producer()}


def verify(args):
    _digest(args.sha256)
    if args.kind == "verify":
        helper = HOME / "bin/factory-run-layout"
        try:
            checked = subprocess.run(
                [str(helper), "verify", str(args.root), str(args.path), args.sha256],
                capture_output=True, text=True, check=True,
            )
            return {"kind": "retained-file", **json.loads(checked.stdout)}
        except (OSError, subprocess.CalledProcessError, ValueError):
            raise Failure("evidence_invalid", "Retained file verification failed") from None

    path = PurePosixPath(args.path)
    if path.is_absolute() or not args.path or any(part in ("", ".", "..") for part in path.parts):
        raise Failure("invalid_path", "Git evidence path must be repository-relative without traversal")
    path = path.as_posix()
    try:
        content = subprocess.run(
            ["git", "-C", str(args.root), "show", "--no-ext-diff", "--format=", "--end-of-options", f"{args.revision}:{path}"],
            capture_output=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        raise Failure("evidence_invalid", "Git revision or path could not be read") from None
    actual = hashlib.sha256(content).hexdigest()
    if actual != args.sha256:
        raise Failure("digest_mismatch", "Git evidence digest does not match")
    return {"kind": "git-revision", "revision": args.revision, "path": path, "sha256": actual}


def register(parser):
    actions = parser.add_subparsers(required=True)
    retained = actions.add_parser("verify", help="verify a retained file by SHA-256")
    retained.add_argument("root", type=Path)
    retained.add_argument("path", type=Path)
    retained.add_argument("sha256")
    retained.set_defaults(handler=verify, kind="verify")
    revision = actions.add_parser("revision", help="verify Git object bytes by SHA-256")
    revision.add_argument("revision")
    revision.add_argument("path")
    revision.add_argument("sha256")
    revision.set_defaults(handler=verify, kind="revision")
    action = actions.add_parser("capture", help="retain immutable bytes as round evidence")
    action.add_argument("record", type=Path)
    action.add_argument("source", type=Path)
    action.add_argument("relative_dest")
    action.set_defaults(handler=capture)
