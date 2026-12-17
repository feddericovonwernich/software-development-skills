"""Prepare immutable dispatches and register their exact assignments."""

import hashlib
import json
from pathlib import Path
import re

from . import execution
from .._layout import layout
from ..handoffs._publication import receipt_bytes, receipt_path, verify_receipt
from .._records import publish, render
from ..recovery.retry import dispatch_slot
from ..planning.ticket import check_planning
from ..core import Failure, component, resource
from .assignment import parse_launch_claim, read_dispatch, read_outcome, read_settlement
from .gate import read_round
from .ticket import read_brief
from ..handoffs.handoff import _REVIEWERS, _round, _validate, production_inputs, require_mutable, writer_ledger
from .round import accepted_inputs, layout_args, locked, publish_or_recover, replace


LANES = ('author', 'fixer', 'verifier', 'contextual-a', 'fresh-b', 'independent')


def _active_brief(opened, fields, path, role, writer, prerequisite):
    brief, _ = read_brief(Path(opened['ticket_run']))
    observations = require_mutable(brief, path, fields, role, writer, opened, launching=True)
    if (any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket'))
            or str(path) not in brief['rounds'] or not brief['routes']):
        raise Failure('invalid_brief', 'Unregistered dispatch round')
    check_planning(opened, brief)
    active = brief['routes'][-1]
    gate, scope = fields['gate'], fields['scope']
    if (gate not in ('architecture', 'tests', 'code', 'documentation', 'final')
            or fields['mode'] != active['mode'] or fields.get('checklist', False) != active['checklist']
            or (gate == 'final') != (active['mode'] == 'light' or active['checklist'])
            or (gate in ('tests', 'code') and (scope != 'ticket') != active['staged'])
            or (gate == 'documentation' and not active['docs_required'])):
        raise Failure('invalid_route', 'Round is outside the active delivery route')
    if 'manifest' in fields:
        from ..review.gate import verify_predecessors
        return brief, verify_predecessors(opened, fields, prerequisite), observations
    return brief, {}, None


def _approved_inputs(opened, fields, path, brief):
    from ..review.gate import verify
    root = Path(opened['delivery_root'])
    ledgers = {}
    for link in brief['rounds']:
        prior = writer_ledger(link, root, fields['record'])
        ledgers[prior['gate'], prior['scope']] = link, prior
    refs = production_inputs(ledgers, fields, root)
    if not refs.keys() <= set(brief['rounds'][:brief['rounds'].index(str(path))]):
        raise Failure('invalid_gate', 'Open a producer round after its prerequisites')
    last = next(reversed(refs))
    key = next(key for key, (link, _) in ledgers.items() if link == last)
    verify(opened, 'full', 'full', key, None, None, producing=True, slot=fields['prerequisite'])
    return refs


def _implementation_inputs(opened, fields, path, brief):
    from ..review.gate import verify
    key = 'tests', fields['scope']
    tests = verify(opened, 'full', 'full', key, None, None, producing=True, slot=fields['prerequisite'])[key]
    if str(path) not in brief['rounds'] or tests['path'] not in brief['rounds'][:brief['rounds'].index(str(path))]:
        raise Failure('invalid_gate', 'Open a production round after its approved tests')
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
            if (any(item['path'] == producer['path'] for producer in inputs.get('producers', []))
                    or (path.name == 'outcome.md' and path.parent.name.startswith('attempt-'))
                    or 'review-control' in path.relative_to(root).parts or 'feedback' in path.relative_to(root).parts
                    or path.name in ('verdict.md', 'ticket-run.md', 'round.md', 'dispatch.md')):
                raise Failure('invalid_manifest', 'Review inputs cannot include workflow history')
            yield kind, path, item['sha256']


