"""Prepare immutable dispatches and register their exact assignments."""

import hashlib
import json
from pathlib import Path

from . import _lanes, _scratch, execution
from .._layout import layout
from ._publication import receipt_bytes, receipt_path, verify_receipt
from .._records import publish, render
from ._rework import earned
from .retry import dispatch_slot
from .ticket import check_planning
from ..core import Failure, component, resource
from ..delivery.assignment import (
    LANES, RETIRABLE_VIOLATIONS, artifact_roles, binds_review_token, check_dispatch_binding, check_dispatch_identity,
    check_launch_claim, check_launch_identity, check_launch_state, check_ledger_entry, check_settlement, check_writer_entry,
    check_writer_ledger, completion_requirement, claimed, competing_writer, evidence_roles, lane_attempt, launch_identity,
    lane_seat, launch_view, model_seat, needs_approved_inputs, needs_approved_tests, needs_inactive_writer, parse_launch_claim, read_dispatch,
    read_outcome, read_settlement, require_after_prerequisites, require_after_tests, require_assignable,
    require_attempt, require_claimed_producer, require_complete_original, require_inactive_writer,
    require_never_launched, require_new_assignment, require_on_route, require_registered_round, require_retirable,
    require_review_input, require_review_token,
)
from ..delivery.gate import obligations_footer, read_round, review_obligations
from ..delivery.ticket import decisions_text, dispatch_body, read_brief
from .handoff import _REVIEWERS, _round, _validate, production_inputs, require_mutable, writer_ledger
from .round import accepted_inputs, layout_args, locked, publish_or_recover, replace


def _active_brief(opened, fields, path, role, writer, prerequisite):
    brief, _ = read_brief(Path(opened['ticket_run']))
    observations = require_mutable(brief, path, fields, role, writer, opened, launching=True)
    require_registered_round(brief, opened, str(path))
    check_planning(opened, brief)
    require_on_route(fields, brief['routes'][-1])
    if 'manifest' in fields:
        from .gate import verify_predecessors
        from .review import review_candidate
        # A reviewer is not dispatched, nor reserved, on a binding the review preflight refuses (ADR-018).
        preflight = review_candidate(path) if role in _REVIEWERS else None
        return brief, verify_predecessors(opened, fields, prerequisite, preflight=preflight), observations
    return brief, {}, None


def _approved_inputs(opened, fields, path, brief):
    from .gate import verify
    root = Path(opened['delivery_root'])
    ledgers = {}
    for link in brief['rounds']:
        prior = writer_ledger(link, root, fields['record'])
        ledgers[prior['gate'], prior['scope']] = link, prior
    refs = production_inputs(ledgers, fields, root)
    require_after_prerequisites(refs, brief['rounds'], str(path))
    # #185: the decisions GateRound's production_prefix requires approved first, as awaited_review waits on them.
    verify(opened, 'full', 'full', None, None, None, producing=True, slot=fields['prerequisite'],
           producer=(fields['gate'], fields['scope']))
    return refs


def _implementation_inputs(opened, fields, path, brief):
    from .gate import verify
    key = 'tests', fields['scope']
    tests = verify(opened, 'full', 'full', None, None, None, producing=True, slot=fields['prerequisite'],
                   producer=('code', fields['scope']))[key]
    require_after_tests(tests, brief['rounds'], str(path))
    return {'path': tests['path'], **accepted_inputs(tests)}


def review_sources(paths, root, inputs):
    policy = resource('skills/software-development/'
                      'socratic-requirements-intake/references/application-lifecycle-policy.md')
    for kind, path in [('dispatch', Path(paths['dispatch'])), ('lifecycle_policy', policy)]:
        yield kind, path, hashlib.sha256(path.read_bytes()).hexdigest()
    for category, kind in [('requirements', 'requirements'), ('artifact', 'current_artifact'),
                           ('evidence', 'current_evidence')]:
        for item in inputs[category]:
            path = root / item['path']
            # The binding admits only safe relative paths, so they always sit under the root.
            require_review_input(item['path'], path.name, path.parent.name, path.relative_to(root).parts,
                                 inputs.get('producers', []))
            yield kind, path, item['sha256']


def _evidence_roles(fields, inputs, verified, observations):
    from .gate import matches_baseline
    return evidence_roles(fields, inputs, verified, observations, matches_baseline)


