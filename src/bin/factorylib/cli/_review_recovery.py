"""Resolve contextual routing from the assignment ledger and the retained native series."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from . import _reconcile
from . import _runtime
from . import dispatch as launches, execution
from . import handoff
from ._durable import _read
from .._layout import layout
from ..delivery.gate import (
    check_contextual_dispatch, check_continuation, check_fresh_session, check_fresh_writer, check_launch,
    check_restart, check_restart_approval, check_retry_model, check_review_token, check_settlement, check_successor,
    contextual_route, expected_reservation, fingerprint, first_route, impossible_contextual,
    ledger_facts, owner_approved, parse_contextual_record, series_decision, unstarted, valid_host,
)
from ..core import Failure
from ..delivery.assignment import lane_seat, never_launched_settlement, read_dispatch
from ..delivery.ticket import read_brief
from .hold import holds_at
from .retry import dispatch_slot, project as retry_state, reserved_model
from .round import locked


_INVALID = (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _original(path):
    raw = _read(path)
    data = parse_contextual_record(raw, object_pairs_hook=handoff._unique_object)
    if not isinstance(data, dict):
        raise Failure('review_held', f'Invalid contextual review record: {path}')
    return data, _sha(raw)


def _assignment(fields, item, series):
    return expected_reservation(fields, item, series, lambda audit: _sha(_read(Path(audit))))


def _host(path, digest, name):
    host, sha = _original(Path(str(path) + '.host.json'))
    match = _runtime._PANE.fullmatch(host['pane'])
    if not valid_host(host, match, name, digest) or os.path.lexists(str(path) + '.not-submitted.json'):
        raise Failure('review_held', 'Conflicting contextual host acknowledgment')
    refs = {'id': host['session']}
    if 'sessionFile' in host:
        file = Path(host['sessionFile'])
        if not file.is_absolute() or str(file.resolve()) != host['sessionFile']:
            raise Failure('review_held', 'Noncanonical contextual session file')
        refs['path'] = str(file)
    if 'harness' in host:
        # A contextual host on another harness than OMP names it (ADR-027).
        refs['harness'] = host['harness']
        if _runtime.harness(refs) is None:
            raise Failure('review_held', 'Unknown contextual host harness')
    return host, sha, refs


def _route(dispatch, claim, cwd, host, refs, starting):
    _, pane, pin = _runtime.host(None, dispatch, claim, cwd)
    if not pin:
        return None
    if (starting and pane != host['pane'] or any(k in refs and refs[k] != v for k, v in pin.items())
            or _runtime.harness(refs) != _runtime.harness(pin)
            or 'id' not in pin and not _runtime._matches(_runtime.qualified(pin, 'path'),
                                                         {'id': host['session'], 'harness': _runtime.harness(pin)})):
        raise Failure('review_held', 'Launch session conflicts with the acknowledged contextual host')
    refs.update(pin)
    return pane


def observations(opened, view, history, *, approvals=None):
    """Project each retained host's latest verified route onto all of its closed assignments."""
    groups = []
    try:
        entries = ((path, fields, item) for path, fields, item, _ in history)
        series_facts(opened, history[-1][1], entries, groups=groups, approvals=approvals)
        if not groups:
            return
        workers = {worker['dispatch']: worker for _, _, _, worker in history}
        for group in groups:
            refs = group['refs']
            status, pane = _runtime.locate(view, group['route'], refs, opened['worktree'])
            instance = _runtime.process(group['instance'])
            for dispatch in group['dispatches']:
                workers[dispatch].update(runtime=status, pane=pane, session=refs, instance=instance)
    except (Failure, *_INVALID) as exc:
        for _, _, _, worker in history:
            worker.update(state='unknown', publication='invalid', reason=f'Reconcile contextual host evidence: {exc}',
                          action='inspect_ambiguous_publication')


