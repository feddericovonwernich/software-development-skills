"""Pin, inspect, and validate delivery runs on resume."""

from contextlib import nullcontext
import hashlib
import os
from pathlib import Path
import re
from types import SimpleNamespace

from . import execution
from ._layout import layout
from ._records import publish, render
from .core import Failure, component, load_note, result
from .handoff import _round, check_production_history, retained_inputs, validate_one
from .dispatch import launch_status, never_launched
from .git import git
from .ticket import check_planning, planning_requirements
from .retry import _lock, _records, _state
from .round import check_ordinal, locked, record_decision, replace, route, validate_history


def _access(data, planning, attempt=None):
    writes = {'ticket': planning['path'] if planning else None}
    access = {
        'planning': {'root': data['planning_root'], 'operations': ['project inspect', 'intake validate',
                     'ticket validate', 'ticket transition'], 'writes': writes},
        'delivery': {'root': data['worktree'], 'operations': ['run', 'round', 'dispatch', 'artifact', 'binding',
                     'evidence', 'handoff', 'review', 'gate', 'retry', 'objective', 'continuity', 'hold', 'closure', 'assignment reconcile']},
    }
    if data['factory_run']:
        if os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'ticket_orchestrator':
            assigned = os.environ.get('SOFTWARE_FACTORY_ATTEMPT', '1')
            if attempt and attempt != assigned:
                raise Failure('dispatch_identity', 'Attempt differs from the ticket dispatch')
            attempt = assigned
        paths = layout('factory', data['run'], data['ticket'], data['factory_run'], '--attempt', attempt or '1')
        access['planning']['operations'] += ['assignment inspect-ticket', 'question create']
        access['delivery']['operations'].append('assignment block-ticket')
        access['dispatch'] = paths['dispatch']
        access['feedback_root'] = paths['feedback']
        writes.update(outcome=paths['outcome'], question='question create', feedback=None)
        dispatch = Path(paths['dispatch'])
        if dispatch.is_file() and (raw := dispatch.read_bytes()).startswith(b'---'):
            fields, _ = load_note(dispatch, raw=raw)
            assignment = component(fields.get('assignment'))
            writes['feedback'] = str(Path(paths['feedback']) / f'{assignment}.md')
    return {**data, 'access': access}


def _git_snapshot(root):
    branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False).stdout.strip()
    head = git(root, 'rev-parse', '--verify', 'HEAD', check=False).stdout.strip()
    return f"branch `{branch or 'detached or unavailable'}`, HEAD `{head or 'unavailable'}`"


def _brief_body(data, planning, history):
    template = Path(__file__).resolve().parents[2] / 'skills/software-development/sdlc-orchestrator/templates/orchestration-brief.md'
    root = Path(data['planning_root'])
    delivery = _git_snapshot(data['worktree'])
    missing = 'not pinned'
    slug = ticket_root = docs_root = revision = assignment = missing
    if planning:
        ticket_root = Path(planning['path']).parent
        slug = ticket_root.parent.name
        docs_root = Path(data['worktree']) / 'obsidian-vault/docs' / slug
        revision = git(root, 'log', '-1', '--format=%H', '--', planning['source'],
                       check=False).stdout.strip() or 'unavailable'
    if history:
        dispatch, _ = load_note(Path(history[-1]['dispatch']))
        assignment = f"`{dispatch['repository']}` at `{dispatch['base']}`"
    return template.read_text(encoding='utf-8').format(
        **data, factory_index=data['factory_run'] or 'standalone', delivery_git=delivery,
        planning_git=delivery if data['planning_root'] == data['worktree'] else _git_snapshot(root),
        assignment=assignment, slug=slug, ticket_root=ticket_root, docs_root=docs_root,
        intake_revision=revision, ticket_path=planning['path'] if planning else missing,
        **{key: planning[key] if planning else missing for key in ('source', 'role', 'replay_owner', 'replay_required')})


