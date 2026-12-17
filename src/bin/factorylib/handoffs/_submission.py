"""Dispatch-bound worker operations; publication stays in artifact."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

from ..core import Failure
from ..delivery.assignment import read_dispatch
from .evidence import _capture, _reject_symlinks, _round_dir


def check_worker(fields, paths):
    from ..delivery.execution import guard
    guard(paths['dispatch'])
    pin = os.environ.get('SOFTWARE_FACTORY_DISPATCH')
    if pin and pin != paths['dispatch']:
        raise Failure('worker_mismatch', 'Use the active worker dispatch')
    for name, key in (('RUN_ID', 'run'), ('WORKER_NAME', 'writer'), ('ASSIGNMENT_ID', 'assignment'),
                      ('TICKET_ID', 'ticket'), ('ATTEMPT', 'attempt')):
        value = os.environ.get('SOFTWARE_FACTORY_' + name)
        if value and value != str(fields[key]):
            raise Failure('worker_mismatch', f'Active worker {key} differs from the registered dispatch')


def active(paths):
    settlement = Path(paths['dispatch'] + '.settled.md')
    if settlement.exists() or settlement.is_symlink():
        raise Failure('launch_conflict', 'Cannot submit for a retired assignment')


def registered(args):
    from ..delivery.dispatch import _registered
    fields, paths, opened = _registered(args)
    check_worker(fields, paths)
    active(paths)
    args.record = opened['record']
    return fields, paths, Path(opened['delivery_root'])


def _reference(args, relative, root, paths):
    path = Path(relative)
    if path.is_absolute() or not path.parts or '..' in path.parts or path.as_posix() != relative:
        raise Failure('invalid_evidence', 'Use a retained delivery-root-relative evidence path')
    try:
        _, _, target, _ = _round_dir(args.record, relative, 'evidence', args.root)
    except Failure as exc:
        if getattr(args, 'verdict', None):
            from .handoff import bound_evidence
            for item in bound_evidence(paths, root):
                if item['path'] == relative:
                    return item
        raise Failure('invalid_evidence', 'Expected a registered round capture or an exact reviewed evidence path') from exc
    _reject_symlinks(target, 'Evidence path contains a symlink', code='invalid_evidence')
    if not target.is_file():
        raise Failure('invalid_evidence', 'Retained evidence must be a regular file')
    with target.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    if re.fullmatch('[0-9a-f]{64}', path.parent.name) and digest != path.parent.name:
        raise Failure('digest_mismatch', 'Retained evidence has changed')
    return {'path': relative, 'sha256': digest}


def _retain(tree, root, paths, source, *, authored=False):
    from ..recovery._progress import _product
    directory = Path(paths['evidence'])
    origin = Path(os.path.abspath(source))
    if authored or (origin.is_relative_to(root) and '/evidence/authored/' in origin.relative_to(root).as_posix()):
        directory /= 'authored'
    if origin.is_relative_to(tree):
        relative = origin.relative_to(tree)
        if _product(relative.as_posix()):
            # Preserve the exact origin across capture, --evidence-ref and artifact publish.
            directory = directory / 'worktree' / relative.parent
    return _capture(root, directory, source)


def collect(args, root, paths):
    entries = [_reference(args, ref, root, paths) for ref in args.evidence_ref]
    for source in args.evidence_file:
        entries.append(_retain(args.root, root, paths, source))
    if args.authored_evidence:
        entries.append(_retain(args.root, root, paths, args.authored_evidence, authored=True))
    return entries


def _submit(args):
    from .artifact import _IDENTITY, _publish_outcome, _read_body
    from .handoff import _REVIEWERS
    dispatch, paths, root = registered(args)
    if args.operation == 'context':
        _, body = read_dispatch(Path(paths['dispatch']))
        if dispatch['role'] in _REVIEWERS:
            from ..delivery.dispatch import review_sources
            from .handoff import review_inputs
            inputs = review_inputs(paths, root)
            dispatch['bound_evidence'] = inputs['evidence']
            roles = dispatch.pop('evidence_roles', {})
            snapshot = {root / entry['artifact'] for entry in inputs.get('snapshot', {}).values() if entry}
            sources = dispatch['review_sources'] = []
            for kind, path, _ in review_sources(paths, root, inputs):
                source = {'kind': kind, 'path': str(path)}
                if kind == 'current_evidence':
                    source['purpose'] = roles.get(str(path.relative_to(root)), 'Supporting evidence (no designated proof role)')
                elif kind == 'current_artifact' and path in snapshot and dispatch['gate'] in ('code', 'final', 'documentation'):
                    source['purpose'] = f"Candidate {inputs['revision']}: snapshot file"
                sources.append(source)
        return {**dispatch, 'body': body, 'delivery_root': str(root), 'round_file': paths['round'],
                'scratch_dir': str(root / 'scratch' / dispatch['assignment']), 'evidence_dir': paths['evidence']}
    if args.operation == 'capture':
        return _retain(args.root, root, paths, args.evidence or args.authored_evidence,
                       authored=args.authored_evidence is not None)
    if dispatch['role'] in _REVIEWERS:
        raise Failure('invalid_dispatch', 'Reviewers must submit an artifact verdict, including when blocked')
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_source', 'Outcome body must not be blank')
    evidence = collect(args, root, paths)
    if args.operation == 'complete' and not evidence:
        raise Failure('invalid_evidence', 'Complete work requires retained evidence')
    fields = {key: dispatch[key] for key in (*_IDENTITY, 'approved_inputs', 'approved_tests') if key in dispatch}
    fields.update(status='COMPLETE' if args.operation == 'complete' else 'BLOCKED', evidence=evidence)
    if args.operation == 'block':
        if args.disposition:
            fields['disposition'] = args.disposition
        if args.impediment is not None:
            fields['impediment'] = args.impediment
        if args.handoff is not None:
            fields['handoff'] = args.handoff
    try:
        return _publish_outcome(root, paths, fields, body, tree=args.root, sources=(args.body,), retry=True)
    except Failure as exc:
        if exc.code != 'continuation_required':
            raise
        from ..core import result
        # A checkpoint names the check that remains; an ordinary dispatch has only the refusal's reason (ADR-003).
        step = dispatch.get('milestone') or next((s for s in dispatch.get('steps', ()) if s['id'] == dispatch.get('step')),
                                                 None)
        return result({'action': 'continue_current_assignment', 'remaining': [step['check']] if step else []},
                      violations=[{'code': exc.code, 'message': str(exc)}])


def _details_json(value):
    try:
        details = json.loads(value)
        if not isinstance(details, dict):
            raise ValueError
        return details
    except ValueError as exc:
        raise argparse.ArgumentTypeError('Expected a JSON object') from exc


def register(actions):
    for operation in ('context', 'complete', 'block', 'capture'):
        action = actions.add_parser(operation)
        action.add_argument('dispatch', type=Path)
        action.set_defaults(handler=_submit, operation=operation)
        if operation == 'capture':
            source = action.add_mutually_exclusive_group(required=True)
            source.add_argument('--evidence', type=Path)
            source.add_argument('--authored-evidence', type=Path)
        elif operation != 'context':
            action.add_argument('--body', type=Path, required=True)
            action.add_argument('--evidence', dest='evidence_file', type=Path, action='append', default=[])
            action.add_argument('--evidence-ref', action='append', default=[])
            action.add_argument('--authored-evidence', type=Path)
        if operation == 'block':
            action.add_argument('--disposition', choices=('PARTIAL', 'IMPEDIMENT', 'NO_PROGRESS'))
            action.add_argument('--impediment', type=_details_json, metavar='JSON')
            action.add_argument('--handoff', type=_details_json, metavar='JSON')
