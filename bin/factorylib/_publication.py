"""Workflow receipts bind retained bytes, not the identity of a filesystem writer."""

import hashlib
import json
from pathlib import Path

from ._records import producer, publish
from .core import Failure, load_note


def receipt_path(outcome):
    return Path(str(outcome) + '.receipt.json')


def receipt_bytes(outcome):
    path = receipt_path(outcome)
    if path.resolve() != path or path.is_symlink() or (path.exists() and not path.is_file()):
        raise Failure('unsafe_path', 'Unsafe publication receipt')
    return path.read_bytes() if path.exists() else None


def _receipt(fields, dispatch_digest, outcome_digest, source):
    from .artifact import _IDENTITY
    from .handoff import _REVIEWERS
    return json.dumps({
        'operation': 'verdict' if fields['role'] in _REVIEWERS else 'outcome',
        'identity': {key: fields[key] for key in _IDENTITY},
        'producer': source,
        'dispatch_sha256': dispatch_digest,
        'outcome_sha256': outcome_digest,
        'evidence': fields.get('evidence', []),
    }, sort_keys=True) + '\n'


def verify_receipt(item, fields, digest):
    raw = receipt_bytes(item['outcome'])
    if raw is None:
        raise Failure('missing_receipt', 'Original lacks a factory publication receipt')
    source = {key: fields.get(key) for key in ('factoryBuild', 'factorySourceRevision')}
    try:
        expected = _receipt(fields, item['sha256'], digest, source)
    except (KeyError, TypeError, ValueError, RecursionError):
        raise Failure('invalid_receipt', 'Original cannot match a publication receipt') from None
    if raw != expected.encode():
        raise Failure('invalid_receipt', 'Publication receipt conflicts with the retained original')


def publish_outcome(root, paths, fields, text):
    # Under the round lock, write the commitment first. Never mint one for an
    # existing outcome, even when an unsupported original has identical bytes.
    target = Path(paths['outcome'])
    ledger, _ = load_note(Path(paths['round']))
    item = next(row for row in ledger['assignments'] if row['dispatch'] == paths['dispatch'])
    dispatch = Path(paths['dispatch'])
    if (dispatch.resolve() != dispatch or not dispatch.is_relative_to(root) or
            hashlib.sha256(dispatch.read_bytes()).hexdigest() != item['sha256']):
        raise Failure('dispatch_digest', 'Dispatch changed before publication')
    content = text.encode()
    receipt = _receipt(fields, item['sha256'], hashlib.sha256(content).hexdigest(), producer())
    existing = receipt_bytes(target)
    if target.exists():
        if not target.is_file() or target.read_bytes() != content:
            raise FileExistsError(target)
        if existing is None:
            raise Failure('missing_receipt', 'Cannot adopt an unsupported original')
    elif 'outcome_sha256' in item:
        raise Failure('outcome_missing', 'Cannot recreate an accepted original')
    if existing is None:
        publish(receipt_path(target), receipt)
    elif existing != receipt.encode():
        raise Failure('invalid_receipt', 'Retry conflicts with the original publication receipt')
    if not target.exists():
        publish(target, text)