def _evidence_roles(fields, inputs, verified, observations):
    """Follow copied baseline bytes, but keep candidate eligibility path-specific."""
    from ..review.gate import matches_baseline
    labels = {}
    copies = {}
    for item in inputs['evidence']:
        copies.setdefault(item['sha256'], []).append(item['path'])

    def baseline(source, scope):
        proof = source.get('proof')
        if not isinstance(proof, dict):
            return
        classification = proof.get('baseline')
        revision = source.get('revision' if scope.startswith('slice-') else 'baseline_revision')
        if not revision or classification not in ('red', 'existing', 'not_applicable'):
            return
        for item in source['evidence']:
            checks = [name for name in ('baseline_setup', 'baseline') if proof.get(name + '_evidence') == item['path']]
            if checks and (source is not inputs or matches_baseline(observations, item['sha256'], revision)):
                for path in copies.get(item['sha256'], ()):
                    purpose = f'({classification})' if 'baseline' in checks else '(setup only)'
                    labels.setdefault(path, []).append(f"Predecessor {revision} {purpose}: {', '.join(checks)}")

    for (gate, scope), prior in verified.items():
        if gate == 'tests' and scope != 'plan':
            baseline(prior['inspection']['inputs'], scope)
    if fields['gate'] in ('tests', 'final') and fields['scope'] != 'plan' and not fields.get('checklist'):
        baseline(inputs, fields['scope'])
    for digest, paths in copies.items():
        for revision in observations['baselines'].get(digest, ()):
            if isinstance(revision, str) and re.fullmatch('[a-f0-9]{40}(?:[a-f0-9]{24})?', revision):
                for path in paths:
                    parts = labels.setdefault(path, [])
                    if not any(p.startswith(f'Predecessor {revision} ') for p in parts):
                        parts.append(f'Predecessor {revision} (recorded baseline check)')
    if observations['candidate_evidence'] and inputs.get('revision'):
        green = set(observations['green'])
        proof = inputs.get('proof')
        eligible = set(observations['candidate_evidence'])
        for item in inputs['evidence']:
            path = item['path']
            if path not in eligible:
                continue
            if path not in green:
                labels.setdefault(path, []).append(f"Eligible for replay on {inputs['revision']}; not setup or behavior proof")
                continue
            checks = [name for name in ('setup', 'behavior')
                      if isinstance(proof, dict) and proof.get(name + '_evidence') == path]
            if checks or inputs['revision'] in observations['revisions'].get(item['sha256'], ()):
                label = f"Candidate {inputs['revision']}: {', '.join(checks) or 'recorded observation'}"
            else:
                label = f"Eligible for setup or behavior on {inputs['revision']}; verify actual revision and results"
            labels.setdefault(path, []).append(label)
    return {path: '; '.join(parts) for path, parts in labels.items()}