def _assignments(opened, brief, target):
    root = Path(opened['delivery_root'])
    candidate = None
    for link in brief['rounds']:
        fields = handoff.writer_ledger(link, root, opened['record'])
        if (fields['gate'], fields['scope']) != (target['gate'], target['scope']):
            continue
        for item in fields['assignments']:
            if item['role'] != 'contextual-a':
                continue
            if (fields['round'], item['attempt']) > (target['round'], target['attempt']):
                raise Failure('review_held', 'A later contextual assignment exists')
            if item['dispatch'] == target['dispatch']:
                candidate = link, fields, item
                continue
            state = launches.launch_status(item)
            if state == 'settled' and launches.never_launched(item):
                continue
            if state in ('not_started', 'unclaimed') and not os.path.lexists(item['outcome']):
                if os.path.lexists(item['dispatch'] + '.launch.host.json'):
                    raise Failure('review_held', 'Reconcile the historical reviewer host without a launch claim')
                continue
            yield link, fields, item
    if target['dispatch'] is None:
        return  # Routing the next assignment: there is no registered dispatch yet.
    if not candidate:
        raise Failure('review_held', 'Contextual assignment is not registered in this delivery')
    # Registration order does not grant an earlier attempt authority over a later one.
    yield candidate


def _without_reservation(item, *, historical=False, offline=False):
    dispatch = item['dispatch']
    claim = Path(dispatch + '.launch.json')
    host = os.path.lexists(dispatch + '.launch.host.json')
    if not os.path.lexists(claim):
        return not host and (historical or offline)
    if not host:
        info = execution.inspect(dispatch)
        # Interrupted before native reservation. Revocation and settlement must both verify.
        if unstarted(info) and launches.launch_status(item) == 'settled':
            return True
        offline = offline and info['state'] == 'legacy' and launches.launch_status(item) == 'accepted'
    return (historical or offline and not host) and 'review_token' not in _original(claim)[0]


