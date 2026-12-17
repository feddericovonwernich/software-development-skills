"""Reconcile pinned worker rounds and factory ticket handoffs."""

import hashlib
import os
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

from ..delivery import execution
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import parse_launch_claim
from ..delivery.gate import read_round
from ..delivery.ticket import read_brief, read_ticket_dispatch, read_ticket_outcome
from ..planning import read_note
from ..handoffs.handoff import validate_one
from ..delivery.run import resume_check


def _factory_paths(factory_run, run, ticket, attempt=1):
    factory_run = str(Path(factory_run).absolute())
    options = ['factory', run, ticket, factory_run]
    if attempt != 1:
        options += ['--attempt', str(attempt)]
    paths = layout(*options)
    record = Path(paths['record'])
    if record.is_symlink() or not record.is_file():
        raise Failure('delivery_missing', 'Pinned ticket delivery locator is missing or unsafe')
    opened = layout('open', str(record))
    if opened['run'] != run or opened['ticket'] != ticket or opened.get('factory_run') != factory_run:
        raise Failure('delivery_mismatch', 'Pinned ticket locator does not match the requested factory run')
    return paths, opened


def _orchestrator(fields):
    writer = component(fields.get('writer'))
    orchestrator = component(fields.get('orchestrator'))
    if writer == orchestrator:
        raise Failure('dispatch_identity', 'Dispatch author and ticket orchestrator must be distinct')
    return orchestrator


def _dispatches(factory_run, run, ticket):
    paths, opened = _factory_paths(factory_run, run, ticket)
    directory = Path(paths['record']).parent
    found = []
    for path in directory.iterdir():
        match = re.fullmatch(r'ticket-dispatch(?:-([0-9]{2,}))?\.md', path.name)
        if not match:
            continue
        attempt = int(match.group(1) or 1)
        expected, _ = _factory_paths(factory_run, run, ticket, attempt)
        if path != Path(expected['dispatch']) or path.is_symlink() or not path.is_file():
            raise Failure('dispatch_invalid', 'Ticket dispatch path is unsafe or inconsistent with layout')
        fields, _ = read_ticket_dispatch(path)
        if (fields.get('run') != run or fields.get('ticket') != ticket or fields.get('attempt') != attempt):
            raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its pinned path')
        assignment = component(fields.get('assignment'))
        orchestrator = _orchestrator(fields)
        found.append((attempt, path, fields, assignment, orchestrator, expected, opened))
    return found


