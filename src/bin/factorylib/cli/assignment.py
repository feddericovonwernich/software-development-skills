"""Reconcile pinned worker rounds and factory ticket handoffs."""

from contextlib import nullcontext
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from . import _baseline, _confirmations, _permissions, _restart, execution
from .._layout import layout
from ..core import Failure, component, result
from ..delivery.assignment import factory_writer, owner_name, require_accepted_digest
from ..delivery.gate import read_round
from ..delivery.ticket import (
    blocked_reconciliation, kept_start, read_ticket_dispatch, require_distinct_replacement, require_reconciled_ticket, ticket_claim,
)
from ..planning import field, read_note, section
from .handoff import validate_one
from .run import resume_check
from ._intake_pin import other_intake
from ._ticket_dispatches import _attempt, _dispatches, _factory_paths, _launch, replacement_provenance
from ._ticket_reconciliation import reconcile_ticket
from ._ticket_inspection import _inspect_ticket, inspect_ticket
from ._ticket_submission import _handoff_body, _submit_ticket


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
                require_accepted_digest(expected, digest)
                record_item.update(status='validated_outcome', held=False,
                                   accepted=expected is not None, outcome_status=metadata.get('status', metadata.get('Status')))
            except (Failure, OSError) as exc:
                record_item.update(status='invalid_outcome', held=True, error=str(exc))
        assignments.append(record_item)
    return result({'round': str(path), 'assignments': assignments},
                  judgment_required=('Inspect live worker state before treating a launch claim as inactive; validate authorship and outcome meaning.',),
                  violations=violations)


