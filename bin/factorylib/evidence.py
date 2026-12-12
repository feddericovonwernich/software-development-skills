"""Verify retained files and Git-bound evidence."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

from .core import Failure


def _digest(value):
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise Failure("invalid_digest", "SHA-256 must be 64 lowercase hexadecimal characters")


def verify(args):
    _digest(args.sha256)
    if args.kind == "verify":
        helper = Path(__file__).resolve().parents[1] / "factory-run-layout"
        try:
            checked = subprocess.run(
                [str(helper), "verify", str(args.root), str(args.path), args.sha256],
                capture_output=True, text=True, check=True,
            )
            return {"kind": "retained-file", **json.loads(checked.stdout)}
        except (OSError, subprocess.CalledProcessError, ValueError) as exc:
            raise Failure("evidence_invalid", "Retained file verification failed") from exc

    path = PurePosixPath(args.path)
    if path.is_absolute() or not args.path or any(part in ("", ".", "..") for part in path.parts):
        raise Failure("invalid_path", "Git evidence path must be repository-relative without traversal")
    path = path.as_posix()
    try:
        content = subprocess.run(
            ["git", "-C", str(args.root), "show", "--no-ext-diff", "--format=", "--end-of-options", f"{args.revision}:{path}"],
            capture_output=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise Failure("evidence_invalid", "Git revision or path could not be read") from exc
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