def _launch(path, expected=None):
    claim = Path(str(path) + '.launch.json')
    if execution.state(path) == 'uncertain':
        return True, True
    if not (claim.is_symlink() or claim.exists()):
        return False, False
    if claim.is_symlink() or not claim.is_file():
        return True, True
    try:
        data = parse_launch_claim(claim.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('state') == 'unknown' or data.get('status') == 'unknown':
            return True, True
        if expected is None:
            return True, False
        return True, bool(data.keys() - expected.keys() - {'feedback', 'execution_id', 'generation'}) or any(
            data.get(k) != v or type(data[k]) is not type(v) for k, v in expected.items()
            if k not in ('assignment', 'attempt', 'dispatch_sha256', 'feedback') or k in data)
    except (OSError, UnicodeError, ValueError):
        return True, True


def reconcile_round(args):
    path = Path(args.round_file).absolute()
    if path.is_symlink() or not path.is_file() or path.resolve() != path:
        raise Failure('invalid_round', 'Round file is missing, unsafe or noncanonical')
    fields, _ = read_round(path)
    record = fields.get('record')
    if not isinstance(record, str) or not Path(record).is_absolute():
        raise Failure('invalid_round', 'Round has no absolute delivery record')
    checked = resume_check(SimpleNamespace(record=record, root=args.root))
    round_data = next((item for item in checked['data']['rounds'] if item['path'] == str(path)), None)
    violations = list(checked['violations'])
    if round_data is None:
        violations.append({'code': 'round_not_linked', 'message': 'Round is not linked from its pinned ticket brief'})
        return result({'round': str(path), 'assignments': []},
                      judgment_required=('Determine whether unobserved work remains active before replacement.',),
                      violations=violations)
    assignments = []
    for item in round_data['assignments']:
        outcome = Path(item['outcome'])
        dispatch = Path(item['dispatch'])
        claimed, claim_unknown = _launch(dispatch)
        assignment, attempt = item['assignment'], item['attempt']
        expected = next((entry.get('outcome_sha256') for entry in fields.get('assignments', [])
                         if isinstance(entry, dict) and entry.get('assignment') == assignment and
                         entry.get('attempt') == attempt), None)
        record_item = {'assignment': assignment, 'attempt': attempt, 'dispatch': str(dispatch),
                       'outcome': str(outcome), 'launch_claim_present': claimed}
        if item.get('launchState') == 'settled':
            record_item.update(status='settled', held=False)
        elif item.get('launchState') == 'unknown' or claim_unknown:
            record_item.update(status='unknown', held=True)
        elif outcome.is_symlink():
            record_item.update(status='invalid_outcome', held=True)
        elif not outcome.is_file():
            record_item.update(status='active_claim' if claimed else 'missing_outcome', held=claimed)
        else:
            try:
                metadata = validate_one(path, assignment, attempt)
                digest = hashlib.sha256(outcome.read_bytes()).hexdigest()
                if expected is not None and expected != digest:
                    raise Failure('outcome_digest', 'Accepted outcome digest changed')
                record_item.update(status='validated_outcome', held=False,
                                   accepted=expected is not None, outcome_status=metadata.get('status', metadata.get('Status')))
            except (Failure, OSError) as exc:
                record_item.update(status='invalid_outcome', held=True, error=str(exc))
        assignments.append(record_item)
    return result({'round': str(path), 'assignments': assignments},
                  judgment_required=('Inspect live worker state before treating a launch claim as inactive; validate authorship and outcome meaning.',),
                  violations=violations)


def _repository(path, branch=None):
    if not isinstance(path, str) or not Path(path).is_absolute() or str(Path(path).resolve()) != path:
        raise Failure('dispatch_identity', 'A canonical absolute implementation checkout is required')
    try:
        def git(*args):
            return subprocess.check_output(['git', '-C', path, *args], text=True, timeout=10,
                                           stderr=subprocess.DEVNULL).rstrip('\n')
        if git('rev-parse', '--show-toplevel') != path or (
                branch and git('symbolic-ref', 'HEAD') != f'refs/heads/{branch}'):
            raise Failure('dispatch_identity', 'Implementation checkout or branch differs from dispatch')
        return git('rev-parse', '--path-format=absolute', '--git-common-dir')
    except (OSError, subprocess.SubprocessError):
        raise Failure('dispatch_identity', 'Cannot verify implementation repository') from None


def prepare_ticket(args):
    """Publish the first assignment from the selected, validated planning ticket."""
    import os
    from ..delivery import schedule
    from ..planning import ticket
    from ..handoffs.artifact import _read_body
    from .._records import render
    from ..delivery.round import publish_or_recover

    factory_run = str(schedule.require_owner(args.root))
    run = component(os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
    paths = layout('factory', run, args.ticket, factory_run)
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', args.orchestrator):
        raise Failure('dispatch_identity', 'Expected a valid Herdr orchestrator name')
    readiness = ticket.validate(SimpleNamespace(root=args.root, slug=args.slug, id=args.ticket, allow_pi=args.allow_pi))
    if readiness['violations']:
        return readiness
    selection = schedule.check(SimpleNamespace(root=args.root, manifest=args.manifest, ticket=[args.ticket],
                                               planning_ticket=(args.ticket, args.slug)))
    if selection['violations']:
        return selection
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_source', 'Describe the approved scope, authority and required proof')
    fields = dict(run=run, ticket=args.ticket, attempt=1, assignment=f'{args.orchestrator}-01',
                  writer=args.writer, orchestrator=args.orchestrator, factory_run=factory_run,
                  record=paths['record'], outcome=paths['outcome'], repository=args.repository or str(args.root),
                  branch=args.branch, base=args.base)
    from ..recovery.recovery import require_access
    recovery = require_access(args.root, args.ticket, run)
    if recovery:
        fields['recovery'] = recovery.get('adoption', recovery['digest'])
        body += (f"\n\nSuccessor to orphan `{recovery['source']['run']}`. Candidate only: "
                 f"`{recovery['archive']}/candidate` (read-only, snapshot `{recovery['snapshot']}`). "
                 "Reassess scope, port only appropriate work and obtain fresh evidence and independent reviews. "
                 "No prior authorization, effect clearance or verdict transfers.\n")
    inspected = inspect_ticket(SimpleNamespace(root=args.root, worktree=None, **fields), draft_fields=fields)
    if Path(paths['record']).exists() or Path(paths['dispatch'] + '.launch.json').exists() or Path(paths['outcome']).exists():
        raise Failure('launch_conflict', 'Assignment already launched or settled; reconcile the original')
    inspected['sha256'] = publish_or_recover(Path(paths['dispatch']), render(fields, body))
    return result(inspected, judgment_required=readiness['judgment_required'] + selection['judgment_required'])


def _handoff_body(path):
    from ..handoffs.artifact import _read_body
    body = _read_body(path)
    content = body.lstrip('\ufeff \t\n')
    if not content.strip() or content.splitlines()[0].strip() == '---' or re.search(r'[\x00-\x08\x0b-\x1f\x7f]', body):
        raise Failure('invalid_body', 'Supply a nonempty Markdown handoff without frontmatter')
    return body


def _prepare_replacement(args):
    from ..delivery import schedule
    from .._records import render
    from ..handoffs.artifact import _read_json
    from ..delivery.round import locked, publish_or_recover

    saved = _read_json(args.reconciliation)
    prior = saved.get('data') if isinstance(saved, dict) else None
    if (not isinstance(prior, dict) or saved.get('ok') is not True or saved.get('violations') != []
            or prior.get('status') != 'matched_outcome' or prior.get('outcome_status') != 'BLOCKED'
            or prior.get('launch_claim_present') is not True or type(prior.get('attempt')) is not int
            or not prior.get('dispatch_sha256') or not prior.get('outcome_sha256')):
        raise Failure('invalid_resume', 'Expected saved reconciliation of a claimed BLOCKED handoff')
    body = _handoff_body(args.body)
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', args.orchestrator):
        raise Failure('dispatch_identity', 'Expected a valid Herdr orchestrator name')

    with schedule._ownership(args.root) as (owner, _, _):
        run, factory_run = owner['run'], owner['factory_run']
        attempt = _attempt(prior['attempt'] + 1)
        paths, opened = _factory_paths(factory_run, run, args.ticket, attempt)
        if (prior.get('run'), prior.get('ticket'), prior.get('delivery_record')) != (run, args.ticket, paths['record']):
            raise Failure('invalid_resume', 'Reconciliation differs from this factory ticket')
        dispatch = Path(paths['dispatch'])
        with locked(dispatch.parent), locked(Path(opened['delivery_root'])):
            for path in (Path(str(dispatch) + '.launch.json'), Path(paths['outcome'])):
                if path.is_symlink() or path.exists():
                    raise Failure('launch_conflict', 'Replacement already claimed or settled; reconcile it')
            retry = dict(attempt=attempt, orchestrator=args.orchestrator) if dispatch.exists() else None
            resume = (paths['record'], str(prior['attempt']), prior['dispatch_sha256'], prior['outcome_sha256'])
            selection = schedule.check(SimpleNamespace(root=args.root, manifest=args.manifest, ticket=[args.ticket],
                                                       resume_blocked=[resume], replacement=retry, reconciliation=prior))
            if not selection['ok']:
                return selection
            previous = selection['data']['resumed'][args.ticket]
            assignment = f'{args.orchestrator}-{attempt:02}'
            if (args.orchestrator == previous['orchestrator'] or
                    any(row[3] == assignment and row[0] != attempt
                        for row in _dispatches(factory_run, run, args.ticket))):
                raise Failure('dispatch_identity', 'Expected a distinct replacement assignment and orchestrator')
            fields = {key: previous[key] for key in ('run', 'ticket', 'factory_run', 'record', 'writer',
                                                     'repository', 'branch', 'base')}
            fields.update(attempt=attempt, assignment=assignment, orchestrator=args.orchestrator,
                          outcome=paths['outcome'], resume_outcome_sha256=prior['outcome_sha256'])
            from ..recovery.recovery import require_access
            recovery = require_access(args.root, args.ticket, run)
            if recovery:
                fields['recovery'] = recovery.get('adoption', recovery['digest'])
            if previous.get('pi_authorized'):
                fields['pi_authorized'] = True
            inspected = _inspect_ticket(SimpleNamespace(root=args.root, **fields), draft_fields=fields)
            inspected['sha256'] = publish_or_recover(dispatch, render(fields, body))
            return result(inspected, judgment_required=selection['judgment_required'])


def inspect_ticket(args, *, draft_fields=None):
    ticket = _inspect_ticket(args, draft_fields=draft_fields)
    if getattr(args, 'launch', False):
        from ..delivery.journal import _check_launch
        _check_launch(ticket)
    if args.attempt > 1:
        from ..planning.ticket import planning_requirements
        opened = layout('open', ticket['record'])
        fields = draft_fields if draft_fields is not None else read_ticket_dispatch(Path(ticket['dispatch']))[0]
        planning = planning_requirements(opened)
        brief = Path(opened['ticket_run'])
        if brief.is_file():
            state, _ = read_brief(brief)
            if state.get('planning') != planning:
                raise Failure('invalid_resume', 'Planning ticket differs from the pinned brief')
            if state.get('reports') and 'resume_outcome_sha256' not in fields:
                from ..handoffs.artifact import current_report
                report = current_report(opened, state)
                if report and 'preflight_ticket_sha256' in report:
                    raise Failure('invalid_resume', 'Preflight replacement requires the original blocked outcome digest')
        if ('resume_outcome_sha256' in fields or
                planning and read_note(Path(planning['path']))[0].get('status') == 'Blocked'):
            blocked_resume(opened, fields.get('resume_outcome_sha256'),
                           replacement=ticket if draft_fields is None else None,
                           allow_pi=fields.get('pi_authorized') is True)
    return ticket


def reserve_ticket(args):
    """Claim a checked native launch under the same ownership lock as recovery decisions."""
    import os
    from ..delivery import schedule
    from ..delivery.journal import _check_launch

    ticket = inspect_ticket(args)
    planning = Path(ticket['planning_root'])
    with schedule._ownership(planning) as (owner, _, _):
        checked = _inspect_ticket(args, locked_owner=owner)
        if checked != ticket or ticket['sha256'] != args.digest:
            raise Failure('dispatch_digest', 'Assignment changed before reservation')
        _check_launch(ticket)
        if os.path.lexists(ticket['outcome']) or (args.attempt == 1 and os.path.lexists(ticket['record'])):
            raise Failure('launch_conflict', 'Ticket already pinned or settled')
        worktree = args.worktree
        if args.attempt > 1:
            opened = layout('open', ticket['record'])
            if os.path.lexists(opened['ticket_run']):
                raise Failure('launch_conflict', 'Reserve an initialized replacement with run handover')
            for attempt, path, *_ in _dispatches(ticket['factory_run'], ticket['run'], ticket['ticket']):
                if attempt < args.attempt:
                    execution.require_closed(path)
            worktree = opened['worktree']
        claim = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'feedback')}
        claim.update(name=ticket['orchestrator'], dispatch_sha256=args.digest)
        ticket.update(execution.reserve(claim, args.digest, worktree))
    return ticket