def _review_packet(paths, root, *, create_inputs=None):
    from .handoff import review_inputs
    inputs = create_inputs if create_inputs is not None else review_inputs(paths, root)
    sources = {}
    for kind, path, digest in review_sources(paths, root, inputs):
        ref = hashlib.sha256(str(path).encode()).hexdigest()
        sources.setdefault(ref, dict(path_ref=ref, source_kind=kind, source_ref=digest, allowed=True))
    text = json.dumps(dict(version='sdlc-v1', sources=list(sources.values())))
    packet = Path(paths['dispatch'] + '.audit.json')
    if create_inputs is not None:
        try:
            publish(packet, text)
        except FileExistsError:
            pass  # Reconcile a prior publication before registering the dispatch.
    if packet.resolve() != packet or not packet.is_file() or packet.read_bytes() != text.encode():
        raise Failure('invalid_manifest', 'Missing or changed review access manifest')
    return dict(audit_manifest=str(packet), audit_sha256=hashlib.sha256(text.encode()).hexdigest())


def prepare(args):
    component(args.assignment)
    require_attempt(args.attempt)
    path = Path(args.round_file).absolute()
    body_path = Path(args.body).absolute()
    if path.resolve() != path or body_path.resolve() != body_path:
        raise Failure('unsafe_path', 'Symlink aliases are not allowed')
    body = body_path.read_text(encoding='utf-8')
    _, _, opened, _ = _round(path, args.root)
    with locked(Path(opened['delivery_root'])), locked(path.parent):
        fields, round_body, opened, _ = _round(path, args.root)
        from ._session_names import prepared_writer
        args.writer = prepared_writer(opened, fields, args.role, args.attempt, args.root)  # The factory names it.
        brief, verified, observations = _active_brief(opened, fields, path, args.role, args.writer, args.prerequisite)
        try:
            require_assignable(fields, args.role)
            record = Path(fields['record'])
            options = layout_args(record, fields['gate'], fields['round'], fields['scope'])
            target = layout(*options, '--role', args.role, '--attempt', str(args.attempt),
                            '--worktree', str(args.root))
            assignments = fields['assignments']
            for item in assignments:
                check_ledger_entry(item)
                previous = layout(*options, '--role', item['role'], '--attempt', str(item['attempt']),
                                  '--worktree', str(args.root))
                if item.get('dispatch') != previous['dispatch'] or item.get('outcome') != previous['outcome']:
                    raise Failure('invalid_round', 'Assignment paths do not match the recorded layout')
        except (KeyError, TypeError) as exc:
            raise Failure('invalid_round', 'Round is missing required fields') from exc
        require_new_assignment(assignments, args.assignment, args.role, args.attempt)
        from .retry import registrations
        from ..delivery.retry import check_review_budget
        from .retry import project, reserved_seat
        # ADR-035: each review lane has its own retry budget; a reservation from before it is prepared where it was.
        root = Path(opened['delivery_root'])
        check_review_budget((fields['gate'], fields['scope'], args.role), args.prerequisite, registrations(opened),
                            lane_seat, reserved_seat=reserved_seat(root, args.prerequisite),
                            pending=lambda prerequisite: bool(project(root, prerequisite)['pending']))
        from ._review_continuation import admit_preparation
        # ADR-019: refuse a contextual dispatch no route admits; ADR-035: a continuation takes no retry model.
        continuing = admit_preparation(opened, brief, fields, args)
        if args.role in _REVIEWERS:
            from ._review_status import admit_review
            admit_review(opened, brief, fields)  # ADR-017: a repeated dispute is adjudicated, not reviewed again.
        metadata = {key: fields[key] for key in ('record', 'run', 'ticket', 'gate', 'scope', 'round',
                                                  'decision', 'binding', 'mode')}
        metadata.update(role=args.role, writer=args.writer, assignment=args.assignment,
                        attempt=args.attempt, outcome=target['outcome'], prerequisite=args.prerequisite)
        if needs_approved_inputs(fields['gate'], args.role):
            metadata['approved_inputs'] = _approved_inputs(opened, metadata, path, brief)
        if needs_approved_tests(fields['gate'], args.role):
            metadata['approved_tests'] = _implementation_inputs(opened, metadata, path, brief)
        from . import objective
        from ._progress import baseline
        writes = objective.prepare(opened, brief, metadata, args)
        assignment = None
        if args.role not in _REVIEWERS:
            baseline(args.root, metadata, writes)
            if args.verify_retained:
                from ._verification import admit
                admit(opened, brief, metadata)  # ADR-022: the objective binds the retained candidate it admits.
        if args.check:
            from ._observed_check import bind
            bind(metadata, args.check)  # ADR-023: only an observed run of this check proves it.
            if args.verify_retained:
                from ._verification import bind_candidate
                bind_candidate(metadata, args.root)
        if args.role not in _REVIEWERS:
            assignment, body = dispatch_body(metadata, body)
        if args.role in _REVIEWERS:
            from .handoff import review_inputs
            inputs = review_inputs(target, Path(opened['delivery_root']))
            metadata['evidence_roles'] = _evidence_roles(fields, inputs, verified, observations)
            metadata['artifact_roles'] = artifact_roles(inputs)
            staged = fields['scope'] == 'plan' or fields['scope'].startswith('slice-')
            body += '\n\n' + obligations_footer(review_obligations(fields['gate'], fields['scope'], staged,
                                                                    bool(fields.get('checklist'))))
            body += '\n\n' * ('decisions' in fields) + decisions_text(fields.get('decisions'))
            body += ('\n\n## Publish your verdict\n\n'
                     'Predecessor RED means the original behavior should fail the new assertion, not that '
                     'the candidate failed. Evidence and artifact labels describe the bound purpose, not a verdict. '
                     'Read review_sources in the JSON text from factory_assignment_context. For each ID call '
                     'factory_review_source with {"source":"S1"} (replace S1 with that ID). Read the returned '
                     'text directly, not .data. For omitted content use the exact packet path with :N-M:raw. '
                     'Call factory_submit_verdict with verdict '
                     '(APPROVED, REQUEST_CHANGES or BLOCKED) and body (your findings). For APPROVED cite '
                     'only current_evidence source IDs in evidence_refs. Only architecture and tests/plan reviews '
                     'may substitute evidence_not_applicable with a reason.\n')
        with dispatch_slot(Path(opened['delivery_root']), args.prerequisite, args.assignment, args.attempt,
                           target['dispatch'], lane_seat(fields['gate'], args.role),
                           progress=bool(metadata.get('progress_from')), continuation=continuing,
                           earned=earned(opened, brief, fields, args.role, args.prerequisite)) as model:
            if model:
                metadata['model'] = model
            scratch = _scratch.create(root, args.assignment)
            digest = publish_or_recover(Path(target['dispatch']), render(metadata, body))
            if args.role in _REVIEWERS:
                _review_packet(target, Path(opened['delivery_root']), create_inputs=inputs)
            assignments.append({'assignment': args.assignment, 'role': args.role, 'attempt': args.attempt,
                                'prerequisite': args.prerequisite, 'writer': args.writer, 'dispatch': target['dispatch'],
                                'outcome': target['outcome'], 'sha256': digest})
            replace(path, fields, round_body)
    return {'dispatch': target['dispatch'], 'outcome': target['outcome'], 'sha256': assignments[-1]['sha256'],
            'writer': args.writer, 'assignment': assignment, 'scratch_dir': str(scratch),
            'completion': completion_requirement(metadata), 'check': metadata.get('check')}