def init(args):
    from .recovery import check_start
    component(args.owner)
    assigned = os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD')
    if (os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'ticket_orchestrator' or assigned) and (
            not args.record or str(Path(args.record).absolute()) != assigned):
        raise Failure('dispatch_identity', 'Use run init --record with the assigned delivery record')
    if args.record:
        data = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
        if data['run'] != args.run or data['ticket'] != args.ticket:
            raise Failure('invalid_layout', 'Pinned run and ticket must match')
        if args.factory_run and data['factory_run'] != str(Path(args.factory_run).absolute()):
            raise Failure('invalid_layout', 'Pinned factory run must match')
        adoption = check_start(Path(data['planning_root']), args.ticket, args.run, args.root, data['factory_run'])
    else:
        options = []
        if args.factory_run:
            from .assignment import inspect_ticket
            from .journal import _check_launch, _open
            index = Path(args.factory_run).absolute()
            options = ['--factory-run', str(index)]
            initial = layout('factory', args.run, args.ticket, str(index))
            execution.guard(initial['dispatch'])
            # A locator is itself launch evidence and prevents subsequent journal pinning.
            if _open(index, vars(args), allow_legacy=True) is not None:
                ticket = inspect_ticket(SimpleNamespace(root=index.parents[4], worktree=str(args.root),
                                        factory_run=str(index), run=args.run, ticket=args.ticket, attempt=1))
                _check_launch(ticket)
                if ticket['orchestrator'] != args.owner:
                    raise Failure('dispatch_identity', 'Use the assigned ticket orchestrator as owner')
        if args.planning_root:
            options.extend(['--planning-root', args.planning_root])
        adoption = check_start(index.parents[4] if args.factory_run else Path(args.planning_root or args.root),
                               args.ticket, args.run, args.root, args.factory_run)
        data = layout('pin', args.run, args.ticket, str(args.root), *options)
    if args.planning_root and args.planning_root != data['planning_root']:
        raise Failure('invalid_layout', 'Planning root differs from the delivery pin')
    history = []
    if data['factory_run']:
        from .assignment import _dispatches, owner_record
        first = Path(layout('factory', args.run, args.ticket, data['factory_run'])['dispatch'])
        if first.is_file() and first.read_bytes().startswith(b'---'):
            attempts = _dispatches(data['factory_run'], args.run, args.ticket)
            latest = max(row[0] for row in attempts)
            history.append(owner_record(data, 1, 0, historical=latest > 1))
            if latest > 1:
                history.append(owner_record(data, latest, 0))
            if history[-1]['owner'] != args.owner:
                raise Failure('dispatch_identity', 'Use the assigned ticket orchestrator as owner')
            execution.guard(history[-1]['dispatch'])
    if adoption and not history:
        raise Failure('invalid_recovery', 'Successor requires a pinned factory assignment')
    planning = planning_requirements(data)
    opened = _access(data, planning, str(latest) if history else None)
    body = _brief_body(data, planning, history)
    publish(Path(data['ticket_run']), render({'run': data['run'], 'ticket': data['ticket'],
                                              'record': data['record'], 'owner': history[0]['owner'] if history else args.owner,
                                              'ownership': history,
                                              'planning': planning,
                                              'routes': [], 'renewals': [], 'rounds': [], 'reports': []}, body))
    return opened