def _inspect_ticket(args, *, draft_fields=None, locked_owner=None):
    component(args.run)
    component(args.ticket)
    factory_run = str(Path(args.factory_run).absolute())
    planning = Path(factory_run).parent.parent.parent.parent.parent
    if planning != args.root:
        if not getattr(args, 'launch', False):
            raise Failure('invalid_factory_run', 'Factory run must belong to the requested planning checkout')
        if _repository(str(args.root)) != _repository(str(planning)):
            raise Failure('dispatch_identity', 'Launch only from the planning checkout or a linked worktree')
    if getattr(args, 'launch', False):
        from ..delivery.schedule import require_owner
        owned = locked_owner['factory_run'] if locked_owner else str(require_owner(planning))
        if owned != factory_run:
            raise Failure('schedule_owner', 'Launch requires ownership of this factory run')
    options = ['factory', args.run, args.ticket, factory_run, '--attempt', str(args.attempt)]
    paths = layout(*options)
    dispatch = Path(paths['dispatch'])
    if draft_fields is None:
        if dispatch.resolve() != dispatch or not dispatch.is_file():
            raise Failure('dispatch_missing', 'Ticket dispatch is missing or unsafe')
        raw = dispatch.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        fields, _ = read_ticket_dispatch(dispatch, raw=raw)
    else:
        fields, digest = draft_fields, None
    orchestrator = _orchestrator(fields)
    assignment = component(fields.get('assignment'))
    for key in ('branch', 'base'):
        value = fields.get(key)
        if (not isinstance(value, str) or not value.strip() or value != value.strip() or
                any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise Failure('dispatch_identity', f'Ticket dispatch requires a valid {key}')
    identity = {'run': args.run, 'ticket': args.ticket, 'attempt': args.attempt,
                'factory_run': factory_run, 'record': paths['record'], 'outcome': paths['outcome']}
    if (type(fields.get('attempt')) is not int or
            any(fields.get(key) != value for key, value in identity.items()) or
            ('dispatch' in fields and fields['dispatch'] != paths['dispatch'])):
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its factory paths')
    repository = fields.get('repository')
    common = _repository(repository)
    if args.attempt > 1:
        original, _ = read_ticket_dispatch(Path(layout('factory', args.run, args.ticket, factory_run)['dispatch']))
        if any(fields[key] != original.get(key) for key in ('repository', 'branch', 'base')):
            raise Failure('dispatch_identity', 'Replacement must preserve the original repository, branch and base')
        opened = layout('open', paths['record'])
        worktree = opened['worktree']
        if 'answer_binding' in fields:
            from ..planning.question import validate_answer_binding
            validate_answer_binding(fields, opened)
    else:
        if 'answer_binding' in fields:
            raise Failure('dispatch_identity', 'Only a replacement dispatch can bind an answer')
        worktree = args.worktree
    from ..recovery.recovery import check_dispatch
    check_dispatch(planning, fields, launch=getattr(args, 'launch', False), worktree=worktree)
    if worktree and _repository(worktree, fields['branch']) != common:
        raise Failure('dispatch_identity', 'Delivery checkout belongs to another repository')
    return {**identity, 'dispatch': str(dispatch), 'planning_root': str(planning), 'feedback': paths['feedback'],
            'assignment': assignment, 'sha256': digest,
            'writer': fields['writer'], 'orchestrator': orchestrator,
            'repository': repository, 'branch': fields['branch'], 'base': fields['base']}


def owner_record(opened, attempt, after_reports, *, historical=False):
    """Bind the assignment only after checking the actual delivery checkout."""
    if not opened['factory_run']:
        raise Failure('dispatch_identity', 'A factory locator is required for ownership transfer')
    ticket = inspect_ticket(SimpleNamespace(root=Path(opened['planning_root']), worktree=opened['worktree'],
                                          attempt=attempt, **{k: opened[k] for k in ('factory_run', 'run', 'ticket')}))
    if ticket['record'] != opened['record']:
        raise Failure('dispatch_identity', 'Assignment does not own this delivery locator')
    if not historical:
        from ..delivery.journal import _check_launch
        _check_launch(ticket)
    return {'attempt': attempt, 'owner': ticket['orchestrator'], 'after_reports': after_reports,
            'dispatch': ticket['dispatch'], 'sha256': ticket['sha256']}


def ownership(opened, brief):
    """Validate retained ownership without requiring historical branches to be checked out."""
    history = brief.get('ownership', [])
    reports = brief.get('reports', [])
    if not isinstance(history, list) or not isinstance(reports, list) or not brief.get('owner'):
        raise Failure('invalid_brief', 'Invalid ownership or report history')
    if not history:
        return [{'owner': brief['owner'], 'after_reports': 0}]
    attempt = boundary = 0
    for entry in history:
        if (not opened['factory_run'] or not isinstance(entry, dict) or type(entry.get('attempt')) is not int
                or entry['attempt'] <= attempt or type(entry.get('after_reports')) is not int
                or not boundary <= entry['after_reports'] <= len(reports)):
            raise Failure('invalid_brief', 'Invalid ownership sequence')
        attempt, boundary = entry['attempt'], entry['after_reports']
        paths = layout('factory', opened['run'], opened['ticket'], opened['factory_run'], '--attempt', attempt)
        path = Path(paths['dispatch'])
        if paths['record'] != opened['record'] or entry.get('dispatch') != str(path) or not path.is_file():
            raise Failure('dispatch_digest', 'Missing ticket ownership dispatch')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry.get('sha256'):
            raise Failure('dispatch_digest', 'Changed ticket ownership dispatch')
        fields, _ = read_ticket_dispatch(path, raw=raw)
        if (entry.get('owner') != _orchestrator(fields) or fields.get('attempt') != attempt
                or any(fields.get(k) != opened[k] for k in ('run', 'ticket', 'factory_run', 'record'))
                or fields.get('outcome') != paths['outcome']):
            raise Failure('dispatch_identity', 'Ticket ownership conflicts with its assignment')
        if 'answer_binding' in fields:
            if attempt == 1:
                raise Failure('dispatch_identity', 'Only a replacement dispatch can bind an answer')
            from ..planning.question import validate_answer_binding
            validate_answer_binding(fields, opened)
    if history[0]['owner'] != brief['owner'] or history[0]['after_reports'] != 0:
        raise Failure('invalid_brief', 'Original ticket owner changed')
    return history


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
    writer = _orchestrator(dispatch_fields)
    if (dispatch_fields.get('run') != args.run or dispatch_fields.get('ticket') != args.ticket or
            type(dispatch_fields.get('attempt')) is not int or dispatch_fields['attempt'] != args.attempt or
            dispatch_fields.get('factory_run') != opened['factory_run'] or
            dispatch_fields.get('record') != paths['record'] or dispatch_fields.get('outcome') != paths['outcome']):
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its pinned path')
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
        outcome_writer = component(outcome_fields.get('writer'))
        identity = {'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                    'attempt': args.attempt}
        if (type(outcome_fields.get('attempt')) is not int or outcome_fields.get('status') not in ('COMPLETE', 'BLOCKED')
                or outcome_fields.get('record', paths['record']) != paths['record']
                or any(outcome_fields.get(key) != value for key, value in identity.items()) or outcome_writer != writer):
            status = 'invalid_outcome'
            violations.append({'code': 'outcome_identity', 'message': 'Ticket outcome conflicts with its dispatch'})
        else:
            status = 'matched_outcome'
            data['outcome_status'] = outcome_fields['status']
            data.update(dispatch_sha256=args.dispatch_sha256, outcome_sha256=args.outcome_sha256)
    data['status'] = status
    return result(data, judgment_required=('Verify live assignment state, original outcome meaning and delivery evidence; matching records do not establish authority or completion.',), violations=violations)


def _current_scope(opened, owner, replacement=None):
    scope = {k: opened[k] for k in ('factory_run', 'run', 'ticket')}
    attempts = _dispatches(**scope)
    latest = owner['attempt']
    if replacement:
        latest += 1
        if replacement['attempt'] != latest or replacement['orchestrator'] == owner['owner']:
            raise Failure('invalid_resume', 'Expected a distinct replacement on the next attempt')
    directory = Path(opened['record']).parent
    claims = {row[1].name + '.launch.json' for row in attempts}
    outcomes = {Path(row[5]['outcome']).name for row in attempts if row[0] <= owner['attempt']}
    if (max((row[0] for row in attempts), default=0) != latest or len({row[3] for row in attempts}) != len(attempts)
            or any(p.name not in claims for p in directory.glob('ticket-dispatch*.md.launch.json'))
            or any(p.name not in outcomes for p in directory.glob('outcome-*.md'))):
        raise Failure('invalid_resume', 'Stale or ambiguous ticket assignment')
    return scope


def active_ticket(opened, owner):
    """Check the current, unpublished ticket independently of the caller's role."""
    if not owner.get('attempt'):
        raise Failure('dispatch_identity', 'Expected the assigned ticket orchestrator')
    scope = _current_scope(opened, owner)
    ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                             worktree=opened['worktree'], attempt=owner['attempt']))
    if (ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']
            or os.path.lexists(ticket['outcome'])):
        raise Failure('dispatch_identity', 'Reconcile the original ticket outcome and settle outstanding dispatches')
    return ticket


