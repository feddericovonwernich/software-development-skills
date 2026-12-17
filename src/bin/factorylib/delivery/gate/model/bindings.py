"""Review bindings."""
import hashlib
import json
import re

from ....core import Failure
from ...assignment import REVIEW_LANES
from .paths import posix_path, _split

BINDING_CATEGORIES = ('requirements', 'artifact', 'evidence')
MANIFEST_KEYS = set(BINDING_CATEGORIES) | {'revision', 'baseline_revision', 'snapshot', 'producers', 'slices', 'proof',
                                           'technical_artifact'}


def is_digest(value):
    """Whether a value is a lowercase SHA-256 digest."""
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def binding_digest(inputs):
    """The binding of a review: the SHA-256 of its canonical inputs."""
    encoded = json.dumps(inputs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def manifest_shape_valid(manifest):
    """Whether a binding manifest is a mapping with the three ordered categories and only known keys."""
    return isinstance(manifest, dict) and set(BINDING_CATEGORIES) <= set(manifest) and not set(manifest) - MANIFEST_KEYS


def check_draft_manifest(manifest, draft):
    """Refuse producers in a draft: the factory derives the accepted originals."""
    if draft and manifest is not None and 'producers' in manifest:
        raise Failure('invalid_manifest', 'Omit producers; the factory derives the accepted originals')


def valid_revision(value):
    """Whether a manifest revision names a commit or a snapshot digest."""
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value))


def bound_categories(manifest):
    """The manifest categories whose entries a binding holds, in order."""
    return (*BINDING_CATEGORIES, 'producers') if 'producers' in manifest else BINDING_CATEGORIES


def binding_entry(category, item, *, draft):
    """A manifest entry as bound, dict(path, sha256), and None; or None and the violation that refuses it.

    A draft may name a path alone, or leave its digest to the factory. Capture metadata describes the
    producing session, not the bytes being bound, and is dropped.
    """
    if draft and isinstance(item, str):
        item = {'path': item, 'sha256': None}
    if (category != 'producers' and isinstance(item, dict)
            and item.keys() == {'path', 'sha256', 'factoryBuild', 'factorySourceRevision'}
            and isinstance(item['factoryBuild'], str) and isinstance(item['factorySourceRevision'], str)
            and re.fullmatch(r'sha256:[0-9a-f]{64}|unknown', item['factoryBuild'])
            and re.fullmatch(r'[0-9a-f]{40}|unknown', item['factorySourceRevision'])):
        item = {'path': item['path'], 'sha256': item['sha256']}
    if not isinstance(item, dict) or set(item) != {"path", "sha256"}:
        return None, {"code": "invalid_manifest", "message": f"Invalid {category} entry"}
    relative, digest = item["path"], item["sha256"]
    if not isinstance(relative, str):
        return None, {"code": "invalid_path", "message": f"Invalid {category} path"}
    if not is_digest(digest) and not (draft and digest is None):
        return None, {"code": "invalid_digest", "message": f"Invalid {category} digest for {relative!r}"}
    return item, None


def safe_relative(relative):
    """Whether a manifest path is a plain relative POSIX path that stays inside the delivery root."""
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative:
        return False
    root, parts = _split(relative)
    return not (root or '..' in parts or posix_path(relative) != relative)


def technical_artifact(path, inputs):
    """The designated technical artifact, refused unless it is a bound artifact distinct from the supporting inputs."""
    technical = next((a for a in inputs['artifact'] if a['path'] == path), None)
    if not technical or any(technical['sha256'] == item['sha256']
                            for group in ('requirements', 'evidence', 'producers') for item in inputs.get(group, [])):
        raise Failure('invalid_manifest', 'Designate a retained technical artifact distinct from supporting inputs')
    return path


def technical_digest(inputs):
    """The digest of a binding's designated technical artifact, or None."""
    return next((a['sha256'] for a in inputs['artifact'] if a['path'] == inputs.get('technical_artifact')), None)


def snapshot_revision(snapshot, inputs, *, observe=None):
    """The revision of a scoped checkout snapshot, refused unless each path maps to a bound artifact and Git mode.

    A draft passes observe(name), the (mode, digest) of that checkout path or None; a draft may then name
    an artifact alone, and the snapshot must match the checkout. Such entries are completed in place.
    """
    if not isinstance(snapshot, dict) or not snapshot:
        raise Failure('invalid_snapshot', 'Expected a nonempty scoped checkout path map')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    content = {}
    for name, entry in snapshot.items():
        root, parts = _split(name)
        whole = [root, *parts] if root else parts
        if (not whole or root or posix_path(name) != name or '..' in parts
                or whole[0] in ('.git', '.sdlc') or '\\' in name or '\x00' in name):
            raise Failure('invalid_snapshot', 'Unsafe snapshot checkout path')
        if observe is not None:
            actual = observe(name)
            if isinstance(entry, str) and actual:
                entry = snapshot[name] = {'artifact': entry, 'mode': actual[0]}
        if entry is None:
            content[name] = None
        elif (isinstance(entry, dict) and set(entry) == {'artifact', 'mode'} and
              entry['mode'] in ('100644', '100755') and isinstance(entry['artifact'], str) and entry['artifact'] in artifacts):
            content[name] = (entry['mode'], artifacts[entry['artifact']])
        else:
            raise Failure('invalid_snapshot', 'Map each file to a retained artifact and Git mode, or null for deletion')
        if observe is not None and actual != content[name]:
            raise Failure('invalid_snapshot', f'Checkout differs from selected snapshot: {name}')
    revision = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if inputs.get('revision', revision) != revision:
        raise Failure('invalid_snapshot', 'Snapshot revision does not match retained content')
    return revision


def binding_reference(fields, record, run, ticket):
    """Whether a round is a valid binding reference for this delivery: its pin, a binding and a ledger."""
    return not (fields.get("record") != record or fields.get("run") != run or fields.get("ticket") != ticket
                or not isinstance(fields.get("binding"), str) or not isinstance(fields.get("assignments"), list))


def binding_drift(report):
    """Whether a binding inspection found the inputs drifted: no binding, or an original not verified."""
    return report["binding"] is None or any(change["status"] != "verified" for change in report["changes"])


def binding_impact(previous, assignments, binding, drift):
    """Whether a round's binding changed, and the review handoffs that change affects."""
    changed = drift or binding is None or previous != binding
    affected = []
    if changed:
        for item in assignments:
            if isinstance(item, dict) and item.get("role") in REVIEW_LANES:
                affected.append({key: item.get(key) for key in
                                 ("assignment", "role", "attempt", "dispatch", "sha256", "outcome")})
    return changed, affected