def _review_packet(paths, root, *, create_inputs=None):
    from ..handoffs.handoff import review_inputs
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
    component(args.writer)
    if args.attempt < 1:
        raise Failure('invalid_attempt', 'Attempt must be positive')
    path = Path(args.round_file).absolute()
    body_path = Path(args.body).absolute()
    if path.resolve() != path or body_path.resolve() != body_path:
        raise Failure('unsafe_path', 'Symlink aliases are not allowed')
    body = body_path.read_text(encoding='utf-8')
    _, _, opened, _ = _round(path, args.root)
    with locked(Path(opened['delivery_root'])), locked(path.parent):
        fields, round_body, opened, _ = _round(path, args.root)
        brief, verified, observations = _active_brief(opened, fields, path, args.role, args.writer, args.prerequisite)
        try:
            if fields['gate'] == 'inputs':
                raise Failure('invalid_round', 'Preflight inputs cannot receive assignments')
            if fields.get('checklist') and args.role in ('author', 'fixer'):
                raise Failure('invalid_round', 'A checklist permits verification, not implementation')
            record = Path(fields['record'])
            options = layout_args(record, fields['gate'], fields['round'], fields['scope'])
            target = layout(*options, '--role', args.role, '--attempt', str(args.attempt),
                            '--worktree', str(args.root))
            assignments = fields['assignments']
            for item in assignments:
                if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
                        not isinstance(item.get('writer'), str) or item.get('role') not in LANES or
                        type(item.get('attempt')) is not int or item['attempt'] < 1 or
                        not isinstance(item.get('sha256'), str) or
                        not re.fullmatch(r'[0-9a-f]{64}', item['sha256'])):
                    raise Failure('invalid_round', 'Malformed assignment metadata')
                component(item['assignment'])
                component(item['writer'])
                previous = layout(*options, '--role', item['role'], '--attempt', str(item['attempt']),
                                  '--worktree', str(args.root))
                if item.get('dispatch') != previous['dispatch'] or item.get('outcome') != previous['outcome']:
                    raise Failure('invalid_round', 'Assignment paths do not match the recorded layout')
        except (KeyError, TypeError) as exc:
            raise Failure('invalid_round', 'Round is missing required fields') from exc
        if any(item.get('assignment') == args.assignment or
               (item.get('role') == args.role and item.get('attempt') == args.attempt) for item in assignments):
            raise Failure('assignment_exists', 'Assignment or role attempt already registered')
        metadata = {key: fields[key] for key in ('record', 'run', 'ticket', 'gate', 'scope', 'round',
                                                  'decision', 'binding', 'mode')}
        metadata.update(role=args.role, writer=args.writer, assignment=args.assignment,
                        attempt=args.attempt, outcome=target['outcome'], prerequisite=args.prerequisite)
        if fields['gate'] in ('tests', 'documentation') and args.role in ('author', 'fixer'):
            metadata['approved_inputs'] = _approved_inputs(opened, metadata, path, brief)
        if fields['gate'] == 'code' and args.role in ('author', 'fixer'):
            metadata['approved_tests'] = _implementation_inputs(opened, metadata, path, brief)
        from ..recovery import objective
        from ..recovery._progress import baseline
        writes = objective.prepare(opened, brief, metadata, args)
        if args.role not in _REVIEWERS:
            baseline(args.root, metadata, writes)
            if 'step' in metadata:
                step = next(s for s in metadata['steps'] if s['id'] == metadata['step'])
                unit = metadata.get('milestone', step)
                body += f"\n\nCheckpoint: {step['id']}. Parent acceptance: {step['check']}\n"
                if 'milestone' in metadata:
                    body += f"Complete only the assigned milestone: {unit['id']}. The parent requires separate verification.\n"
                if 'recheck' in metadata:
                    body += 'Reverify this unit with fresh evidence; unchanged working code need not be edited.\n'
                body += (f"Write only {writes}. Verify: {unit['check']}\n"
                         "Submit COMPLETE with fresh execution evidence when this unit passes, even if later "
                         "checkpoints remain. Continue while actionable. PARTIAL requires a verified intermediate "
                         "result and a specific reason this unit cannot finish. NO_PROGRESS requires diagnostic evidence.\n")
            if fields['gate'] in ('code', 'final') and args.role in ('author', 'fixer'):
                body += ('\nImplement the assigned behavior. Its absence is not a missing prerequisite. '
                         'Retain actual check results. Report partial work or a specific impediment if unsafe '
                         'to continue; never claim completion for inspection alone.\n')
        if args.role in _REVIEWERS:
            from ..handoffs.handoff import review_inputs
            inputs = review_inputs(target, Path(opened['delivery_root']))
            metadata['evidence_roles'] = _evidence_roles(fields, inputs, verified, observations)
            body += ('\n\n## Publish your verdict\n\n'
                     'Predecessor RED means the original behavior should fail the new assertion, not that '
                     'the candidate failed. Check the actual failure and candidate results separately. '
                     'Evidence labels describe the bound purpose, not a verdict. '
                     'Read review_sources in the JSON text from factory_assignment_context. For each ID call '
                     'factory_review_source with {"source":"S1"} (replace S1 with that ID). Read the returned '
                     'text directly, not .data. For omitted content use the exact packet path with :N-M:raw. '
                     'Call factory_submit_verdict with verdict '
                     '(APPROVED, REQUEST_CHANGES or BLOCKED) and body (your findings). For APPROVED cite '
                     'only current_evidence source IDs in evidence_refs. Only architecture and tests/plan reviews '
                     'may substitute evidence_not_applicable with a reason.\n')
        with dispatch_slot(Path(opened['delivery_root']), args.prerequisite, args.assignment,
                           args.attempt, target['dispatch'], progress=bool(metadata.get('progress_from'))) as model:
            if model:
                metadata['model'] = model
            digest = publish_or_recover(Path(target['dispatch']), render(metadata, body))
            if args.role in _REVIEWERS:
                _review_packet(target, Path(opened['delivery_root']), create_inputs=inputs)
            assignments.append({'assignment': args.assignment, 'role': args.role, 'attempt': args.attempt,
                                'prerequisite': args.prerequisite, 'writer': args.writer, 'dispatch': target['dispatch'],
                                'outcome': target['outcome'], 'sha256': digest})
            replace(path, fields, round_body)
    return {'dispatch': target['dispatch'], 'outcome': target['outcome'], 'sha256': assignments[-1]['sha256'],
            'scratch_dir': str(Path(opened['delivery_root']) / 'scratch' / args.assignment)}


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
    expected = {key: item[key] for key in ('dispatch', 'outcome', 'assignment')}
    expected['name'] = item['writer']
    if (not isinstance(claim, dict) or any(claim.get(k) != v for k, v in expected.items())
            or claim.get('state') == 'unknown' or claim.get('status') == 'unknown'):
        raise Failure('launch_claim_invalid', 'Launch identity differs from the dispatch')
    return hashlib.sha256(raw).hexdigest()