def blocked_resume(opened, outcome_sha256, *, replacement=None, allow_pi=False, reconciliation=None, expected_status=None):
    """Check the current owner before scheduling and again before transferring the pin."""
    from ..planning.ticket import validate
    if not opened['factory_run'] or not outcome_sha256:
        raise Failure('invalid_resume', 'Expected a factory pin and retained blocked outcome digest')
    root = Path(opened['planning_root'])
    checked = resume_check(SimpleNamespace(record=opened['record'], root=Path(opened['worktree'])))
    data = checked['data']
    owner = data['ownership'][-1]
    report = data['report']
    brief, _ = read_brief(Path(opened['ticket_run']))
    if (not checked['ok'] or not data['planning'] or not report or report['status'] != 'BLOCKED'
            or report['writer'] != owner['owner'] or 'attempt' not in owner
            or len(brief['reports']) <= owner['after_reports']
            or brief['reports'][-1].get('after_rounds') != len(data['rounds'])
            or any(a['launchState'] not in ('accepted', 'settled')
                   for r in data['rounds'] for a in r['assignments'])):
        raise Failure('invalid_resume', 'Expected a reconciled run with a current owner and BLOCKED report')
    path = Path(data['planning']['path'])
    raw = path.read_bytes()
    meta, _ = read_note(path, raw=raw)
    status = meta.get('status')
    if expected_status is not None and status != expected_status:
        raise Failure('invalid_resume', 'Scheduling status differs from the pinned planning ticket')
    if status == 'Ready':
        if (report.get('preflight_ticket_sha256') != hashlib.sha256(raw).hexdigest()
                or not report.get('outcome') or any(read_round(Path(p))[0]['gate'] != 'inputs' for p in brief['rounds'])):
            raise Failure('invalid_resume', 'Expected an unchanged Ready ticket blocked before production')
    elif status != 'Blocked' or 'preflight_ticket_sha256' in report:
        raise Failure('invalid_resume', 'Planning status differs from the blocked handoff')
    validation = validate(SimpleNamespace(root=root, slug=path.parent.parent.name, id=opened['ticket'],
                                          resume=True, allow_pi=allow_pi))
    if not validation['ok'] or validation['data']['path'] != str(path):
        raise Failure('invalid_resume', 'Pinned planning ticket failed resume validation')

    scope = _current_scope(opened, owner, replacement)
    args = SimpleNamespace(**scope, root=root, attempt=owner['attempt'], worktree=opened['worktree'],
                           dispatch_sha256=owner['sha256'], outcome_sha256=outcome_sha256, require_claim=True)
    prior = _inspect_ticket(args)
    execution.require_closed(prior['dispatch'])
    matched = reconcile_ticket(args)
    if (not matched['ok'] or not matched['data']['launch_claim_present']
            or matched['data'].get('outcome_status') != 'BLOCKED'):
        raise Failure('invalid_resume', 'Expected the original launch claim and matched BLOCKED outcome')
    if reconciliation is not None and (matched['data'] != reconciliation or 'outcome' not in report):
        raise Failure('invalid_resume', 'Expected the same reconciled handoff and linked blocked report')
    from ..handoffs._blocked import validate_blocked_link
    validate_blocked_link(opened, prior, brief['reports'][-1], report)
    return prior, checked['judgment_required'] + validation['judgment_required'] + matched['judgment_required']


