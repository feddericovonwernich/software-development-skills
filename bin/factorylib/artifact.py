"""Publish immutable originals for an authorized delivery assignment."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from ._layout import layout
from ._records import publish, render
from .core import Failure, load_note
from .evidence import _reject_symlinks


_IDENTITY = ("record", "run", "ticket", "gate", "scope", "round", "decision", "binding", "mode",
             "role", "writer", "assignment", "attempt", "outcome")
_ROLES = {"author", "fixer", "verifier", "independent", "contextual-a", "fresh-b"}


def _assignment(record, worktree, gate, scope, round_number, assignment_id=None, role=None, attempt=None):
    options = ["paths", record, gate, str(round_number)]
    if scope == "plan" or (scope and re.fullmatch(r"slice-[0-9]{2,6}", scope)):
        options += ["--scope", scope]
    info = layout(*options, "--worktree", worktree)
    round_path = Path(info["round"])
    if round_path.is_symlink() or not round_path.is_file():
        raise Failure("invalid_round", "Pinned round record is unavailable")
    fields, _ = load_note(round_path)
    opened = layout("open", record, "--worktree", worktree)
    actual_scope = fields.get("scope")
    if (fields.get("record") != str(Path(record).resolve()) or fields.get("run") != opened["run"] or
            fields.get("ticket") != opened["ticket"] or fields.get("gate") != gate or
            (scope is not None and actual_scope != scope) or
            (scope is None and actual_scope not in ("ticket", "cumulative")) or fields.get("round") != round_number):
        raise Failure("invalid_round", "Round record does not match pinned layout")
    assignments = fields.get("assignments")
    if not isinstance(assignments, list):
        raise Failure("invalid_round", "Round has no assignment ledger")
    matches = [item for item in assignments if isinstance(item, dict) and
               (assignment_id is None or item.get("assignment") == assignment_id) and
               (role is None or item.get("role") == role) and (attempt is None or item.get("attempt") == attempt)]
    if len(matches) != 1:
        raise Failure("assignment_missing", "Destination does not identify exactly one round assignment")
    item = matches[0]
    if item.get("role") not in _ROLES or not isinstance(item.get("attempt"), int) or not isinstance(item.get("writer"), str):
        raise Failure("invalid_assignment", "Round assignment is malformed")
    opts = ["paths", record, gate, str(round_number)]
    if scope == "plan" or (scope and re.fullmatch(r"slice-[0-9]{2,6}", scope)):
        opts += ["--scope", scope]
    opts += ["--role", item["role"], "--attempt", str(item["attempt"]), "--worktree", worktree]
    paths = layout(*opts)
    dispatch_path = Path(paths["dispatch"])
    if (item.get("dispatch") != str(dispatch_path) or item.get("outcome") != paths["outcome"] or
            not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))) or
            dispatch_path.is_symlink() or not dispatch_path.is_file()):
        raise Failure("invalid_assignment", "Round assignment does not match its canonical dispatch")
    content = dispatch_path.read_bytes()
    if hashlib.sha256(content).hexdigest() != item["sha256"]:
        raise Failure("dispatch_digest", "Dispatch no longer matches its recorded digest")
    dispatch, _ = load_note(dispatch_path)
    identity = {key: dispatch.get(key) for key in _IDENTITY}
    expected = {"record": str(Path(record).resolve()), "run": opened["run"], "ticket": opened["ticket"],
                "gate": gate, "scope": actual_scope, "round": round_number, "role": item["role"],
                "writer": item["writer"], "assignment": item["assignment"], "attempt": item["attempt"],
                "outcome": paths["outcome"]}
    if any(identity.get(key) != value for key, value in expected.items()):
        raise Failure("dispatch_identity", "Dispatch identity conflicts with the round assignment")
    for key in ("decision", "binding", "mode"):
        if identity[key] != fields.get(key):
            raise Failure("dispatch_identity", "Dispatch identity conflicts with the round record")
    return {key: identity[key] for key in _IDENTITY}, paths


def _final_report_identity(record, worktree):
    opened = layout("open", record, "--worktree", worktree)
    ticket_run = Path(opened["ticket_run"])
    _reject_symlinks(ticket_run, "Pinned ticket run contains a symlink")
    if not ticket_run.is_file():
        raise Failure("invalid_run", "Pinned ticket run is unavailable")
    fields, _ = load_note(ticket_run)
    if (fields.get("record") != str(Path(record).resolve()) or fields.get("run") != opened["run"] or
            fields.get("ticket") != opened["ticket"]):
        raise Failure("invalid_run", "Pinned ticket run does not match the delivery record")
    owner = fields.get("owner", "orchestrator")
    if not isinstance(owner, str) or not owner.strip():
        raise Failure("invalid_run", "Pinned ticket run owner is invalid")
    return {"run": opened["run"], "ticket": opened["ticket"], "writer": owner}


def _publish(args):
    fields_path, body_path = Path(args.fields), Path(args.body)
    _reject_symlinks(fields_path, "Artifact fields contain a symlink")
    _reject_symlinks(body_path, "Artifact body contains a symlink")
    root = Path(layout("open", args.record, "--worktree", args.root)["delivery_root"])
    relative = args.relative_dest
    target = root / relative
    if relative == "final-verification-report.md":
        identity = _final_report_identity(args.record, args.root)
    else:
        parts = PurePosixPath(relative).parts
        index = next((i for i, part in enumerate(parts) if re.fullmatch(r"round-[0-9]{2,}", part)), -1)
        if (PurePosixPath(relative).is_absolute() or index not in (1, 2) or index + 1 >= len(parts) or
                any(part in ("", ".", "..") for part in parts)):
            raise Failure("invalid_path", "Artifact destination must be an assigned round outcome")
        gate, scope = parts[0], parts[1] if index == 2 else None
        tail = parts[index + 1:]
        if scope and scope != "plan" and not re.fullmatch(r"slice-[0-9]{2,6}", scope):
            raise Failure("invalid_path", "Invalid round scope")
        if tail[0] == "review" and len(tail) == 4:
            lane, attempt_part, filename = "/".join(tail[:2]), tail[2], tail[3]
            role = tail[1]
        elif tail[0] in ("author", "fixer", "verifier", "independent") and len(tail) == 3:
            lane, attempt_part, filename = tail[0], tail[1], tail[2]
            role = tail[0]
        else:
            raise Failure("invalid_path", "Artifact destination must be a registered assignment outcome")
        if role not in _ROLES or not re.fullmatch(r"attempt-[0-9]{2,}", attempt_part):
            raise Failure("invalid_path", "Invalid assignment lane or attempt")
        expected_name = "verdict.md" if lane.startswith("review/") else "outcome.md"
        if filename != expected_name:
            raise Failure("invalid_artifact", "Only the lane's immutable outcome or verdict can be published")
        identity, paths = _assignment(args.record, args.root, gate, scope, int(parts[index][6:]),
                                      role=role, attempt=int(attempt_part[8:]))
        if target != Path(paths["outcome"]):
            raise Failure("invalid_path", "Artifact is outside the assigned outcome path")
    if not fields_path.is_file() or not body_path.is_file():
        raise Failure("invalid_source", "Artifact fields and body must be regular files")
    try:
        fields = json.loads(fields_path.read_text(encoding="utf-8"))
        body = body_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, ValueError):
        raise Failure("invalid_source", "Cannot read artifact fields or body") from None
    if not isinstance(fields, dict) or not isinstance(body, str) or fields.get("writer") != identity["writer"]:
        raise Failure("writer_mismatch", "Artifact writer must match the assigned or pinned writer")
    if any(key in fields and fields[key] != value for key, value in identity.items()):
        raise Failure("identity_conflict", "Artifact fields conflict with verified identity")
    fields = {**fields, **identity}
    if target.is_symlink():
        raise Failure("unsafe_path", "Artifact destination must not be a symlink")
    current = root
    for part in target.relative_to(root).parts[:-1]:
        current /= part
        if current.is_symlink():
            raise Failure("unsafe_path", "Artifact destination contains a symlink")
        current.mkdir(exist_ok=True)
    try:
        publish(target, render(fields, body))
    except FileExistsError:
        raise Failure("already_exists", "Published artifacts are immutable") from None
    except OSError:
        raise Failure("artifact_write", "Artifact publication failed") from None
    return {"path": target.relative_to(root).as_posix()}


def register(parser):
    action = parser.add_subparsers(required=True).add_parser("publish")
    action.add_argument("record", type=Path)
    action.add_argument("relative_dest")
    action.add_argument("--fields", required=True)
    action.add_argument("--body", required=True)
    action.set_defaults(handler=_publish)