def _claim(item):
    path = Path(item['dispatch'] + '.launch.json')
    if execution.state(item['dispatch']) == 'uncertain':
        raise Failure('launch_claim_invalid', 'Reconcile missing or conflicting launch originals')
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise Failure('launch_claim_invalid', 'Unsafe launch claim')
    if not path.exists():
        return None
    raw = path.read_bytes()
    try:
        claim = parse_launch_claim(raw)
    except (UnicodeError, ValueError):
        raise Failure('launch_claim_invalid', 'Malformed launch claim') from None
    check_launch_claim(claim, launch_identity(item['dispatch'], item))
    return hashlib.sha256(raw).hexdigest()


def launch_status(item, *, validating_handoff=False):
    check_launch_identity(item)
    claim = _claim(item)
    state = item.get('launch_state')
    settlement = Path(item['dispatch'] + '.settled.md')
    outcome = Path(item['outcome'])
    if settlement.is_symlink():
        raise Failure('launch_invalid', 'Unsafe launch settlement')
    if settlement.exists():
        rejected = None
        if outcome.exists() or outcome.is_symlink():
            if outcome.resolve() != outcome or not outcome.is_file():
                raise Failure('launch_conflict', 'Unsafe retired outcome')
            rejected = hashlib.sha256(outcome.read_bytes()).hexdigest()
        dispatch = Path(item['dispatch'])
        if (dispatch.resolve() != dispatch or not dispatch.is_file() or
                hashlib.sha256(dispatch.read_bytes()).hexdigest() != item['sha256']):
            raise Failure('dispatch_digest', 'Settled dispatch no longer matches its ledger')
        fields, _ = read_settlement(settlement)
        receipt = receipt_bytes(outcome)
        receipt_digest = hashlib.sha256(receipt).hexdigest() if receipt is not None else None
        check_settlement(fields, item, state, claim, rejected, receipt_digest)
        return 'settled'
    check_launch_state(state, claim, outcome.exists())
    if claimed(item, state, claim):
        if not item.get('outcome_sha256') or outcome.resolve() != outcome or not outcome.is_file():
            raise Failure('outcome_missing', f"Reconcile claimed assignment {item['assignment']} before advancement")
        raw = outcome.read_bytes()
        if hashlib.sha256(raw).hexdigest() != item['outcome_sha256']:
            raise Failure('outcome_digest', 'Original outcome changed after acceptance')
        dispatch = Path(item['dispatch'])
        if (dispatch.resolve() != dispatch or not dispatch.is_file() or
                hashlib.sha256(dispatch.read_bytes()).hexdigest() != item['sha256']):
            raise Failure('dispatch_digest', 'Original dispatch changed after acceptance')
        if not validating_handoff:
            verify_receipt(item, read_outcome(outcome, raw=raw)[0], item['outcome_sha256'])
        return 'accepted'
    if outcome.is_file() and outcome.resolve() == outcome:
        if not validating_handoff:
            raw = outcome.read_bytes()
            verify_receipt(item, read_outcome(outcome, raw=raw)[0], hashlib.sha256(raw).hexdigest())
    elif receipt_bytes(outcome) is not None:
        raise Failure('incomplete_publication', 'Retry the original publication before advancement')
    return state or 'unclaimed'