def _completed_report(opened, data, owner):
    from ..review.closure import inspect_manifest

    brief, _ = read_brief(Path(opened['ticket_run']))
    report = data['report']
    links = brief.get('reports', [])
    if (not report or report['status'] != 'COMPLETE' or report['writer'] != owner['owner']
            or len(links) <= owner['after_reports'] or links[-1].get('after_rounds') != len(data['rounds'])
            or not re.fullmatch(r'[0-9a-f]{64}', str(report.get('closure_sha256', '')))
            or any(a['launchState'] not in ('accepted', 'settled')
                   for r in data['rounds'] for a in r['assignments'])):
        raise Failure('invalid_report', 'Expected settled work and a current COMPLETE report; use block-ticket for blockers')
    ticket = read_note(Path(data['planning']['path']))[0] if data['planning'] else {}
    if ticket.get('status') != 'Done':
        raise Failure('invalid_ticket', 'Complete the authorized planning ticket transition before submitting')
    if ticket.get('verificationReportSha256') != links[-1]['sha256']:
        raise Failure('invalid_report', 'The current report differs from the report that authorized Done')
    manifest = Path(opened['delivery_root']) / f"closure-{report['closure_sha256']}.json"
    verified = inspect_manifest(manifest, Path(opened['worktree']))
    if verified['record'] != opened['record'] or verified['report_sha256'] != links[-1]['sha256']:
        raise Failure('invalid_report', 'Closure does not match the assigned report')
    return links[-1]