def handover(args):
    from .artifact import current_report
    from .assignment import _dispatches, owner_record, ownership
    from .handoff import writer_ledger
    opened = layout('open', args.record, '--worktree', args.root)
    path = Path(opened['ticket_run'])
    if not opened['factory_run'] or path.resolve() != path or args.attempt <= 1:
        raise Failure('dispatch_identity', 'Expected a pinned factory replacement')
    with locked(path.parent):
        brief, body = load_note(path)
        validate_history(brief)
        current_report(opened, brief)
        attempts = _dispatches(opened['factory_run'], opened['run'], opened['ticket'])
        if args.attempt != max((row[0] for row in attempts), default=0):
            raise Failure('dispatch_identity', 'Use the latest ticket assignment')
        history = brief.get('ownership') or [owner_record(opened, 1, 0, historical=True)]
        if args.attempt <= history[-1]['attempt']:
            raise Failure('dispatch_identity', 'Replacement attempt must advance current ownership')
        execution.require_closed(history[-1]['dispatch'])
        entry = owner_record(opened, args.attempt, len(brief['reports']))
        if entry['owner'] != args.owner or entry['sha256'] != args.dispatch_sha256:
            raise Failure('dispatch_identity', 'Replacement identity, digest or attempt mismatch')
        for link in brief['rounds']:
            ledger = writer_ledger(link, path.parent, opened['record'])
            for item in ledger['assignments']:
                execution.require_closed(item['dispatch'])
                if item.get('writer') == args.owner and not never_launched(item):
                    raise Failure('review_independence', 'Replacement conflicts with an existing assignment')
        from . import _reconcile
        _reconcile.transfer(opened, history[-1]['attempt'])
        brief['ownership'] = [*history, entry]
        ownership(opened, brief)
        reservation = {}
        if args.reserve:
            # A rejected handover must not consume the launch. Once published, never
            # discard an ambiguous claim: the ordinary handover command can finish it.
            current = next(row for row in attempts if row[0] == args.attempt)
            claim = dict(dispatch=entry['dispatch'], dispatch_sha256=entry['sha256'], name=args.owner,
                         assignment=current[3], attempt=args.attempt, record=opened['record'], outcome=current[5]['outcome'])
            reservation = execution.reserve(claim, entry['sha256'], opened['worktree'])
        elif execution.state(entry['dispatch']) not in ('legacy', 'reserved'):
            raise Failure('execution_held', 'Reconcile the interrupted replacement before handover')
        replace(path, brief, body)
    return {**entry, **reservation}


def _brief_owner(opened, brief):
    from .assignment import _current_scope, _inspect_ticket, ownership
    owner = ownership(opened, brief)[-1]
    name = component(owner['owner'])
    env = os.environ
    role = env.get('SOFTWARE_FACTORY_COMPONENT')
    if opened['factory_run']:
        if role != 'ticket_orchestrator' or not owner.get('attempt'):
            raise Failure('dispatch_identity', 'Expected the assigned ticket orchestrator')
        scope = _current_scope(opened, owner)
        ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                                 worktree=opened['worktree'], attempt=owner['attempt']))
        if (ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != name
                or env.get('SOFTWARE_FACTORY_WORKER_NAME') != name
                or env.get('SOFTWARE_FACTORY_ASSIGNMENT_ID') != ticket['assignment']
                or env.get('SOFTWARE_FACTORY_ATTEMPT', '1') != str(owner['attempt'])
                or os.path.lexists(ticket['outcome'])):
            raise Failure('dispatch_identity', 'Expected the active ticket owner, assignment and attempt')
        execution.guard(owner['dispatch'])
    elif (role not in (None, 'factory_orchestrator')
          or env.get('SOFTWARE_FACTORY_WORKER_NAME') not in (None, '', name)
          or any(env.get('SOFTWARE_FACTORY_' + key) not in (None, '', opened[field])
                 for key, field in (('DELIVERY_RECORD', 'record'), ('RUN_ID', 'run'), ('TICKET_ID', 'ticket')))):
        raise Failure('dispatch_identity', 'Expected the standalone run owner')
    return owner


def append_brief(args):
    from .artifact import _read_body
    opened = layout('open', args.record, '--worktree', args.root)
    path = Path(opened['ticket_run'])
    text = _read_body(args.body)
    content = text.lstrip('\ufeff \t\n')
    if not content.strip() or re.search(r'[\x00-\x08\x0b-\x1f\x7f]', text) or content.splitlines()[0].strip() == '---':
        raise Failure('invalid_body', 'Supply nonempty Markdown judgments without frontmatter')
    # Match replacement publication and handover lock order. Standalone pins live in the delivery root.
    assignment_lock = locked(Path(opened['record']).parent) if opened['factory_run'] else nullcontext()
    with assignment_lock, locked(path.parent):
        if path.resolve() != path or not path.is_file():
            raise Failure('brief_missing', 'Pinned ticket brief is missing or unsafe')
        brief, body = load_note(path)
        validate_history(brief)
        if not body.strip() or any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket')):
            raise Failure('invalid_brief', 'Brief does not match the delivery pin')
        check_planning(opened, brief)
        owner = _brief_owner(opened, brief)
        attempt = owner.get('attempt')
        digest = hashlib.sha256(text.encode()).hexdigest()
        heading = f"### Judgments by `{owner['owner']}` ({'attempt ' + str(attempt) if attempt else 'standalone'})"
        entry = f'\n\n{heading}\n\n<!-- sha256:{digest} -->\n' + ''.join(
            f'> {line}\n' for line in text.splitlines())
        if entry not in body:
            replace(path, brief, body + entry)
    return {'ticket_run': str(path), 'owner': owner['owner'], 'attempt': attempt, 'body_sha256': digest}


