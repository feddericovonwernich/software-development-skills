"""Reconcile pinned worker rounds and factory ticket handoffs."""

import hashlib
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

from . import execution
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import parse_launch_claim
from ..delivery.gate import read_round
from ..delivery.ticket import (
    attempt_number, blocked_reconciliation, check_dispatch_refs, launch_claim, orchestrator, ownership_step,
    read_brief, read_ticket_dispatch, read_ticket_outcome, recorded_ownership, require_active_ticket,
    require_assigned_closure, require_blocked_run, require_completed_report, require_current_scope,
    require_dispatch_identity, require_dispatch_pin, require_distinct_replacement, require_done_ticket, require_markdown,
    require_matched_blocked, require_no_answer_binding, require_orchestrator_name, require_original_owner,
    require_owner_dispatch, require_pinned_ticket_dispatch, require_preserved_refs, require_reconciled_ticket,
    require_report_fields, require_resumable_status, require_ticket_owner, ticket_dispatch_attempt,
    ticket_outcome_matches,
)
from ..planning import read_note
from .handoff import validate_one
from .run import resume_check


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


_orchestrator = orchestrator


def _dispatches(factory_run, run, ticket):
    paths, opened = _factory_paths(factory_run, run, ticket)
    directory = Path(paths['record']).parent
    found = []
    for path in directory.iterdir():
        attempt = ticket_dispatch_attempt(path.name)
        if attempt is None:
            continue
        expected, _ = _factory_paths(factory_run, run, ticket, attempt)
        if path != Path(expected['dispatch']) or path.is_symlink() or not path.is_file():
            raise Failure('dispatch_invalid', 'Ticket dispatch path is unsafe or inconsistent with layout')
        fields, _ = read_ticket_dispatch(path)
        require_dispatch_pin(fields, run, ticket, attempt)
        assignment = component(fields.get('assignment'))
        owner = orchestrator(fields)
        found.append((attempt, path, fields, assignment, owner, expected, opened))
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
        return True, launch_claim(parse_launch_claim(claim.read_text(encoding='utf-8')), expected)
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
    from . import schedule
    from . import ticket
    from .artifact import _read_body
    from .._records import render
    from .round import publish_or_recover

    factory_run = str(schedule.require_owner(args.root))
    run = component(os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
    paths = layout('factory', run, args.ticket, factory_run)
    require_orchestrator_name(args.orchestrator)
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
    from .recovery import require_access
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
    from .artifact import _read_body
    return require_markdown(_read_body(path), 'Supply a nonempty Markdown handoff without frontmatter')


def _prepare_replacement(args):
    from . import schedule
    from .._records import render
    from .artifact import _read_json
    from .round import locked, publish_or_recover

    prior = blocked_reconciliation(_read_json(args.reconciliation))
    body = _handoff_body(args.body)
    require_orchestrator_name(args.orchestrator)

    with schedule._ownership(args.root) as (owner, _, _):
        run, factory_run = owner['run'], owner['factory_run']
        attempt = _attempt(prior['attempt'] + 1)
        paths, opened = _factory_paths(factory_run, run, args.ticket, attempt)
        require_reconciled_ticket(prior, run, args.ticket, paths['record'])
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
            require_distinct_replacement(args.orchestrator, previous, assignment, attempt,
                                         lambda: _dispatches(factory_run, run, args.ticket))
            fields = {key: previous[key] for key in ('run', 'ticket', 'factory_run', 'record', 'writer',
                                                     'repository', 'branch', 'base')}
            fields.update(attempt=attempt, assignment=assignment, orchestrator=args.orchestrator,
                          outcome=paths['outcome'], resume_outcome_sha256=prior['outcome_sha256'])
            from .recovery import require_access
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
        from .journal import _check_launch
        _check_launch(ticket)
    if args.attempt > 1:
        from .ticket import planning_requirements
        opened = layout('open', ticket['record'])
        fields = draft_fields if draft_fields is not None else read_ticket_dispatch(Path(ticket['dispatch']))[0]
        planning = planning_requirements(opened)
        brief = Path(opened['ticket_run'])
        if brief.is_file():
            state, _ = read_brief(brief)
            if state.get('planning') != planning:
                raise Failure('invalid_resume', 'Planning ticket differs from the pinned brief')
            if state.get('reports') and 'resume_outcome_sha256' not in fields:
                from .artifact import current_report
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
    from . import schedule
    from .journal import _check_launch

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
        from .schedule import require_owner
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
    owner = orchestrator(fields)
    assignment = component(fields.get('assignment'))
    check_dispatch_refs(fields)
    identity = {'run': args.run, 'ticket': args.ticket, 'attempt': args.attempt,
                'factory_run': factory_run, 'record': paths['record'], 'outcome': paths['outcome']}
    require_dispatch_identity(fields, identity, paths['dispatch'])
    repository = fields.get('repository')
    common = _repository(repository)
    if args.attempt > 1:
        original, _ = read_ticket_dispatch(Path(layout('factory', args.run, args.ticket, factory_run)['dispatch']))
        require_preserved_refs(fields, original)
        opened = layout('open', paths['record'])
        worktree = opened['worktree']
        if 'answer_binding' in fields:
            from .question import validate_answer_binding
            validate_answer_binding(fields, opened)
    else:
        require_no_answer_binding(fields)
        worktree = args.worktree
    from .recovery import check_dispatch
    check_dispatch(planning, fields, launch=getattr(args, 'launch', False), worktree=worktree)
    if worktree and _repository(worktree, fields['branch']) != common:
        raise Failure('dispatch_identity', 'Delivery checkout belongs to another repository')
    return {**identity, 'dispatch': str(dispatch), 'planning_root': str(planning), 'feedback': paths['feedback'],
            'assignment': assignment, 'sha256': digest,
            'writer': fields['writer'], 'orchestrator': owner,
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
        from .journal import _check_launch
        _check_launch(ticket)
    return {'attempt': attempt, 'owner': ticket['orchestrator'], 'after_reports': after_reports,
            'dispatch': ticket['dispatch'], 'sha256': ticket['sha256']}


def ownership(opened, brief):
    """Validate retained ownership without requiring historical branches to be checked out."""
    history, standalone = recorded_ownership(brief)
    if standalone:
        return history
    attempt = boundary = 0
    for entry in history:
        attempt, boundary = ownership_step(entry, attempt, boundary, brief.get('reports', []), opened['factory_run'])
        paths = layout('factory', opened['run'], opened['ticket'], opened['factory_run'], '--attempt', attempt)
        path = Path(paths['dispatch'])
        if paths['record'] != opened['record'] or entry.get('dispatch') != str(path) or not path.is_file():
            raise Failure('dispatch_digest', 'Missing ticket ownership dispatch')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry.get('sha256'):
            raise Failure('dispatch_digest', 'Changed ticket ownership dispatch')
        fields, _ = read_ticket_dispatch(path, raw=raw)
        require_owner_dispatch(entry, fields, attempt, opened, paths['outcome'])
        if 'answer_binding' in fields:
            from .question import validate_answer_binding
            validate_answer_binding(fields, opened)
    require_original_owner(history, brief)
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


def _current_scope(opened, owner, replacement=None):
    scope = {k: opened[k] for k in ('factory_run', 'run', 'ticket')}
    attempts = _dispatches(**scope)
    directory = Path(opened['record']).parent
    require_current_scope(attempts, owner, replacement,
                          [p.name for p in directory.glob('ticket-dispatch*.md.launch.json')],
                          [p.name for p in directory.glob('outcome-*.md')])
    return scope


def active_ticket(opened, owner):
    """Check the current, unpublished ticket independently of the caller's role."""
    if not owner.get('attempt'):
        raise Failure('dispatch_identity', 'Expected the assigned ticket orchestrator')
    scope = _current_scope(opened, owner)
    ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                             worktree=opened['worktree'], attempt=owner['attempt']))
    require_active_ticket(ticket, owner, os.path.lexists(ticket['outcome']))
    return ticket