def _submit_ticket(args):
    import os
    from ..handoffs._blocked import _fields
    from .._records import publish, render
    from ..delivery.round import locked

    env = os.environ
    if env.get('SOFTWARE_FACTORY_COMPONENT') != 'ticket_orchestrator':
        raise Failure('dispatch_identity', 'Expected the dispatched ticket owner on the assigned delivery pin')
    opened = layout('open', args.record, '--worktree', args.root)
    body = _handoff_body(args.body)
    root = Path(opened['delivery_root'])
    with locked(Path(opened['record']).parent), locked(root):
        checked = resume_check(args)
        if not checked['ok']:
            return checked
        data = checked['data']
        owner = data['ownership'][-1]
        if 'attempt' not in owner:
            raise Failure('dispatch_identity', 'Expected a registered factory assignment')
        scope = _current_scope(opened, owner)
        ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                                worktree=opened['worktree'], attempt=owner['attempt']))
        if (ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']
                or env.get('SOFTWARE_FACTORY_WORKER_NAME') != owner['owner']
                or env.get('SOFTWARE_FACTORY_ASSIGNMENT_ID') != ticket['assignment']
                or env.get('SOFTWARE_FACTORY_ATTEMPT', '1') != str(owner['attempt'])
                or env.get('SOFTWARE_FACTORY_DISPATCH', ticket['dispatch']) != ticket['dispatch']):
            raise Failure('dispatch_identity', 'Expected the active ticket owner, assignment and attempt')
        expected = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'attempt', 'assignment')}
        expected.update(name=owner['owner'], dispatch_sha256=owner['sha256'], feedback=ticket['feedback'])
        if _launch(ticket['dispatch'], expected) != (True, False):
            raise Failure('launch_claim_invalid', 'Expected the original matching ticket launch claim')
        execution.guard(ticket['dispatch'])
        link = _completed_report(opened, data, owner)
        fields = _fields(ticket, data['report'].get('evidence', []))
        fields.update(status=data['report']['status'], report=str(root / link['path']), report_sha256=link['sha256'])
        if any(key in data['report'] and (type(data['report'][key]) is not type(value) or data['report'][key] != value)
               for key, value in fields.items()):
            raise Failure('invalid_report', 'Report conflicts with the assigned ticket outcome')
        outcome = Path(ticket['outcome'])
        text = render(fields, body)
        try:
            publish(outcome, text)
        except FileExistsError:
            if outcome.is_symlink() or not outcome.is_file() or outcome.read_bytes() != text.encode():
                raise Failure('original_mismatch', 'Conflicting or unsafe ticket outcome') from None
    return result({**fields, 'outcome_sha256': hashlib.sha256(text.encode()).hexdigest()},
                  judgment_required=checked['judgment_required'] + [
                      'Independently reconcile the original outcome, writer and delivery evidence before acceptance.'])