def set_route(args):
    opened = layout('open', args.record, '--worktree', args.root)
    path = Path(opened['ticket_run'])
    if path.resolve() != path or not args.reason.strip():
        raise Failure('invalid_route', 'Expected a safe brief and routing rationale')
    with locked(path.parent):
        brief, body = load_note(path)
        validate_history(brief)
        if any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket')):
            raise Failure('invalid_brief', 'Brief does not match the delivery pin')
        check_planning(opened, brief)
        active = route(brief, args.mode, args.checklist, args.reason, staged=args.staged,
                       factory_run=opened['factory_run'], predecessor=args.predecessor,
                       docs_required=args.docs_required, replay_required=args.replay_required)
        if args.correction_scope is not None and not args.test_correction:
            raise Failure('invalid_route', 'Use --correction-scope only with --test-correction')
        if args.architecture_drift or args.test_correction:
            from .gate import affected_decisions
            from .artifact import current_report
            current_report(opened, brief)
            scope = args.correction_scope
            if args.test_correction and scope is None and not active['staged']:
                scope = 'ticket'
            affected = affected_decisions(opened, active, args.architecture_drift, scope, args.test_correction)
            brief['renewals'].append({'reason': args.reason, 'architecture_drift': args.architecture_drift,
                                      'test_correction': args.test_correction, 'correction_scope': scope, 'decisions': affected,
                                      'after_rounds': len(brief['rounds']), 'after_reports': len(brief['reports'])})
        replace(path, brief, body)
    return {'route': active, 'renewals': brief['renewals']}


def inspect(args):
    data = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
    return _access(data, planning_requirements(data), args.attempt)


def _retry_status(root, judgments, violations):
    directory = root / 'retries'
    states = []
    if directory.is_symlink():
        violations.append({'code': 'retry_path_unsafe', 'message': 'Retry ledger root is a symlink'})
    elif directory.exists() and not directory.is_dir():
        violations.append({'code': 'retry_path_unsafe', 'message': 'Retry ledger root is not a directory'})
    elif directory.is_dir():
        for path in sorted(directory.iterdir()):
            try:
                component(path.name)
                if path.is_symlink() or not path.is_dir():
                    raise Failure('retry_invalid', 'Retry prerequisite path is unsafe')
                with _lock(path):
                    records = _records(path, path.name)
                state = _state(records)
                if state['unknown']:
                    violations.append({'code': 'retry_unknown', 'message': f'Unresolved unknown retry state: {path.name}'})
                if state['haltEquivalent']:
                    judgments.append(f'Confirm a materially different action or resolution for {path.name}')
                states.append({'prerequisite': path.name, **state})
            except Failure as exc:
                violations.append({'code': 'retry_invalid', 'message': str(exc)})
    return states