def series_facts(opened, target, entries, *, active=False, groups=None, approvals=None):
    """The series as the ledger and its retained originals record it, before any runtime observation.

    Walk the ledger, not paths supplied by a reservation. A missing link cannot start a new series. Returns
    None when the target starts the series (or when projecting groups), else the walk's state: the last
    closed assignment (previous), its writers (names), accepted verdicts, the host and route of the
    current session chain, its start and whether it was invalidated, and the last assignment's round and id.
    """
    root = Path(opened['delivery_root'])
    series = fingerprint(target['run'], target['ticket'], target['gate'], target['scope'])
    directory = root / 'review-control' / series
    if directory.resolve() != directory:
        raise Failure('review_held', 'Noncanonical contextual review directory')
    if groups is not None and not directory.exists():
        for _, _, item in entries:
            if not _without_reservation(item, historical=True):
                raise Failure('review_held', 'Missing native series for a verified contextual launch')
        return  # No native series: retain the original historical launch observations.
    path = directory / 'start.json'
    initial = _original(path) if os.path.lexists(path) else None
    previous = host = host_digest = route = refs = start = ordinal = prior_key = None
    names, sessions, accepted = set(), set(), set()
    for link, fields, item in entries:
        dispatch = item['dispatch']
        current = groups is None and dispatch == target['dispatch']
        key = f"{item['assignment']}.{item['attempt']}"
        settled = directory / (key + '.settled.json')
        following = directory / (key + '.next.json')
        if current:
            if os.path.lexists(settled) or os.path.lexists(following):
                raise Failure('review_held', 'Contextual assignment is settled or superseded')
            if not active:
                if (os.path.lexists(path) or previous is None and directory.exists() and any(directory.iterdir())
                        or os.path.lexists(str(path) + '.host.json') or os.path.lexists(str(path) + '.invalidated')
                        or os.path.lexists(str(path) + '.not-submitted.json')):
                    raise Failure('review_held', 'Reconcile the existing contextual reservation before launch')
                if not previous:
                    return None
                break
        native = initial if not previous else (_original(path) if os.path.lexists(path) else None)
        if not native or native[0]['dispatch'] != dispatch:
            if not current and _without_reservation(item, offline=not previous and not opened['factory_run']):
                continue
            raise Failure('review_held', 'Reconcile the missing or conflicting native reservation and original launch')
        assignment, reservation = native
        expected = _assignment(fields, item, series)
        claim_data, claim = _original(Path(dispatch + '.launch.json'))
        if claim != launches._claim(item):
            raise Failure('review_held', 'Contextual launch claim changed')
        if 'review_token' in claim_data:
            check_review_token(claim_data['review_token'])
            expected['review_token'] = claim_data['review_token']
            if previous and 'host_digest' in previous:
                expected['preceding_host_digest'] = previous['host_digest']
                if 'settlement_digest' in previous:
                    expected['preceding_settlement_digest'] = previous['settlement_digest']
        if previous:
            check_successor(fields, item, ordinal, prior_key, prior_binding)
            expected.update(preceding_assignment_id=prior_key[0], preceding_attempt=str(prior_key[1]),
                            preceding_reservation_digest=previous['preceding_reservation_digest'])
            if 'retirement_digest' in previous:
                if 'restart_reason' not in assignment:
                    raise Failure('review_held', 'An unpublished retirement requires a new reviewer')
                expected['preceding_retirement_digest'] = previous['retirement_digest']
            else:
                expected['preceding_verdict_digest'] = previous['preceding_verdict_digest']
        restarting = 'restart_reason' in assignment
        if restarting:
            check_restart(assignment, previous)
            expected.update(restart_from=previous['restart_from'], restart_reason=assignment['restart_reason'])
            if assignment['restart_reason'] == 'owner_approved':
                approval = assignment['restart_approval_digest']
                check_restart_approval(approval)
                expected['restart_approval_digest'] = approval
                # Preserve old audit links. A JSON file is never authority for a new restart.
                if 'restart_approval' in assignment:
                    audit = Path(assignment['restart_approval'])
                    if not audit.is_relative_to(root) or _sha(_read(audit)) != approval:
                        raise Failure('review_held', 'Historical restart evidence changed')
                    expected['restart_approval'] = str(audit)
                elif approvals is not None and 'review_token' in claim_data:
                    from ._review_approval import approved
                    decision = dict(previous, dispatch_digest=expected['dispatch_digest'], audit_digest=expected['audit_digest'])
                    if approved(opened, dispatch, decision) == approval:
                        # The decision binds the host and its chain, not just its last turn.
                        approvals.update(accepted)
        if not previous or restarting:
            check_fresh_writer(item['writer'], names)
            names.add(item['writer'])
            accepted.clear()
            start = path
            if not current and not os.path.lexists(str(path) + '.host.json'):
                if (not unstarted(execution.inspect(dispatch)) or os.path.lexists(dispatch + '.launch.host.json')
                        or os.path.lexists(str(path) + '.invalidated') or os.path.lexists(str(path) + '.not-submitted.json')
                        or os.path.lexists(settled)):
                    raise Failure('review_held', 'Reconcile missing or conflicting contextual startup evidence')
                # The reservation consumed its slot, but there is no session to project or resume.
                host = None
            else:
                host, host_digest, refs = _host(path, reservation, item['writer'])
                check_fresh_session(host['session'], sessions)
                sessions.add(host['session'])
                route = host['pane']
                if groups is not None:
                    groups.append(dict(instance=host['instance'], refs=refs, dispatches=[]))
        else:
            check_continuation(item, host, fields, ordinal, prior_key)
        expected['host_start'] = str(start)
        if assignment != expected:
            raise Failure('review_held', 'Contextual reservation differs from the registered assignment or predecessor')
        if host is not None:
            route = _route(dispatch, claim, opened['worktree'], host, refs, path == start) or route
            if groups is not None:
                groups[-1]['route'] = route
                groups[-1]['dispatches'].append(dispatch)
        if current:
            break
        execution.require_closed(dispatch)
        if not handoff.retained_inputs(fields, root):
            raise Failure('review_held', 'Missing original contextual binding')
        previous = dict(restart_from=str(path), preceding_reservation_digest=reservation,
                        predecessor_name=item['writer'], previous_dispatch=dispatch, host_start=str(start))
        if host is None:
            previous['unstarted'] = True
        else:
            previous.update(host_digest=host_digest, session=host['session'])
        publication = launches.launch_status(item)
        if publication == 'accepted':
            # The continuity projection has already validated each original.
            verdict = item['outcome_sha256']
            if groups is None:
                handoff._validate(link, item['assignment'], item['attempt'], opened['worktree'])
            previous['preceding_verdict_digest'] = verdict
            accepted.add(dispatch)
        elif (publication == 'settled' and execution.state(dispatch) == 'retired'
              and not os.path.lexists(item['outcome']) and not os.path.lexists(item['outcome'] + '.receipt.json')):
            # A terminal execution and its independently validated dispatch settlement
            # close this assignment without manufacturing a verdict or an agent turn.
            previous['retirement_digest'] = _sha(_read(Path(dispatch + '.settled.md')))
            verdict = None
        else:
            raise Failure('review_held', 'Accept the verdict or reconcile the unpublished contextual assignment')
        if verdict or os.path.lexists(settled):
            receipt, previous['settlement_digest'] = _original(settled)
            check_settlement(receipt, host, assignment, verdict, reservation, host_digest)
        ordinal = fields['round'], item['attempt']
        prior_key = item['assignment'], item['attempt']
        prior_binding = fields['binding']
        path = following
    if groups is not None or target['dispatch'] is None and previous is None:
        return None
    return dict(previous=previous, names=names, accepted=accepted, host=host, route=route, refs=refs, start=start,
                invalid=start is not None and os.path.lexists(str(start) + '.invalidated'),
                round=ordinal and ordinal[0], assignment=prior_key and prior_key[0])