def _attempt(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise Failure('invalid_attempt', 'Attempt must be a positive integer') from None
    if number < 1 or number > 999999:
        raise Failure('invalid_attempt', 'Attempt must be between 1 and 999999')
    return number


def register(parser):
    from ..handoffs import _submission
    actions = parser.add_subparsers(required=True)
    _submission.register(actions)
    action = actions.add_parser('reconcile')
    action.add_argument('round_file')
    action.set_defaults(handler=reconcile_round)
    from ..handoffs._blocked import block_ticket
    action = actions.add_parser('block-ticket')
    action.add_argument('record', type=Path)
    action.add_argument('--attempt', type=_attempt, required=True)
    action.add_argument('--body', type=Path, required=True)
    action.add_argument('--evidence', type=Path)
    action.add_argument('--decision', help='Missing authority, owner decision or condition required to resume')
    action.set_defaults(handler=block_ticket)
    action = actions.add_parser('submit-ticket')
    action.add_argument('record', type=Path)
    action.add_argument('--body', type=Path, required=True)
    action.set_defaults(handler=_submit_ticket)
    action = actions.add_parser('reconcile-ticket')
    action.add_argument('factory_run')
    action.add_argument('run')
    action.add_argument('ticket')
    action.add_argument('--attempt', type=_attempt, required=True)
    action.add_argument('--dispatch-sha256', required=True)
    action.add_argument('--outcome-sha256')
    action.set_defaults(handler=reconcile_ticket)
    action = actions.add_parser('prepare-ticket')
    action.add_argument('slug')
    action.add_argument('ticket')
    action.add_argument('--repository')
    action.add_argument('--allow-pi', action='store_true')
    for field in ('writer', 'orchestrator', 'branch', 'base', 'manifest', 'body'):
        action.add_argument('--' + field, required=True)
    action.set_defaults(handler=prepare_ticket)
    action = actions.add_parser('prepare-replacement')
    action.add_argument('ticket')
    for field in ('reconciliation', 'manifest', 'orchestrator', 'body'):
        action.add_argument('--' + field, required=True)
    action.set_defaults(handler=_prepare_replacement)
    for name in ('inspect-ticket', 'reserve-ticket'):
        action = actions.add_parser(name)
        action.add_argument('factory_run')
        action.add_argument('run')
        action.add_argument('ticket')
        action.add_argument('--attempt', type=_attempt, required=True)
        action.add_argument('--worktree')
        if name == 'reserve-ticket':
            action.add_argument('--digest', required=True)
            action.set_defaults(handler=reserve_ticket, launch=True)
        else:
            action.add_argument('--launch', action='store_true')
            action.set_defaults(handler=inspect_ticket)