def blocked_resume(opened, outcome_sha256, *, replacement=None, allow_pi=False, reconciliation=None, expected_status=None):
    """Check the current owner before scheduling and again before transferring the pin."""
    from .ticket import validate
    if not opened['factory_run'] or not outcome_sha256:
        raise Failure('invalid_resume', 'Expected a factory pin and retained blocked outcome digest')
    root = Path(opened['planning_root'])
    checked = resume_check(SimpleNamespace(record=opened['record'], root=Path(opened['worktree'])))
    data = checked['data']
    brief, _ = read_brief(Path(opened['ticket_run']))
    owner, report = require_blocked_run(checked['ok'], data, brief)
    path = Path(data['planning']['path'])
    raw = path.read_bytes()
    meta, _ = read_note(path, raw=raw)
    require_resumable_status(meta.get('status'), expected_status, report, hashlib.sha256(raw).hexdigest(),
                             lambda: not any(read_round(Path(p))[0]['gate'] != 'inputs' for p in brief['rounds']))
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
    require_matched_blocked(matched, reconciliation, report)
    from ._blocked import validate_blocked_link
    validate_blocked_link(opened, prior, brief['reports'][-1], report)
    return prior, checked['judgment_required'] + validation['judgment_required'] + matched['judgment_required']


def _completed_report(opened, data, owner):
    from .closure import inspect_manifest

    brief, _ = read_brief(Path(opened['ticket_run']))
    report = data['report']
    links = brief.get('reports', [])
    require_completed_report(report, owner, links, data['rounds'])
    ticket = read_note(Path(data['planning']['path']))[0] if data['planning'] else {}
    require_done_ticket(ticket, links[-1])
    manifest = Path(opened['delivery_root']) / f"closure-{report['closure_sha256']}.json"
    verified = inspect_manifest(manifest, Path(opened['worktree']))
    require_assigned_closure(verified, opened['record'], links[-1])
    return links[-1]


def _submit_ticket(args):
    import os
    from ._blocked import _fields
    from .._records import publish, render
    from .round import locked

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
        require_ticket_owner(ticket, owner, env)
        expected = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'attempt', 'assignment')}
        expected.update(name=owner['owner'], dispatch_sha256=owner['sha256'], feedback=ticket['feedback'])
        if _launch(ticket['dispatch'], expected) != (True, False):
            raise Failure('launch_claim_invalid', 'Expected the original matching ticket launch claim')
        execution.guard(ticket['dispatch'])
        link = _completed_report(opened, data, owner)
        fields = _fields(ticket, data['report'].get('evidence', []))
        fields.update(status=data['report']['status'], report=str(root / link['path']), report_sha256=link['sha256'])
        require_report_fields(data['report'], fields)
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


_attempt = attempt_number


def register(parser):
    from . import _submission
    actions = parser.add_subparsers(required=True)
    _submission.register(actions)
    action = actions.add_parser('reconcile')
    action.add_argument('round_file')
    action.set_defaults(handler=reconcile_round)
    from ._blocked import block_ticket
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