def never_launched(item):
    if launch_status(item) != 'settled':
        return False
    fields, _ = read_settlement(Path(item['dispatch'] + '.settled.md'))
    return fields.get('never_launched') is True


def _registered(args):
    from .artifact import _assignment
    path = Path(args.dispatch).absolute()
    if path.resolve() != path or not path.is_file():
        raise Failure('unsafe_path', 'Dispatch must be a canonical original')
    fields, _ = read_dispatch(path)
    try:
        check_dispatch_identity(fields)
        record = fields['record']
        identity, paths = _assignment(record, str(args.root), fields['gate'], fields['scope'], fields['round'],
                                      assignment_id=fields['assignment'], role=fields['role'], attempt=fields['attempt'])
    except (KeyError, TypeError) as exc:
        raise Failure('invalid_dispatch', 'Dispatch identity is incomplete') from exc
    if paths['dispatch'] != str(path):
        raise Failure('invalid_dispatch', 'Dispatch path does not match the pinned assignment')
    opened = layout('open', record, '--worktree', str(args.root))
    check_dispatch_binding(identity)
    return {**fields, **identity, 'dispatch': str(path)}, paths, opened


def settle(args):
    fields, paths, opened = _registered(args)
    with locked(Path(opened['delivery_root'])), locked(Path(paths['round']).parent):
        execution.require_closed(paths['dispatch'])
        claim = _claim(fields)
        outcome = Path(paths['outcome'])
        ledger, _ = read_round(Path(paths['round']))
        item = next(row for row in ledger['assignments'] if row['dispatch'] == paths['dispatch'])
        require_retirable(args.reason, not outcome.is_symlink() and outcome.resolve() == outcome, item, args.authorized)
        receipt = receipt_bytes(outcome)
        rejection = {}
        unsupported = False
        if receipt is not None:
            rejection['receipt_sha256'] = hashlib.sha256(receipt).hexdigest()
        if args.reject_incomplete:
            require_claimed_producer(claim, outcome.is_file(), item['role'])
            metadata, digest = _validate(paths['round'], fields['assignment'], fields['attempt'], args.root)
            require_complete_original(metadata)
            rejection.update(rejected_sha256=digest, violation='incomplete_work')
            unsupported = True
        elif args.never_launched:
            require_never_launched(claim, item.get('launch_state'), outcome.exists(), receipt, args.writer_inactive,
                                   args.digest)
            rejection['never_launched'] = True
        elif outcome.exists():
            if not outcome.is_file():
                raise Failure('launch_conflict', 'Unsafe outcome')
            raw = outcome.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            try:
                _validate(paths['round'], fields['assignment'], fields['attempt'], args.root)
            except Failure as exc:
                if exc.code not in RETIRABLE_VIOLATIONS:
                    raise
                rejection.update(rejected_sha256=digest, violation=exc.code)
                unsupported = exc.code == 'progress_mismatch'
                try:
                    verify_receipt(item, read_outcome(outcome, raw=raw)[0], digest)
                except Failure:
                    unsupported = True
            else:
                raise Failure('launch_conflict', 'Reconcile the valid original instead of retiring it')
        elif receipt is not None:
            unsupported = True
            rejection['violation'] = 'incomplete_publication'
        elif not claim:
            raise Failure('launch_conflict', 'Confirm the assignment was never launched')
        if needs_inactive_writer(args.never_launched, unsupported, claim, args.writer_inactive, args.digest):
            require_inactive_writer(rejection, args.writer_inactive, args.digest)
            rejection['writer_inactive'] = True
        settlement = Path(paths['dispatch'] + '.settled.md')
        publish(settlement, render({'dispatch': paths['dispatch'], 'dispatch_sha256': item['sha256'],
                                    'claim_sha256': claim, 'authorized': args.authorized, 'reason': args.reason,
                                    **rejection}, '# Authorized retirement\n'))
    return {'settlement': str(settlement), 'assignment': fields['assignment']}