def _facts(facts):
    """The ledger facts GateRound decides admissibility from (ADR-019)."""
    if facts is None:
        return None
    return ledger_facts(facts['previous'], names=facts['names'], round_number=facts['round'],
                        assignment=facts['assignment'])


def _decide(opened, target, facts):
    """The runtime part: observe the original host and decide the route for the target (or the next) dispatch."""
    if facts is None:
        return first_route() if target['dispatch'] is None else None
    previous, host, refs, start = facts['previous'], facts['host'], facts['refs'], facts['start']
    if previous is not None and target['dispatch'] is not None and not target.get('active'):
        held = impossible_contextual(_facts(facts), target)
        if held:
            # No runtime observation could admit it: settle it instead of reconciling a host.
            return dict(previous, action='hold', **held)
    if host is None:
        status, pane, refs, instance = 'unknown', None, None, None
    else:
        status, pane = _runtime.locate(_runtime.snapshot(), facts['route'], refs, opened['worktree'])
        instance = _runtime.process(host['instance'])
    invalid = facts['invalid']
    if target.get('active'):
        if (invalid or instance != 'live' or status not in (*_runtime.SETTLED, 'working')
                or execution.state(target['dispatch']) != 'active'):
            raise Failure('review_held', 'Expected the original active contextual session')
        return facts['accepted']
    previous['pane'] = pane
    writer = previous['previous_dispatch']
    row = dict(dispatch=writer, execution_state=execution.state(writer), runtime=status, session=refs, instance=instance)
    authority = _reconcile._classifications(opened, [row], {})[writer]
    route = contextual_route(previous, authority, 'settled' if status in _runtime.SETTLED else status, instance)
    return series_decision(route, previous, refs, target, names=facts['names'], round_number=facts['round'],
                           assignment=facts['assignment'], invalid=invalid)


def _series(opened, target, entries, *, active=False, approvals=None):
    facts = series_facts(opened, target, entries, active=active, approvals=approvals)
    return _decide(opened, dict(target, active=active), facts)