def resume_check(args):
    record = str(Path(args.record).resolve())
    opened = layout('open', record, '--worktree', str(args.root))
    root = Path(opened['delivery_root'])
    brief = Path(opened['ticket_run'])
    if brief.is_symlink() or not brief.is_file():
        raise Failure('brief_missing', 'Pinned ticket brief is missing or unsafe')
    fields, _ = load_note(brief)
    frozen = validate_history(fields)
    check_planning(opened, fields)
    from .assignment import ownership
    history = ownership(opened, fields)
    latest, prior, ledgers = {}, {}, {}
    accepted = {}
    if (fields.get('record') != record or fields.get('run') != opened['run'] or
            fields.get('ticket') != opened['ticket'] or not isinstance(fields.get('rounds'), list)):
        raise Failure('brief_invalid', 'Ticket brief does not match the pinned run')

    violations, judgments, checked_rounds = [], [], []
    rounds_seen = set()
    for reference in fields['rounds']:
        round_path = Path(reference) if isinstance(reference, str) else Path()
        if (not isinstance(reference, str) or not round_path.is_absolute() or round_path.is_symlink() or
                round_path.resolve() != round_path or not round_path.is_relative_to(root) or
                reference in rounds_seen):
            violations.append({'code': 'round_link_invalid', 'message': 'Brief contains an invalid or duplicate round link'})
            continue
        rounds_seen.add(reference)
        if not round_path.is_file():
            violations.append({'code': 'round_missing', 'message': 'Brief links to a missing round'})
            continue
        round_fields, _, _, _ = _round(round_path, args.root)
        if round_fields['record'] != record:
            raise Failure('round_identity', 'Linked round conflicts with the pinned run')
        check_ordinal(latest, round_fields)
        record_decision(prior, frozen, reference, round_fields)
        retained_inputs(round_fields, root)
        for original in round_fields.get('accepted_producers', []):
            if accepted.get(str(root / original['path'])) != original['sha256']:
                raise Failure('invalid_round', 'Review references an unaccepted producer original')
        ledgers[round_fields['gate'], round_fields['scope']] = reference, round_fields
        assignments = round_fields['assignments']
        checked_assignments = []
        for item in assignments:
            if not isinstance(item, dict):
                violations.append({'code': 'assignment_invalid', 'message': 'Round contains a malformed assignment'})
                continue
            assignment, attempt = item.get('assignment'), item.get('attempt')
            role, writer = item.get('role'), item.get('writer')
            try:
                role_options = ['paths', record, round_fields['gate'], str(round_fields['round'])]
                if round_fields['scope'] not in ('ticket', 'cumulative'):
                    role_options += ['--scope', round_fields['scope']]
                role_paths = layout(*role_options, '--role', role, '--attempt', str(attempt), '--worktree', str(args.root))
            except (KeyError, TypeError, Failure):
                violations.append({'code': 'assignment_invalid', 'message': 'Assignment has invalid role or attempt paths'})
                continue
            dispatch = Path(role_paths['dispatch'])
            outcome = Path(role_paths['outcome'])
            digest = item.get('sha256')
            if (not isinstance(assignment, str) or not isinstance(writer, str) or type(attempt) is not int or
                    item.get('dispatch') != str(dispatch) or item.get('outcome') != str(outcome) or
                    not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)):
                violations.append({'code': 'assignment_identity', 'message': 'Assignment paths or identity are invalid'})
                continue
            if dispatch.is_symlink() or not dispatch.is_file() or hashlib.sha256(dispatch.read_bytes()).hexdigest() != digest:
                violations.append({'code': 'dispatch_digest', 'message': 'Original dispatch is missing or its digest conflicts'})
                continue
            dispatch_fields, _ = load_note(dispatch)
            identity = {'record': record, 'run': opened['run'], 'ticket': opened['ticket'],
                        'gate': round_fields['gate'], 'scope': round_fields['scope'],
                        'round': round_fields['round'], 'role': role, 'writer': writer,
                        'assignment': assignment, 'attempt': attempt, 'outcome': str(outcome),
                        'decision': round_fields['decision'], 'binding': round_fields['binding'],
                        'mode': round_fields['mode']}
            if any(dispatch_fields.get(key) != value for key, value in identity.items()):
                violations.append({'code': 'dispatch_identity', 'message': 'Original dispatch conflicts with its round assignment'})
                continue

            try:
                check_production_history(dispatch_fields, ledgers, root)
                # validate_one checks the receipt after the original outcome violations.
                launch_state = launch_status(item, validating_handoff=True)
                if any(writer == entry['owner'] for entry in history) and not never_launched(item):
                    raise Failure('review_independence', 'Ticket orchestrator assigned to a handoff')
            except Failure as exc:
                launch_state = 'unknown'
                violations.append({'code': exc.code, 'message': str(exc)})
            if launch_state == 'settled':
                judgments.append(f"Retain the retirement and any rejected original for {assignment}")
            elif outcome.is_symlink():
                violations.append({'code': 'outcome_symlink', 'message': 'Outcome destination is a symlink'})
            elif not outcome.is_file():
                if item.get('outcome_sha256') is not None:
                    violations.append({'code': 'accepted_outcome_missing', 'message': f'Accepted outcome is missing for {assignment}'})
            else:
                actual = hashlib.sha256(outcome.read_bytes()).hexdigest()
                expected = item.get('outcome_sha256')
                if expected is not None and expected != actual:
                    violations.append({'code': 'outcome_digest', 'message': f'Original outcome digest conflicts for {assignment}'})
                try:
                    outcome_fields = validate_one(round_path, assignment, attempt)
                    if not isinstance(outcome_fields, dict):
                        raise Failure('handoff_invalid', 'Outcome validation returned no metadata')
                except Failure as exc:
                    violations.append({'code': 'outcome_invalid', 'message': str(exc)})
                else:
                    if expected is None and reference not in frozen:
                        judgments.append(f"Bind the original outcome digest for {assignment}")
                    status = outcome_fields.get('status', outcome_fields.get('Status'))
                    if expected == actual and status == 'COMPLETE' and role in ('author', 'fixer', 'verifier'):
                        accepted[str(outcome)] = actual
                    if status not in ('COMPLETE', 'BLOCKED', 'APPROVED', 'REQUEST_CHANGES'):
                        judgments.append(f"Assess unrecognized or missing outcome status for {assignment}")
            checked_assignments.append({'assignment': assignment, 'attempt': attempt,
                                        'dispatch': str(dispatch), 'outcome': str(outcome),
                                        'launchState': launch_state})
        checked_rounds.append({'path': str(round_path), 'assignments': checked_assignments})

    from .artifact import current_report
    from .hold import holds_at
    report = current_report(opened, fields)
    holds = holds_at(root)
    if any(item['state'] == 'unknown' for item in holds):
        violations.append({'code': 'effect_unknown', 'message': 'Reconcile unresolved external effects'})
    retries = _retry_status(root, judgments, violations)
    return result({'record': record, 'rounds': checked_rounds, 'retries': retries, 'holds': holds, 'report': report,
                   'owner': history[-1]['owner'], 'ownership': history,
                   'planning': fields.get('planning'), 'routes': fields.get('routes'), 'renewals': fields.get('renewals')},
                  judgment_required=judgments, violations=violations)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('init')
    action.add_argument('run')
    action.add_argument('ticket')
    action.add_argument('--factory-run')
    action.add_argument('--planning-root')
    action.add_argument('--record')
    action.add_argument('--owner', default='orchestrator')
    action.set_defaults(handler=init)
    action = actions.add_parser('brief')
    action.add_argument('record')
    action.add_argument('--body', required=True)
    action.set_defaults(handler=append_brief)
    action = actions.add_parser('handover')
    action.add_argument('record')
    action.add_argument('--owner', required=True)
    action.add_argument('--attempt', type=int, required=True)
    action.add_argument('--dispatch-sha256', required=True)
    action.add_argument('--reserve', action='store_true', help='Claim a new launch only after successful validation')
    action.set_defaults(handler=handover)
    action = actions.add_parser('route')
    action.add_argument('record')
    action.add_argument('--mode', choices=('light', 'full'), required=True)
    action.add_argument('--predecessor', choices=('present', 'absent'),
                        help='Can an existing executable boundary reach the assertion? Absent selects full staged.')
    action.add_argument('--reason', required=True)
    for flag in ('checklist', 'staged', 'docs-required', 'replay-required', 'architecture-drift', 'test-correction'):
        action.add_argument('--' + flag, action='store_true')
    action.add_argument('--correction-scope', help='Earliest affected staged slice or plan; otherwise ticket')
    action.set_defaults(handler=set_route)
    action = actions.add_parser('inspect')
    action.add_argument('record')
    action.add_argument('--attempt')
    action.set_defaults(handler=inspect)
    action = actions.add_parser('resume-check')
    action.add_argument('record')
    action.set_defaults(handler=resume_check)