def _exclusive_writer(opened, fields, brief):
    for link in brief['rounds']:
        path = Path(link)
        if path.resolve() != path or not path.is_relative_to(opened['delivery_root']):
            raise Failure('invalid_brief', 'Unsafe writer ledger')
        ledger, _ = read_round(path)
        check_writer_ledger(ledger, fields['record'])
        for item in ledger['assignments']:
            check_writer_entry(item)
            if competing_writer(item, fields):
                execution.require_closed(item['dispatch'])
                launch_status(item)


def inspect(args):
    fields, paths, opened = _registered(args)
    path = Path(paths['dispatch'])
    identity = fields
    record, gate, scope = fields['record'], fields['gate'], fields['scope']
    number, role, attempt = fields['round'], fields['role'], fields['attempt']
    root = Path(opened['delivery_root'])
    with locked(root), locked(Path(paths['round']).parent):
        ledger, _, _, _ = _round(paths['round'], args.root)
        brief, _, _ = _active_brief(opened, ledger, paths['round'], role, fields['writer'], fields.get('prerequisite'))
        if role in ('author', 'fixer'):
            _exclusive_writer(opened, fields, brief)
            if needs_approved_inputs(gate, role) and fields.get('approved_inputs') != _approved_inputs(opened, fields, paths['round'], brief):
                raise Failure('dispatch_stale', 'Dispatch requires current predecessor approvals')
            if needs_approved_tests(gate, role) and fields.get('approved_tests') != _implementation_inputs(opened, fields, paths['round'], brief):
                raise Failure('dispatch_stale', 'Implementation dispatch requires current original test approvals')
        for item in ledger['assignments']:
            if item['role'] != role:
                continue
            if lane_attempt(item, attempt, fields.get('prerequisite')) == 'earlier':
                execution.require_closed(item['dispatch'])
                launch_status(item)
            else:
                digest = item['sha256']
        reservation = {}
        if args.reserve and role in _REVIEWERS:
            from ._review_status import admit_review
            admit_review(opened, brief, ledger)
        if args.reserve and role == 'contextual-a':
            from ._review_recovery import require_launch
            decision = require_launch(opened, str(path))
            require_review_token(args.review_token, decision)
            reservation['review_decision'] = decision
        continuing = False
        if role == 'contextual-a':
            from ._review_continuation import continues
            continuing = continues(opened, brief, dict(fields, dispatch=str(path)))
        with dispatch_slot(root, fields.get('prerequisite'), fields['assignment'], attempt,
                           str(path), lane_seat(gate, role), preparing=False, continuation=continuing,
                           earned=earned(opened, brief, fields, role, fields.get('prerequisite')) if args.reserve else None) as model:
            outcome = Path(paths['outcome'])
            if (fields.get('model') != model or _claim(fields) or outcome.exists() or outcome.is_symlink()
                    or receipt_path(outcome).exists() or receipt_path(outcome).is_symlink()
                    or Path(str(path) + '.settled.md').exists() or Path(str(path) + '.settled.md').is_symlink()):
                raise Failure('dispatch_held', 'Dispatch is reserved, settled or conflicts with the retry ledger')
            packet = _review_packet(paths, root) if role in _REVIEWERS else {}
            if args.reserve:
                if brief.get('ownership'):
                    execution.guard(brief['ownership'][-1]['dispatch'])
                if args.digest != digest:
                    raise Failure('dispatch_digest', 'Dispatch changed since inspection')
                if role in ('author', 'fixer') and gate in ('code', 'final'):
                    from .objective import check_launch
                    check_launch(opened, brief, fields)
                    if 'verify_retained' in fields:
                        from ._verification import readmit
                        readmit(opened, brief, fields)  # ADR-022: dispatch_stale unless still admitted.
                claim = {'dispatch': str(path), 'outcome': str(outcome),
                         'name': fields['writer'], 'assignment': fields['assignment']}
                if binds_review_token(role, args.review_token, opened['factory_run'], execution.managed()):
                    claim['review_token'] = decision['token']
                reservation.update(execution.reserve(claim, digest, opened['worktree']))
    view = launch_view(gate, scope, role)
    review = view['review_mode']
    result = {'name': identity['writer'], 'dispatch': str(path), 'round_record': paths['round'],
              'record': record, 'run': identity['run'], 'ticket': identity['ticket'],
              'gate': gate, 'round': str(number), 'attempt': str(attempt),
              'assignment_id': identity['assignment'], 'assignment_role': view['assignment_role'],
              'role': view['role'], 'workflow_mode': identity['mode'],
              'workflow_version': 'sdlc-v1', 'layout': opened['layout'], 'scope': scope, 'binding': identity['binding'],
              'outcome': paths['outcome'], 'sha256': digest, 'seat': model_seat(gate, review), **reservation}
    if 'model' in fields:
        result['model'] = fields['model']
    # The harness the worker's lane runs on, which the launcher pins; a reserved model must run on it (ADR-030).
    result['harness'] = _lanes.lane(result['seat'], model=fields.get('model'))['harness']
    if scope not in ('ticket', 'cumulative'):
        result['round_scope'] = scope
    if review:
        result.update(review_mode=review, review_binding_id=identity['binding'], **packet)
        if review == 'contextual':
            result.update(review_scope=scope, verdict=paths['outcome'])
    return result


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('prepare')
    action.add_argument('round_file')
    action.add_argument('role', choices=LANES)
    action.add_argument('--assignment', required=True)
    action.add_argument('--prerequisite', required=True)
    action.add_argument('--attempt', type=int, required=True)
    action.add_argument('--body', required=True)
    action.add_argument('--steps', type=Path, help='Ordered JSON checkpoints on the first decomposed implementation attempt')
    action.add_argument('--milestones', type=Path, help='Split the current checkpoint once into 2–6 ordered JSON obligations')
    action.add_argument('--restart-step', help='Reopen an earlier checkpoint and its dependents for correction')
    action.add_argument('--write-scope', action='append', default=[], help='Allowed product path, repeatable')
    action.add_argument('--check', type=Path, help='JSON check an implementation dispatch binds: setup, test, '
                        'report (JUnit) and timeout_seconds; only a run the factory observes proves it')
    action.add_argument('--verify-retained', action='store_true',
                        help='Verify, without an edit, the retained candidate an approved earlier slice left; '
                        'needs --check')
    action.set_defaults(handler=prepare)
    action = actions.add_parser('inspect')
    action.add_argument('dispatch')
    action.set_defaults(handler=inspect, reserve=False)
    action = actions.add_parser('reserve')
    action.add_argument('dispatch')
    action.add_argument('--digest', required=True)
    action.add_argument('--review-token', help='Bind the contextual reservation to the resolved predecessor and action')
    action.set_defaults(handler=inspect, reserve=True)
    action = actions.add_parser('settle')
    action.add_argument('dispatch')
    action.add_argument('--authorized', action='store_true', required=True)
    kind = action.add_mutually_exclusive_group()
    kind.add_argument('--never-launched', action='store_true',
                      help='Attest that the obsolete assignment was never submitted to a writer')
    kind.add_argument('--reject-incomplete', action='store_true',
                      help='Reject substantively incomplete, unaccepted COMPLETE work by an author or fixer')
    action.add_argument('--writer-inactive', action='store_true',
                        help='Confirm the writer is inactive before rejecting an unsupported original')
    action.add_argument('--digest', help='SHA-256 of the rejected outcome, or the receipt if interrupted before output')
    action.add_argument('--reason', required=True)
    action.set_defaults(handler=settle)
