"""Validate ordered review inputs and compute their content binding."""

import hashlib
from pathlib import Path, PurePosixPath

from .._layout import layout
from ..core import Failure, result
# round create asks binding_digest through this command.
from ..delivery.gate import (
    binding_digest, binding_drift, binding_entry, binding_impact, binding_reference, bound_categories,
    check_draft_manifest, is_digest, manifest_shape_valid, parse_binding_manifest, read_round, safe_relative,
    snapshot_revision, technical_artifact, valid_revision,
)


def _safe_original(root, relative):
    if not safe_relative(relative):
        return None, "unsafe"
    path = PurePosixPath(relative)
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


def _analyze(record, manifest_path, expected=None, *, draft=False):
    record = Path(record).resolve()
    opened = layout("open", record)
    root = Path(opened["delivery_root"])
    errors, changes, inputs = [], [], {}
    if expected is not None and not is_digest(expected):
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
    if not manifest_shape_valid(manifest):
        errors.append({"code": "invalid_manifest", "message": "Manifest must contain requirements, artifact, and evidence lists"})
        manifest = None

    check_draft_manifest(manifest, draft)
    syntactically_valid = manifest is not None
    if manifest is not None:
        for field in ("revision", "baseline_revision"):
            if field in manifest:
                value = manifest[field]
                if not valid_revision(value):
                    errors.append({"code": "invalid_revision", "message": f"Manifest {field} must be a commit or snapshot digest"})
                    syntactically_valid = False
                else:
                    inputs[field] = value
        for field in ('slices', 'proof'):
            if field in manifest:
                inputs[field] = manifest[field]
        for category in bound_categories(manifest):
            entries = manifest[category]
            if not isinstance(entries, list):
                errors.append({"code": "invalid_manifest", "message": f"{category} must be an ordered list"})
                inputs[category] = []
                syntactically_valid = False
                continue
            validated, seen = [], set()
            for item in entries:
                item, error = binding_entry(category, item, draft=draft)
                if error:
                    errors.append(error)
                    syntactically_valid = False
                    continue
                relative, digest = item["path"], item["sha256"]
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
        inputs['technical_artifact'] = technical_artifact(manifest['technical_artifact'], inputs)
    if syntactically_valid and 'snapshot' in manifest:
        snapshot = manifest['snapshot']
        observe = (lambda name: checkout_entry(Path(opened['worktree']), name)) if draft else None
        revision = snapshot_revision(snapshot, inputs, observe=observe)
        inputs.update(snapshot=snapshot, revision=revision)
    binding = None
    if syntactically_valid and not draft:
        binding = binding_digest(inputs)
        if expected is not None and is_digest(expected) and binding != expected:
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
        if not binding_reference(fields, str(record), opened["run"], opened["ticket"]):
            raise ValueError
        previous = fields.get("binding")
        assignments = fields.get("assignments")
    except (OSError, ValueError, Failure):
        return {"round": requested, "status": "invalid", "changed": None, "affected_review_refs": []}, {
            "code": "invalid_round", "message": f"Cannot validate round reference: {requested}"}
    changed, affected = binding_impact(previous, assignments, binding, drift)
    return {"round": relative.as_posix(), "status": "changed" if changed else "current",
            "previous_binding": previous, "binding": binding, "changed": changed,
            "affected_review_refs": affected}, None


def inspect(args):
    record, opened, report, errors = _analyze(args.record, args.manifest, args.expected)
    round_impacts, round_errors = [], []
    drift = binding_drift(report)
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