def next_route(opened, brief, fields):
    """The route for the next contextual assignment in this round's series, before any dispatch for it exists.

    The same walk and the same GateRound rules decide it as review resolve applies to a prepared dispatch.
    """
    target = dict(run=opened['run'], ticket=opened['ticket'], gate=fields['gate'], scope=fields['scope'],
                  round=fields['round'], attempt=float('inf'), dispatch=None)
    try:
        return _series(opened, target, _assignments(opened, brief, target))
    except (Failure, *_INVALID) as exc:
        return dict(action='hold', reason=f'Reconcile the contextual series before preparing: {exc}')


def require_active(opened, dispatch, *, approvals=None):
    """The caller has already fenced the active execution and verified its current packet."""
    try:
        target, _, _ = launches._registered(SimpleNamespace(root=opened['worktree'], dispatch=dispatch))
        brief, _ = read_brief(Path(opened['ticket_run']))
        return _series(opened, target, _assignments(opened, brief, target), active=True, approvals=approvals)
    except _INVALID as exc:
        raise Failure('review_held', f'Cannot verify active contextual assignment: {exc}') from exc


def _resolve(opened, dispatch, check_approval):
    target, paths, pin = launches._registered(SimpleNamespace(root=opened['worktree'], dispatch=dispatch))
    check_contextual_dispatch(target, pin['record'] == opened['record'])
    root = Path(opened['delivery_root'])
    if any(row['state'] == 'unknown' for row in holds_at(root)):
        raise Failure('review_held', 'Reconcile unresolved external effects before review')
    ledger, _, _, _ = handoff._round(paths['round'], opened['worktree'])
    brief, _, _ = launches._active_brief(opened, ledger, paths['round'], target['role'], target['writer'], target['prerequisite'])
    from ._review_status import admit_review
    admit_review(opened, brief, ledger)
    if opened['factory_run']:
        from ._ticket_inspection import active_ticket
        from ._ticket_ownership import ownership
        active_ticket(opened, ownership(opened, brief)[-1])
    item, = (row for row in ledger['assignments'] if row['dispatch'] == dispatch)
    if (launches._claim(item) or launches.launch_status(item) not in ('unclaimed', 'not_started')
            or os.path.lexists(item['outcome']) or os.path.lexists(dispatch + '.launch.host.json')):
        raise Failure('review_held', 'Reconcile the existing launch or publication; do not submit again')
    continuing = continues(opened, brief, target)
    with dispatch_slot(root, target['prerequisite'], target['assignment'], target['attempt'], dispatch,
                       lane_seat(target['gate'], target['role']), preparing=False, continuation=continuing) as model:
        if not continuing:
            # A continuation that names a model is held by the series with its cause (model_mismatch).
            check_retry_model(model, target)
    packet = launches._review_packet(paths, root)
    decision = _series(opened, target, _assignments(opened, brief, target))
    if not decision:
        decision = first_route()
    decision.update(name=target['writer'], dispatch_digest=item['sha256'], audit_digest=packet['audit_sha256'])
    if decision['action'] == 'request_decision' and check_approval:
        from ._review_approval import approved
        receipt = approved(opened, dispatch, decision)
        if receipt:
            owner_approved(decision, receipt)
    decision['token'] = _sha(json.dumps(decision, sort_keys=True, separators=(',', ':')).encode())
    return decision


def _settlement(opened, dispatch):
    """Whether a held dispatch may be settled as never launched, and what was observed (ADR-019).

    Observed from its originals, never from the runtime: a launch claim or host is ambiguous, so never eligible.
    """
    try:
        _, paths, _ = launches._registered(SimpleNamespace(root=opened['worktree'], dispatch=dispatch))
        ledger, _, _, _ = handoff._round(paths['round'], opened['worktree'])
        item, = (row for row in ledger['assignments'] if row['dispatch'] == dispatch)
        outcome = item['outcome']
        observed = dict(claim=os.path.lexists(dispatch + '.launch.json'),
                        host=os.path.lexists(dispatch + '.launch.host.json'), launch_state=item.get('launch_state'),
                        outcome=os.path.lexists(outcome), receipt=os.path.lexists(outcome + '.receipt.json'),
                        settled=os.path.lexists(dispatch + '.settled.md'), execution=execution.state(dispatch))
    except (Failure, *_INVALID) as exc:
        return dict(eligible=False, observed=dict(error=str(exc)))
    return never_launched_settlement(observed)


