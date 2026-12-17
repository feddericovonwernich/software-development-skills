"""Workflow receipts bind retained bytes, not the identity of a filesystem writer."""

import hashlib
import json
from pathlib import Path

from .._records import producer, publish
from ..core import Failure
from ..delivery.assignment import (
    authored_twin, evidence_directory, execution_output, proof_exclusions, publication_writes, receipt_operation,
)
from ..delivery.gate import read_round


def worktree_input(item, *, authored_only=False):
    """Only the capture path, never a filename or digest collision, identifies an input."""
    _, _, capture = item['path'].partition('/evidence/')
    if authored_only and not capture.startswith('authored/'):
        return
    origin = capture.removeprefix('authored/')
    if origin.startswith('worktree/'):
        path = Path(origin.removeprefix('worktree/'))
        if path.parent.name == item.get('sha256'):
            return (path.parent.parent / path.name).as_posix()


def evidence_facts(root, path, digest):
    """What the Assignment's execution_output asks of a retained file: an authored capture of the same bytes
    beside it, and blank bytes."""
    twin = authored_twin(path, digest)
    empty = True
    try:
        with (Path(root) / path).open('rb') as stream:
            empty = not any(chunk.strip() for chunk in iter(lambda: stream.read(65536), b''))
    except OSError:
        pass
    return {'authored': bool(twin) and (Path(root) / twin).is_dir(), 'empty': empty}


def execution_proof(tree, dispatch, evidence, progress, sources, *, fresh):
    from .._layout import layout
    from .handoff import _evidence
    from .round import layout_args

    root = Path(layout('open', dispatch['record'], '--worktree', tree)['delivery_root'])
    _evidence(evidence, root)
    paths = layout(*layout_args(dispatch['record'], dispatch['gate'], dispatch['round'], dispatch['scope']),
                   '--worktree', tree)
    directory = Path(paths['evidence'])
    excluded = proof_exclusions(dispatch, progress, evidence, [worktree_input(item) for item in evidence], fresh)
    for source in sources:
        with Path(source).open('rb') as stream:
            excluded.add(hashlib.file_digest(stream, 'sha256').hexdigest())
    own = directory.relative_to(root).as_posix() if directory.is_relative_to(root) else None
    proof = set()
    for item in evidence:
        digest = item['sha256']
        # Only execution output captured in this round proves this submission ran (ADR-025).
        if digest in excluded or own is None or evidence_directory(item['path']) != own:
            continue
        if execution_output(item['path'], digest, **evidence_facts(root, item['path'], digest)) is None:
            proof.add(digest)
    return sorted(proof)


def receipt_path(outcome):
    return Path(str(outcome) + '.receipt.json')


def receipt_bytes(outcome):
    path = receipt_path(outcome)
    if path.resolve() != path or path.is_symlink() or (path.exists() and not path.is_file()):
        raise Failure('unsafe_path', 'Unsafe publication receipt')
    return path.read_bytes() if path.exists() else None


def _receipt(fields, dispatch_digest, outcome_digest, source):
    from .artifact import _IDENTITY
    return json.dumps({
        'operation': receipt_operation(fields['role']),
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
    ledger, _ = read_round(Path(paths['round']))
    item = next(row for row in ledger['assignments'] if row['dispatch'] == paths['dispatch'])
    dispatch = Path(paths['dispatch'])
    if (dispatch.resolve() != dispatch or not dispatch.is_relative_to(root) or
            hashlib.sha256(dispatch.read_bytes()).hexdigest() != item['sha256']):
        raise Failure('dispatch_digest', 'Dispatch changed before publication')
    content = text.encode()
    receipt = _receipt(fields, item['sha256'], hashlib.sha256(content).hexdigest(), producer())
    existing = receipt_bytes(target)
    published = target.exists()
    if published and (not target.is_file() or target.read_bytes() != content):
        raise FileExistsError(target)
    write_receipt, write_outcome = publication_writes(published, 'outcome_sha256' in item, existing, receipt.encode())
    if write_receipt:
        publish(receipt_path(target), receipt)
    if write_outcome:
        publish(target, text)
