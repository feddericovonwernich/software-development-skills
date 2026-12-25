"""Dispatch-bound worker operations; publication stays in artifact."""

import argparse
import hashlib
import os
import re
from pathlib import Path

from . import _scratch
from ..core import Failure, parse_input
from ..delivery.assignment import (
    BLOCK_DISPOSITIONS, REVIEW_LANES, read_dispatch, remaining_checks, require_complete_evidence, require_producer,
    require_worker, source_purpose, task_sheet,
)
from .evidence import _capture, _reject_symlinks, _round_dir


def check_worker(fields, paths):
    from .execution import guard
    guard(paths['dispatch'])
    require_worker(fields, paths['dispatch'], os.environ)


def active(paths):
    settlement = Path(paths['dispatch'] + '.settled.md')
    if settlement.exists() or settlement.is_symlink():
        raise Failure('launch_conflict', 'Cannot submit for a retired assignment')


def registered(args):
    from .dispatch import _registered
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
    from ._progress import _product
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
    dispatch, paths, root = registered(args)
    if args.operation == 'context':
        _, body = read_dispatch(Path(paths['dispatch']))
        scratch = _scratch.path(root, dispatch['assignment'])
        feedback = os.environ.get('SOFTWARE_FACTORY_FEEDBACK_ROOT')
        sheet = task_sheet(dispatch, body, worktree=args.root, scratch=scratch, path=paths['dispatch'],
                           feedback=feedback and Path(feedback) / f"{dispatch['assignment']}.md")
        if dispatch['role'] in REVIEW_LANES:
            from ._review_packet import lane_sources, review_sources
            from .handoff import review_inputs
            inputs = review_inputs(paths, root)
            dispatch['bound_evidence'] = inputs['evidence']
            roles = dispatch.pop('evidence_roles', {})
            artifacts = dispatch.pop('artifact_roles', None)
            snapshot = {root / entry['artifact'] for entry in inputs.get('snapshot', {}).values() if entry}
            sources = dispatch['review_sources'] = []
            for kind, path, _ in review_sources(paths, root, inputs):
                source = {'kind': kind, 'path': str(path)}
                # Review inputs sit under the root; the dispatch and lifecycle policy need no relative path.
                relative = str(path.relative_to(root)) if path.is_relative_to(root) else None
                purpose = source_purpose(kind, relative, roles, path in snapshot, dispatch['gate'], inputs, artifacts)
                if purpose is not None:
                    source['purpose'] = purpose
                sources.append(source)
            sources += [dict(kind=kind, path=str(path), purpose=purpose) for kind, path, _, purpose in lane_sources(paths)]
            dispatch.pop('lane_inputs', None)
        if args.view and sheet is None:
            raise Failure('invalid_dispatch', 'A reviewer has no task sheet; read its context without --text')
        return {**dispatch, 'body': body, 'delivery_root': str(root), 'round_file': paths['round'],
                'scratch_dir': str(scratch), 'evidence_dir': paths['evidence'], **({'sheet': sheet} if sheet else {})}
    if args.operation == 'capture':
        return _retain(args.root, root, paths, args.evidence or args.authored_evidence,
                       authored=args.authored_evidence is not None)
    require_producer(dispatch['role'])
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_source', 'Outcome body must not be blank')
    evidence = collect(args, root, paths)
    status = 'COMPLETE' if args.operation == 'complete' else 'BLOCKED'
    require_complete_evidence(status, evidence)
    fields = {key: dispatch[key] for key in (*_IDENTITY, 'approved_inputs', 'approved_tests') if key in dispatch}
    fields.update(status=status, evidence=evidence)
    if args.operation == 'block':
        if args.disposition:
            fields['disposition'] = args.disposition
        if args.impediment is not None:
            fields['impediment'] = args.impediment
        if args.handoff is not None:
            fields['handoff'] = args.handoff
    elif args.gap_reasons is not None:
        fields['gap_reasons'] = args.gap_reasons
    try:
        return _publish_outcome(root, paths, fields, body, tree=args.root, sources=(args.body,), retry=True)
    except Failure as exc:
        if exc.code != 'continuation_required':
            raise
        from ..core import result
        # A checkpoint names the check that remains; an ordinary dispatch has only the refusal's reason (ADR-003).
        return result({'action': 'continue_current_assignment', 'remaining': remaining_checks(dispatch)},
                      violations=[{'code': exc.code, 'message': str(exc)}])


def _details_json(value):
    try:
        details = parse_input(value)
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
        if operation == 'context':
            action.add_argument('--text', dest='view', action='store_const', const='sheet',
                                help='Print only the task sheet of an author, fixer or verifier, as Markdown')
        if operation == 'capture':
            source = action.add_mutually_exclusive_group(required=True)
            source.add_argument('--evidence', type=Path)
            source.add_argument('--authored-evidence', type=Path)
        elif operation != 'context':
            action.add_argument('--body', type=Path, required=True)
            action.add_argument('--evidence', dest='evidence_file', type=Path, action='append', default=[])
            action.add_argument('--evidence-ref', action='append', default=[])
            action.add_argument('--authored-evidence', type=Path)
        if operation == 'complete':
            action.add_argument('--gap-reasons', type=_details_json, metavar='JSON',
                                help='why each gap of the ruling that was left unchanged stays, by its id')
        if operation == 'block':
            action.add_argument('--disposition', choices=BLOCK_DISPOSITIONS)
            action.add_argument('--impediment', type=_details_json, metavar='JSON')
            action.add_argument('--handoff', type=_details_json, metavar='JSON')
