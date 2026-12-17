"""Validate ordered review inputs and compute their content binding."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from .._layout import layout
from ..core import Failure, result
from ..delivery.assignment import REVIEW_LANES
from ..delivery.gate import parse_binding_manifest, read_round

_CATEGORIES = ("requirements", "artifact", "evidence")
_REVIEW_ROLES = REVIEW_LANES


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _safe_original(root, relative):
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative:
        return None, "unsafe"
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts) or path.as_posix() != relative:
        return None, "unsafe"
    candidate = root.joinpath(*path.parts)
    current = root
    for part in path.parts:
        current /= part
        if current.is_symlink():
            return None, "unsafe"
    if not candidate.exists():
        return candidate, "missing"
    if candidate.resolve() != candidate or not candidate.is_file():
        return None, "unsafe"
    return candidate, "safe"


def checkout_entry(root, name):
    path = root / name
    if path.resolve() != path or path.is_symlink():
        raise Failure('invalid_snapshot', 'Unsafe checkout snapshot path')
    if not path.exists():
        return None
    if not path.is_file():
        raise Failure('invalid_snapshot', 'Scoped checkout path is not a regular file')
    mode = '100755' if path.stat().st_mode & 0o100 else '100644'
    return mode, hashlib.sha256(path.read_bytes()).hexdigest()


def binding_digest(inputs):
    encoded = json.dumps(inputs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _analyze(record, manifest_path, expected=None, *, draft=False):
    record = Path(record).resolve()
    opened = layout("open", record)
    root = Path(opened["delivery_root"])
    errors, changes, inputs = [], [], {}
    if expected is not None and not _digest(expected):
        errors.append({"code": "invalid_digest", "message": "Expected binding must be lowercase SHA-256"})
    manifest_path = Path(manifest_path)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        errors.append({"code": "invalid_manifest", "message": "Binding manifest must be a regular file"})
        manifest = None
    else:
        try:
            manifest = parse_binding_manifest(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            manifest = None
            errors.append({"code": "invalid_manifest", "message": "Cannot read binding manifest"})
    allowed_keys = set(_CATEGORIES) | {"revision", "baseline_revision", "snapshot", "producers", "slices", "proof", "technical_artifact"}
    if (not isinstance(manifest, dict) or not set(_CATEGORIES) <= set(manifest) or
            set(manifest) - allowed_keys):
        errors.append({"code": "invalid_manifest", "message": "Manifest must contain requirements, artifact, and evidence lists"})
        manifest = None

    if draft and manifest is not None and 'producers' in manifest:
        raise Failure('invalid_manifest', 'Omit producers; the factory derives the accepted originals')
    syntactically_valid = manifest is not None
    if manifest is not None:
        for field in ("revision", "baseline_revision"):
            if field in manifest:
                value = manifest[field]
                if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value):
                    errors.append({"code": "invalid_revision", "message": f"Manifest {field} must be a commit or snapshot digest"})
                    syntactically_valid = False
                else:
                    inputs[field] = value
        for field in ('slices', 'proof'):
            if field in manifest:
                inputs[field] = manifest[field]
        for category in (*_CATEGORIES, 'producers') if 'producers' in manifest else _CATEGORIES:
            entries = manifest[category]
            if not isinstance(entries, list):
                errors.append({"code": "invalid_manifest", "message": f"{category} must be an ordered list"})
                inputs[category] = []
                syntactically_valid = False
                continue
            validated, seen = [], set()
            for item in entries:
                if draft and isinstance(item, str):
                    item = {'path': item, 'sha256': None}
                # Capture metadata describes the producing session, not the bytes being bound.
                if (category != 'producers' and isinstance(item, dict)
                        and item.keys() == {'path', 'sha256', 'factoryBuild', 'factorySourceRevision'}
                        and isinstance(item['factoryBuild'], str) and isinstance(item['factorySourceRevision'], str)
                        and re.fullmatch(r'sha256:[0-9a-f]{64}|unknown', item['factoryBuild'])
                        and re.fullmatch(r'[0-9a-f]{40}|unknown', item['factorySourceRevision'])):
                    item = {'path': item['path'], 'sha256': item['sha256']}
                if not isinstance(item, dict) or set(item) != {"path", "sha256"}:
                    errors.append({"code": "invalid_manifest", "message": f"Invalid {category} entry"})
                    syntactically_valid = False
                    continue
                relative, digest = item["path"], item["sha256"]
                if not isinstance(relative, str):
                    errors.append({"code": "invalid_path", "message": f"Invalid {category} path"})
                    syntactically_valid = False
                    continue
                if not _digest(digest) and not (draft and digest is None):
                    errors.append({"code": "invalid_digest", "message": f"Invalid {category} digest for {relative!r}"})
                    syntactically_valid = False
                    continue
                candidate, safety = _safe_original(root, relative)
                if relative in seen:
                    errors.append({"code": "invalid_manifest", "message": f"Duplicate {category} path: {relative}"})
                    syntactically_valid = False
                seen.add(relative)
                change = {"category": category, "path": relative, "expected_sha256": digest}
                if safety == "unsafe":
                    change["status"] = "unsafe"
                    errors.append({"code": "unsafe_path", "message": f"{category} path is not a safe in-run original: {relative}"})
                    syntactically_valid = False
                elif safety == "missing":
                    change["status"] = "missing"
                    errors.append({"code": "missing_original", "message": f"Missing {category} original: {relative}"})
                else:
                    actual = hashlib.sha256()
                    try:
                        with candidate.open("rb") as stream:
                            for chunk in iter(lambda: stream.read(65536), b""):
                                actual.update(chunk)
                        actual_digest = actual.hexdigest()
                        change["actual_sha256"] = actual_digest
                        if draft and digest is None:
                            digest = actual_digest
                            change['expected_sha256'] = digest
                        layout("verify", root, candidate, digest)
                        change["status"] = "verified"
                    except Failure:
                        change["status"] = "changed" if actual_digest != digest else "invalid"
                        errors.append({"code": "digest_mismatch" if actual_digest != digest else "invalid_original",
                                       "message": f"{category} original failed verification: {relative}"})
                    except OSError:
                        change["status"] = "unreadable"
                        errors.append({"code": "invalid_original", "message": f"Cannot read {category} original: {relative}"})
                changes.append(change)
                validated.append({"path": relative, "sha256": digest})
            inputs[category] = validated
    if syntactically_valid and 'technical_artifact' in manifest:
        path = manifest['technical_artifact']
        technical = next((a for a in inputs['artifact'] if a['path'] == path), None)
        if not technical or any(technical['sha256'] == item['sha256']
                                for group in ('requirements', 'evidence', 'producers') for item in inputs.get(group, [])):
            raise Failure('invalid_manifest', 'Designate a retained technical artifact distinct from supporting inputs')
        inputs['technical_artifact'] = path
    if syntactically_valid and 'snapshot' in manifest:
        snapshot = manifest['snapshot']
        if not isinstance(snapshot, dict) or not snapshot:
            raise Failure('invalid_snapshot', 'Expected a nonempty scoped checkout path map')
        artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
        content = {}
        for name, entry in snapshot.items():
            relative = PurePosixPath(name)
            if (not relative.parts or relative.is_absolute() or relative.as_posix() != name or '..' in relative.parts
                    or relative.parts[0] in ('.git', '.sdlc') or '\\' in name or '\x00' in name):
                raise Failure('invalid_snapshot', 'Unsafe snapshot checkout path')
            if draft:
                actual = checkout_entry(Path(opened['worktree']), name)
                if isinstance(entry, str) and actual:
                    entry = snapshot[name] = {'artifact': entry, 'mode': actual[0]}
            if entry is None:
                content[name] = None
            elif (isinstance(entry, dict) and set(entry) == {'artifact', 'mode'} and
                  entry['mode'] in ('100644', '100755') and isinstance(entry['artifact'], str) and entry['artifact'] in artifacts):
                content[name] = (entry['mode'], artifacts[entry['artifact']])
            else:
                raise Failure('invalid_snapshot', 'Map each file to a retained artifact and Git mode, or null for deletion')
            if draft and actual != content[name]:
                raise Failure('invalid_snapshot', f'Checkout differs from selected snapshot: {name}')
        revision = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if inputs.get('revision', revision) != revision:
            raise Failure('invalid_snapshot', 'Snapshot revision does not match retained content')
        inputs.update(snapshot=snapshot, revision=revision)
    binding = None
    if syntactically_valid and not draft:
        binding = binding_digest(inputs)
        if expected is not None and _digest(expected) and binding != expected:
            errors.append({"code": "binding_mismatch", "message": "Computed binding does not match expected SHA-256"})
    report = {"binding": binding, "inputs": inputs, "changes": changes, "verified": not errors}
    return record, opened, report, errors


def inspect_binding(record, manifest_path, expected=None, *, draft=False):
    _, _, report, errors = _analyze(record, manifest_path, expected, draft=draft)
    if errors:
        raise Failure(errors[0]["code"], errors[0]["message"])
    return report


def _round_impact(round_file, record, opened, binding, drift):
    root = Path(opened["delivery_root"])
    requested = str(round_file)
    path = Path(round_file)
    path = path if path.is_absolute() else root / path
    try:
        if path.is_symlink() or path.resolve() != path.absolute() or not path.is_file():
            raise ValueError
        relative = path.relative_to(root)
        if relative.name != "round.md":
            raise ValueError
        fields, _ = read_round(path)
        if (fields.get("record") != str(record) or fields.get("run") != opened["run"] or
                fields.get("ticket") != opened["ticket"]):
            raise ValueError
        previous = fields.get("binding")
        assignments = fields.get("assignments")
        if not isinstance(previous, str) or not isinstance(assignments, list):
            raise ValueError
    except (OSError, ValueError, Failure):
        return {"round": requested, "status": "invalid", "changed": None, "affected_review_refs": []}, {
            "code": "invalid_round", "message": f"Cannot validate round reference: {requested}"}
    changed = drift or binding is None or previous != binding
    affected = []
    if changed:
        for item in assignments:
            if isinstance(item, dict) and item.get("role") in _REVIEW_ROLES:
                affected.append({key: item.get(key) for key in
                                 ("assignment", "role", "attempt", "dispatch", "sha256", "outcome")})
    return {"round": relative.as_posix(), "status": "changed" if changed else "current",
            "previous_binding": previous, "binding": binding, "changed": changed,
            "affected_review_refs": affected}, None


def inspect(args):
    record, opened, report, errors = _analyze(args.record, args.manifest, args.expected)
    round_impacts, round_errors = [], []
    drift = report["binding"] is None or any(change["status"] != "verified" for change in report["changes"])
    for round_file in args.round:
        impact, error = _round_impact(round_file, record, opened, report["binding"], drift)
        round_impacts.append(impact)
        if error:
            round_errors.append(error)
    report["round_changes"] = round_impacts
    return result(report, violations=[*errors, *round_errors])


def register(parser):
    action = parser.add_subparsers(required=True).add_parser("inspect")
    action.add_argument("record", type=Path)
    action.add_argument("manifest", type=Path)
    action.add_argument("--expected")
    action.add_argument("--round", action="append", default=[])
    action.set_defaults(handler=inspect)
