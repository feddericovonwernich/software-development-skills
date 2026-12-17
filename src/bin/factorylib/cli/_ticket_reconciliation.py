"""Reconcile a pinned ticket dispatch with its launch claim and retained outcome."""

import hashlib
from pathlib import Path

from ..core import Failure, component, result
from ..delivery.ticket import (
    orchestrator, read_ticket_dispatch, read_ticket_outcome, require_pinned_ticket_dispatch, ticket_outcome_matches,
)
from ._ticket_dispatches import _factory_paths, _launch


def reconcile_ticket(args):
    component(args.run)
    component(args.ticket)
    paths, opened = _factory_paths(args.factory_run, args.run, args.ticket, args.attempt)
    dispatch = Path(paths['dispatch'])
    if dispatch.is_symlink() or not dispatch.is_file():
        raise Failure('dispatch_missing', 'Pinned ticket dispatch is missing or unsafe')
    if (Path(opened['planning_root']) != args.root or
            hashlib.sha256(dispatch.read_bytes()).hexdigest() != args.dispatch_sha256):
        raise Failure('dispatch_digest', 'Planning root or retained dispatch digest differs')
    dispatch_fields, _ = read_ticket_dispatch(dispatch)
    assignment = component(dispatch_fields.get('assignment'))
    writer = orchestrator(dispatch_fields)
    require_pinned_ticket_dispatch(dispatch_fields, args.run, args.ticket, args.attempt, opened['factory_run'],
                                   paths['record'], paths['outcome'])
    expected = None
    if getattr(args, 'require_claim', False):
        expected = {'dispatch': str(dispatch), 'record': paths['record'], 'outcome': paths['outcome'],
                    'name': writer, 'assignment': assignment, 'attempt': args.attempt,
                    'dispatch_sha256': args.dispatch_sha256, 'feedback': paths['feedback']}
    claimed, claim_unknown = _launch(dispatch, expected)
    outcome = Path(paths['outcome'])
    data = {'run': args.run, 'ticket': args.ticket, 'attempt': args.attempt,
            'assignment': assignment, 'writer': writer, 'dispatch': str(dispatch),
            'outcome': str(outcome), 'launch_claim_present': claimed,
            'delivery_record': str(paths['record']), 'delivery_root': opened['delivery_root']}
    violations = []
    if claim_unknown:
        status = 'unknown'
        violations.append({'code': 'launch_claim_unknown', 'message': 'Launch claim is malformed or explicitly unknown'})
    elif outcome.is_symlink():
        status = 'invalid_outcome'
        violations.append({'code': 'outcome_unsafe', 'message': 'Ticket outcome is a symlink'})
    elif not outcome.is_file():
        status = 'claimed' if claimed else 'missing_outcome'
        if args.outcome_sha256:
            violations.append({'code': 'outcome_missing', 'message': 'Expected original ticket outcome is missing'})
    elif hashlib.sha256(outcome.read_bytes()).hexdigest() != args.outcome_sha256:
        status = 'invalid_outcome'
        violations.append({'code': 'outcome_digest', 'message': 'Expected independently retained ticket outcome digest'})
    else:
        outcome_fields, _ = read_ticket_outcome(outcome)
        identity = {'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                    'attempt': args.attempt}
        if not ticket_outcome_matches(outcome_fields, identity, paths['record'], writer):
            status = 'invalid_outcome'
            violations.append({'code': 'outcome_identity', 'message': 'Ticket outcome conflicts with its dispatch'})
        else:
            status = 'matched_outcome'
            data['outcome_status'] = outcome_fields['status']
            data.update(dispatch_sha256=args.dispatch_sha256, outcome_sha256=args.outcome_sha256)
    data['status'] = status
    return result(data, judgment_required=('Verify live assignment state, original outcome meaning and delivery evidence; matching records do not establish authority or completion.',), violations=violations)