def prepare_ticket(args):
    """Publish the first assignment from the selected, validated planning ticket."""
    from . import schedule
    from . import ticket
    from .artifact import _read_body
    from .._records import render
    from .round import publish_or_recover

    factory_run = str(schedule.require_owner(args.root))
    run = component(os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
    paths = layout('factory', run, args.ticket, factory_run)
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
    from ._session_names import names_dependencies, published_intake, published_ticket
    # An interrupted preparation, perhaps by an earlier release, is published again under the names it recorded.
    # Otherwise the factory names the owner and writes as the project's coordinator (ADR-044).
    names = published_ticket(Path(paths['dispatch']))
    if not names:
        owner = owner_name(args.ticket, 1)
        names = dict(orchestrator=owner, assignment=owner, writer=factory_writer(args.ticket))
    fields = dict(run=run, ticket=args.ticket, attempt=1, **names, factory_run=factory_run,
                  record=paths['record'], outcome=paths['outcome'], repository=args.repository or str(args.root),
                  branch=args.branch, base=args.base)
    if names_dependencies(Path(paths['dispatch'])):
        fields['dependencies'] = schedule.dependencies(args.root, args.manifest, args.ticket, args.slug)
        # Its text is pinned when the delivery starts, so that a correction until then strands nothing (ADR-046).
        fields['intake'] = published_intake(Path(paths['dispatch'])) or dict(id=_confirmations.source(args.root, args.slug, args.ticket)['id'])
    from .recovery import require_access
    recovery = require_access(args.root, args.ticket, run)
    restarted = _restart.standing(args.root, args.ticket)
    started, doubts = _baseline.first_attempt(args, fields, Path(paths['dispatch']), recovery, restarted)
    fields.update(started)
    if 'restart' in started:
        _restart.require_recording(factory_run, run)
    if not recovery:
        _permissions.require(_permissions.answer(args.root, args.slug, 'next-ticket', ticket=args.ticket, run=run))
    else:
        _confirmations.require(_confirmations.answer(args.root, args.slug, _confirmations.source(args.root, args.slug, args.ticket)))
        fields['recovery'] = recovery.get('adoption', recovery['digest'])
        body += (f"\n\nSuccessor to orphan `{recovery['source']['run']}`. Candidate only: "
                 f"`{recovery['archive']}/candidate` (read-only, snapshot `{recovery['snapshot']}`). "
                 "Reassess scope, port only appropriate work and obtain fresh evidence and independent reviews. "
                 "No prior authorization, effect clearance or verdict transfers.\n")
    inspected = inspect_ticket(SimpleNamespace(root=args.root, worktree=None, **fields), draft_fields=fields)
    if Path(paths['record']).exists() or Path(paths['dispatch'] + '.launch.json').exists() or Path(paths['outcome']).exists():
        raise Failure('launch_conflict', 'Assignment already launched or settled; reconcile the original')
    with _restart.starting(args.root, args.ticket, run, started['restart']) if 'restart' in started else nullcontext():
        inspected['sha256'] = publish_or_recover(Path(paths['dispatch']), render(fields, body))
    declared = field(section(read_note(Path(readiness['data']['path']))[1], 'Scope and ownership'), 'Dependencies')
    judgment = (f"The ticket's own Dependencies say: {declared or 'nothing'}. Confirm that the manifest names each ticket "
                'that must be merged before this one',)
    return result(inspected, judgment_required=(*readiness['judgment_required'], *selection['judgment_required'], *judgment, *doubts))


def _prepare_replacement(args):
    from . import schedule
    from .._records import render
    from .artifact import _read_json
    from .round import locked, publish_or_recover

    prior = blocked_reconciliation(_read_json(args.reconciliation))
    body = _handoff_body(args.body)

    with schedule._ownership(args.root) as (owner, _, _):
        run, factory_run = owner['run'], owner['factory_run']
        attempt = _attempt(prior['attempt'] + 1)
        paths, opened = _factory_paths(factory_run, run, args.ticket, attempt)
        require_reconciled_ticket(prior, run, args.ticket, paths['record'])
        dispatch = Path(paths['dispatch'])
        with locked(dispatch.parent), locked(Path(opened['delivery_root'])):
            from ._session_names import names_dependencies, replacement_owner
            dispatches = _dispatches(factory_run, run, args.ticket)
            # ADR-044: each attempt's owner is a new, named session; an interrupted preparation keeps its names.
            owner = replacement_owner(opened, args.ticket, attempt, dispatches)
            assignment = next((row[3] for row in dispatches if row[0] == attempt), owner)
            for path in (Path(str(dispatch) + '.launch.json'), Path(paths['outcome'])):
                if path.is_symlink() or path.exists():
                    raise Failure('launch_conflict', 'Replacement already claimed or settled; reconcile it')
            retry = dict(attempt=attempt, orchestrator=owner) if dispatch.exists() else None
            resume = (paths['record'], str(prior['attempt']), prior['dispatch_sha256'], prior['outcome_sha256'])
            selection = schedule.check(SimpleNamespace(root=args.root, manifest=args.manifest, ticket=[args.ticket],
                                                       resume_blocked=[resume], replacement=retry, reconciliation=prior))
            if not selection['ok']:
                return selection
            previous = selection['data']['resumed'][args.ticket]
            require_distinct_replacement(owner, previous, assignment, attempt,
                                         lambda: _dispatches(factory_run, run, args.ticket))
            fields = {key: previous[key] for key in ('run', 'ticket', 'factory_run', 'record', 'writer',
                                                     'repository', 'branch', 'base')}
            fields.update(kept_start(previous))
            fields.update(attempt=attempt, assignment=assignment, orchestrator=owner,
                          outcome=paths['outcome'], resume_outcome_sha256=prior['outcome_sha256'])
            from .recovery import require_access
            recovery = require_access(args.root, args.ticket, run)
            if recovery:
                fields['recovery'] = recovery.get('adoption', recovery['digest'])
            if previous.get('pi_authorized'):
                fields['pi_authorized'] = True
            if names_dependencies(dispatch):
                fields.update(replacement_provenance([row for row in dispatches if row[0] < attempt]))
                fields['dependencies'] = schedule.dependencies(args.root, args.manifest, args.ticket, None)
            inspected = _inspect_ticket(SimpleNamespace(root=args.root, **fields), draft_fields=fields)
            inspected['sha256'] = publish_or_recover(dispatch, render(fields, body))
            return result(inspected, judgment_required=selection['judgment_required'])


def reserve_ticket(args):
    """Claim a checked native launch under the same ownership lock as recovery decisions."""
    from . import schedule
    from .journal import _check_launch
    from .recovery import require_access

    ticket, fence = inspect_ticket(args), nullcontext()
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
        elif 'base_revision' in ticket:
            _baseline.require_new_branch(ticket['repository'], ticket['branch'])
        if args.attempt == 1:
            slug = _permissions.project_of(ticket)
            named = read_ticket_dispatch(Path(ticket['dispatch']))[0].get('intake')
            adopted = require_access(planning, ticket['ticket'], ticket['run'])

            def asked():
                """Whether it may start now, from the intake the dispatch names; `run init` then pins the text."""
                # The owner decided the start of an adopted ticket when they adopted it, and still confirms what it is built from.
                found = dict(answer='allowed', intake=_confirmations.source(planning, slug, ticket['ticket'])) if adopted else (
                    _permissions.pinned(ticket, 'next-ticket'))
                intake = found.get('intake')  # The very one the answer is about: the note can change between two reads.
                if named and intake and intake['id'] != named['id']:
                    other = other_intake(named['id'], intake['id'])
                    raise Failure('intake_changed', f"{other['reason']}. {other['next']}")
                if adopted:
                    _confirmations.require(_confirmations.answer(planning, slug, intake))
                return found
            asked()  # At once when the owner took it back since the preparation; a new answer lets this same dispatch go on.
            fence = _permissions.fence(planning, slug, asked)
        claim = ticket_claim(ticket, ticket['orchestrator'], args.digest)
        with fence:
            ticket.update(execution.reserve(claim, args.digest, worktree))
    return ticket


def register(parser):
    from . import _observed_check, _submission
    actions = parser.add_subparsers(required=True)
    _submission.register(actions)
    _observed_check.register(actions)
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
    for field in ('branch', 'base', 'manifest', 'body'):
        action.add_argument('--' + field, required=True)
    action.add_argument('--base-revision', help='the commit of the base that a ticket which starts over begins from; its tip if absent')
    action.set_defaults(handler=prepare_ticket)
    action = actions.add_parser('prepare-replacement')
    action.add_argument('ticket')
    for field in ('reconciliation', 'manifest', 'body'):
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