def launch_status(item, *, validating_handoff=False):
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in
                                             ('dispatch', 'outcome', 'assignment', 'writer', 'sha256')):
        raise Failure('invalid_assignment', 'Malformed launch identity')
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
        never_launched = claim is None and rejected is None and receipt is None
        if (fields.get('never_launched', False) is not never_launched
                or (never_launched and state not in (None, 'not_started'))
                or fields.get('claim_sha256') != claim or fields.get('dispatch_sha256') != item['sha256']
                or fields.get('dispatch') != item['dispatch'] or fields.get('authorized') is not True
                or not isinstance(fields.get('reason'), str) or not fields['reason'].strip()
                or fields.get('receipt_sha256') != receipt_digest
                or (fields.get('violation') == 'incomplete_work' and
                    (item.get('role') not in ('author', 'fixer') or not claim or not rejected or not receipt))
                or ((fields.get('violation') in ('missing_receipt', 'invalid_receipt', 'incomplete_publication', 'incomplete_work', 'progress_mismatch')
                     or (not never_launched and claim is None)) and fields.get('writer_inactive') is not True)
                or fields.get('rejected_sha256') != rejected or 'outcome_sha256' in item):
            raise Failure('launch_conflict', 'Launch settlement conflicts with the original attempt')
        return 'settled'
    if state not in (None, 'not_started', 'submitted') or (state == 'not_started' and (claim or outcome.exists())):
        raise Failure('launch_state_unknown', 'Inconsistent or unknown launch state')
    if claim or state == 'submitted' or 'outcome_sha256' in item:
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
    from ..handoffs.artifact import _assignment
    path = Path(args.dispatch).absolute()
    if path.resolve() != path or not path.is_file():
        raise Failure('unsafe_path', 'Dispatch must be a canonical original')
    fields, _ = read_dispatch(path)
    try:
        record, gate, scope = fields['record'], fields['gate'], fields['scope']
        number, role, attempt = fields['round'], fields['role'], fields['attempt']
        if (not isinstance(record, str) or not isinstance(gate, str) or not isinstance(scope, str) or
                type(number) is not int or number < 1 or role not in LANES or
                type(attempt) is not int or attempt < 1 or
                not isinstance(fields['assignment'], str) or not isinstance(fields['writer'], str)):
            raise Failure('invalid_dispatch', 'Dispatch identity is malformed')
        component(fields['assignment'])
        component(fields['writer'])
        identity, paths = _assignment(record, str(args.root), gate, scope, number,
                                      assignment_id=fields['assignment'], role=role, attempt=attempt)
    except (KeyError, TypeError) as exc:
        raise Failure('invalid_dispatch', 'Dispatch identity is incomplete') from exc
    if paths['dispatch'] != str(path):
        raise Failure('invalid_dispatch', 'Dispatch path does not match the pinned assignment')
    opened = layout('open', record, '--worktree', str(args.root))
    if (identity['mode'] not in ('light', 'full') or not isinstance(identity['binding'], str) or
            not re.fullmatch(r'[0-9a-f]{64}', identity['binding'])):
        raise Failure('invalid_dispatch', 'Dispatch binding or workflow mode is invalid')
    return {**fields, **identity, 'dispatch': str(path)}, paths, opened