def resolve(opened, dispatch, *, check_approval=True):
    try:
        decision = _resolve(opened, dispatch, check_approval)
    except Failure as exc:
        if exc.code != 'dispute_bound':
            decision = dict(action='hold', reason=f'Reconcile the original contextual assignment before retrying: {exc}')
        else:
            # ADR-017: the owner adjudicates a repeated dispute; no reviewer may start on it.
            decision = dict(action='hold', cause='dispute_bound', required_action='adjudicate', reason=str(exc))
    except _INVALID as exc:
        decision = dict(action='hold', reason=f'Reconcile the original contextual assignment before retrying: {exc}')
    if decision['action'] == 'hold':
        # Outside the token: settlement explains the dispatch, it does not change the route.
        decision['settlement'] = _settlement(opened, dispatch)
    return decision


def continues(opened, brief, target):
    """Whether a contextual dispatch of target['writer'] continues a session of its series (ADR-035).

    A writer is fresh only once in a series (check_fresh_writer), so a dispatch continues a session exactly when
    its writer already wrote a started assignment of the series before it. The ledger alone decides it, the same
    way at preparation, launch, submission and resume. A continuation never takes a retry model.
    """
    try:
        for _, _, item in _assignments(opened, brief, target):
            if item['dispatch'] == target['dispatch']:
                break
            if item['writer'] == target['writer']:
                return True
    except _INVALID as exc:
        raise Failure('review_held', f'Reconcile the contextual series: {exc}') from exc
    return False


def admit_preparation(opened, brief, fields, args):
    """Refuse at `dispatch prepare` a contextual dispatch that no route could admit (ADR-019).

    The same ledger walk as review resolve, without the runtime: an unreconciled series, or a dispatch
    GateRound finds impossible under every route. Other lanes, and a fresh writer, pass unchanged.
    Returns whether the dispatch continues a session of its series (see continues).
    """
    if args.role != 'contextual-a':
        return False
    target = dict(run=opened['run'], ticket=opened['ticket'], gate=fields['gate'], scope=fields['scope'],
                  round=fields['round'], attempt=float('inf'), dispatch=None, writer=args.writer)
    try:
        facts = series_facts(opened, target, _assignments(opened, brief, target))
    except (Failure, *_INVALID) as exc:
        raise Failure('review_held', f'Reconcile the contextual series before preparing: {exc}') from exc
    if facts is None:
        return False
    continuing = continues(opened, brief, target)
    # The model this dispatch would run: a retry model reaches only the seat it was reserved for (ADR-034), and only
    # a new session (ADR-035).
    model = None if continuing else reserved_model(retry_state(Path(opened['delivery_root']), args.prerequisite),
                                                   lane_seat(fields['gate'], args.role))
    held = impossible_contextual(_facts(facts), dict(writer=args.writer, round=fields['round'],
                                                     assignment=args.assignment, model=model))
    if held:
        raise Failure(held['cause'], f"{held['reason']} (required action: {held['required_action']})")
    return continuing


def require_launch(opened, dispatch):
    decision = resolve(opened, dispatch)
    check_launch(decision)
    return decision


def inspect(args):
    path = Path(args.dispatch).absolute()
    fields, _ = read_dispatch(path, raw=_read(path))
    opened = layout('open', fields.get('record'), '--worktree', args.root)
    with locked(Path(opened['delivery_root'])):
        return resolve(opened, str(path))