def settle(args):
    fields, paths, opened = _registered(args)
    with locked(Path(opened['delivery_root'])), locked(Path(paths['round']).parent):
        execution.require_closed(paths['dispatch'])
        claim = _claim(fields)
        outcome = Path(paths['outcome'])
        ledger, _ = read_round(Path(paths['round']))
        item = next(row for row in ledger['assignments'] if row['dispatch'] == paths['dispatch'])
        if (not args.reason.strip() or outcome.is_symlink() or outcome.resolve() != outcome
                or 'outcome_sha256' in item or not args.authorized):
            raise Failure('launch_conflict', 'Retirement must match an inactive, unaccepted assignment')
        receipt = receipt_bytes(outcome)
        rejection = {}
        unsupported = False
        if receipt is not None:
            rejection['receipt_sha256'] = hashlib.sha256(receipt).hexdigest()
        if args.reject_incomplete:
            if not claim or not outcome.is_file() or item['role'] not in ('author', 'fixer'):
                raise Failure('launch_conflict', 'Expected a claimed producer handoff')
            metadata, digest = _validate(paths['round'], fields['assignment'], fields['attempt'], args.root)
            if metadata['status'] != 'COMPLETE':
                raise Failure('launch_conflict', 'Reconcile the blocked original')
            rejection.update(rejected_sha256=digest, violation='incomplete_work')
            unsupported = True
        elif args.never_launched:
            if (claim or item.get('launch_state') not in (None, 'not_started') or outcome.exists()
                    or receipt is not None or args.writer_inactive or args.digest is not None):
                raise Failure('launch_conflict', 'Cannot rule out a prior launch')
            rejection['never_launched'] = True
        elif outcome.exists():
            if not outcome.is_file():
                raise Failure('launch_conflict', 'Unsafe outcome')
            raw = outcome.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            try:
                _validate(paths['round'], fields['assignment'], fields['attempt'], args.root)
            except Failure as exc:
                if exc.code not in ('invalid_frontmatter', 'outcome_identity', 'invalid_outcome',
                                    'invalid_verdict', 'invalid_evidence', 'review_independence',
                                    'missing_receipt', 'invalid_receipt', 'progress_mismatch'):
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
        if not args.never_launched and (unsupported or not claim or args.writer_inactive or args.digest is not None):
            expected = rejection.get('rejected_sha256', rejection.get('receipt_sha256'))
            if not args.writer_inactive or args.digest != expected:
                raise Failure('launch_conflict', 'Confirm inactive writer and the exact retained digest')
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
        if ledger.get('record') != fields['record'] or not isinstance(ledger.get('assignments'), list):
            raise Failure('invalid_round', 'Invalid writer ledger')
        for item in ledger['assignments']:
            if not isinstance(item, dict) or item.get('role') not in LANES or not item.get('prerequisite'):
                raise Failure('invalid_assignment', 'Invalid writer assignment')
            if (item.get('dispatch') != fields['dispatch'] and item['role'] in ('author', 'fixer')
                    and item['prerequisite'] == fields['prerequisite']):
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
            if gate in ('tests', 'documentation') and fields.get('approved_inputs') != _approved_inputs(opened, fields, paths['round'], brief):
                raise Failure('dispatch_stale', 'Dispatch requires current predecessor approvals')
            if gate == 'code' and fields.get('approved_tests') != _implementation_inputs(opened, fields, paths['round'], brief):
                raise Failure('dispatch_stale', 'Implementation dispatch requires current original test approvals')
        for item in ledger['assignments']:
            if item['role'] != role:
                continue
            if item['attempt'] > attempt:
                raise Failure('dispatch_stale', 'A later attempt exists for this lane')
            if item['attempt'] < attempt:
                execution.require_closed(item['dispatch'])
                launch_status(item)
            elif (item.get('launch_state') not in (None, 'not_started') or item.get('outcome_sha256')
                  or item.get('prerequisite') != fields.get('prerequisite')):
                raise Failure('dispatch_held', 'Attempt is not available for launch')
            else:
                digest = item['sha256']
        reservation = {}
        if args.reserve and role == 'contextual-a':
            from ..review._review_recovery import require_launch
            decision = require_launch(opened, str(path))
            if (args.review_token or decision['action'] != 'start') and args.review_token != decision['token']:
                raise Failure('review_stale', 'Resolve the current reviewer before reserving this assignment')
            reservation['review_decision'] = decision
        with dispatch_slot(root, fields.get('prerequisite'), fields['assignment'], attempt,
                           str(path), preparing=False) as model:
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
                    from ..recovery.objective import check_launch
                    check_launch(opened, brief, fields)
                claim = {'dispatch': str(path), 'outcome': str(outcome),
                         'name': fields['writer'], 'assignment': fields['assignment']}
                if role == 'contextual-a' and (args.review_token or opened['factory_run'] or execution.managed()):
                    claim['review_token'] = decision['token']
                reservation.update(execution.reserve(claim, digest, opened['worktree']))
    review = {'contextual-a': 'contextual', 'fresh-b': 'fresh', 'independent': 'independent'}.get(role)
    planning = gate == 'architecture' or (gate == 'tests' and scope == 'plan')
    assignment_role = 'planner' if planning and role == 'author' else role
    result = {'name': identity['writer'], 'dispatch': str(path), 'round_record': paths['round'],
              'record': record, 'run': identity['run'], 'ticket': identity['ticket'],
              'gate': gate, 'round': str(number), 'attempt': str(attempt),
              'assignment_id': identity['assignment'], 'assignment_role': 'reviewer' if review else assignment_role,
              'role': 'review' if review else 'planning' if planning else 'implementation', 'workflow_mode': identity['mode'],
              'workflow_version': 'sdlc-v1', 'layout': opened['layout'], 'scope': scope, 'binding': identity['binding'],
              'outcome': paths['outcome'], 'sha256': digest, **reservation}
    if 'model' in fields:
        result['model'] = fields['model']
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
    action.add_argument('--writer', required=True)
    action.add_argument('--body', required=True)
    action.add_argument('--steps', type=Path, help='Ordered JSON checkpoints on the first decomposed implementation attempt')
    action.add_argument('--milestones', type=Path, help='Split the current checkpoint once into 2–6 ordered JSON obligations')
    action.add_argument('--restart-step', help='Reopen an earlier checkpoint and its dependents for correction')
    action.add_argument('--write-scope', action='append', default=[], help='Allowed product path, repeatable')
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
