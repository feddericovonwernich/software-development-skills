"""Resolve contextual routing from the assignment ledger and the retained native series."""
import hashlib
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace

from ..recovery import _reconcile
from ..integrations import _runtime
from ..delivery import dispatch as launches, execution
from ..handoffs import handoff
from ..delivery._durable import _read
from .._layout import layout
from ..delivery.gate import admit_contextual, contextual_route, parse_contextual_record
from ..core import Failure
from ..delivery.assignment import read_dispatch
from ..delivery.ticket import read_brief
from ..recovery.hold import holds_at
from ..recovery.retry import dispatch_slot
from ..delivery.round import locked


_INVALID = (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _fingerprint(*values):
    # records.ts hashes JSON.stringify(values), including string ordinals.
    return _sha(json.dumps(values, separators=(',', ':'), ensure_ascii=False).encode())


def _original(path):
    raw = _read(path)
    data = parse_contextual_record(raw, object_pairs_hook=handoff._unique_object)
    if not isinstance(data, dict):
        raise Failure('review_held', f'Invalid contextual review record: {path}')
    return data, _sha(raw)


def _assignment(fields, item, series):
    run, ticket, gate, binding = (fields[k] for k in ('run', 'ticket', 'gate', 'binding'))
    number = str(fields['round'])
    audit = item['dispatch'] + '.audit.json'
    return dict(run=run, ticket=ticket, gate=gate, round=number, review_scope=fields['scope'], series=series,
                review_pair_id=_fingerprint(run, ticket, gate, number, binding), review_binding_id=binding,
                name=item['writer'], assignment_id=item['assignment'], attempt=str(item['attempt']),
                dispatch=item['dispatch'], verdict=item['outcome'], dispatch_digest=item['sha256'],
                audit_manifest=audit, audit_digest=_sha(_read(Path(audit))))


def _host(path, digest, name):
    host, sha = _original(Path(str(path) + '.host.json'))
    match = _runtime._PANE.fullmatch(host['pane'])
    if (not match or match[1] != host['workspace'] or host['name'] != name or host['reservationDigest'] != digest
            or not re.fullmatch('[a-zA-Z0-9_-]{1,96}', host['session']) or not isinstance(host['instance'], dict)
            or os.path.lexists(str(path) + '.not-submitted.json')):
        raise Failure('review_held', 'Conflicting contextual host acknowledgment')
    refs = {'id': host['session']}
    if 'sessionFile' in host:
        file = Path(host['sessionFile'])
        if not file.is_absolute() or str(file.resolve()) != host['sessionFile']:
            raise Failure('review_held', 'Noncanonical contextual session file')
        refs['path'] = str(file)
    return host, sha, refs


def _route(dispatch, claim, cwd, host, refs, starting):
    _, pane, pin = _runtime.host(None, dispatch, claim, cwd)
    if not pin:
        return None
    if (starting and pane != host['pane'] or any(k in refs and refs[k] != v for k, v in pin.items())
            or 'id' not in pin and not _runtime._matches(('path', pin['path']), {'id': host['session']})):
        raise Failure('review_held', 'Launch session conflicts with the acknowledged contextual host')
    refs.update(pin)
    return pane


def _settlement(receipt, host, assignment, verdict, reservation, host_digest):
    expected = dict(host, assignment=assignment, turn=receipt['turn'], reservationDigest=reservation, hostDigest=host_digest)
    if verdict is not None:
        expected['verdictDigest'] = verdict
    if not isinstance(receipt['turn'], str) or not receipt['turn'].strip() or receipt != expected:
        raise Failure('review_held', 'Contextual settlement conflicts with the reservation, host or verdict')


def observations(opened, view, history, *, approvals=None):
    """Project each retained host's latest verified route onto all of its closed assignments."""
    groups = []
    try:
        entries = ((path, fields, item) for path, fields, item, _ in history)
        _series(opened, history[-1][1], entries, groups=groups, approvals=approvals)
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


def _unstarted(info):
    # The verified retirement event retains the activation pin if the writer ever activated.
    return (info['state'] == 'retired' and 'record_sha256' not in info
            and not info['outcome_sha256'] and not info['receipt_sha256'])


def _without_reservation(item, *, historical=False, offline=False):
    dispatch = item['dispatch']
    claim = Path(dispatch + '.launch.json')
    host = os.path.lexists(dispatch + '.launch.host.json')
    if not os.path.lexists(claim):
        return not host and (historical or offline)
    if not host:
        info = execution.inspect(dispatch)
        # Interrupted before native reservation. Revocation and settlement must both verify.
        if _unstarted(info) and launches.launch_status(item) == 'settled':
            return True
        offline = offline and info['state'] == 'legacy' and launches.launch_status(item) == 'accepted'
    return (historical or offline and not host) and 'review_token' not in _original(claim)[0]


def _series(opened, target, entries, *, active=False, groups=None, approvals=None):
    """Walk the ledger, not paths supplied by a reservation. A missing link cannot start a new series."""
    root = Path(opened['delivery_root'])
    series = _fingerprint(target['run'], target['ticket'], target['gate'], target['scope'])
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
    previous = None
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
            if not re.fullmatch('[a-f0-9]{64}', claim_data['review_token']):
                raise Failure('review_held', 'Invalid contextual launch token')
            expected['review_token'] = claim_data['review_token']
            if previous and 'host_digest' in previous:
                expected['preceding_host_digest'] = previous['host_digest']
                if 'settlement_digest' in previous:
                    expected['preceding_settlement_digest'] = previous['settlement_digest']
        if previous:
            if ((fields['round'], item['attempt']) <= ordinal or (item['assignment'], item['attempt']) == prior_key
                    or fields['round'] == ordinal[0] and fields['binding'] != prior_binding):
                raise Failure('review_held', 'Invalid contextual successor order or binding')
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
            if (not previous or assignment['restart_reason'] not in ('pane_lost', 'owner_approved', 'retired')
                    or ('retirement_digest' in previous) != (assignment['restart_reason'] == 'retired')):
                raise Failure('review_held', 'Invalid contextual restart')
            expected.update(restart_from=previous['restart_from'], restart_reason=assignment['restart_reason'])
            if assignment['restart_reason'] == 'owner_approved':
                approval = assignment['restart_approval_digest']
                if not re.fullmatch('[a-f0-9]{64}', approval):
                    raise Failure('review_held', 'Missing historical restart evidence')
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
            if item['writer'] in names:
                raise Failure('review_held', 'A contextual replacement must have a fresh writer')
            names.add(item['writer'])
            accepted.clear()
            start = path
            if not current and not os.path.lexists(str(path) + '.host.json'):
                if (not _unstarted(execution.inspect(dispatch)) or os.path.lexists(dispatch + '.launch.host.json')
                        or os.path.lexists(str(path) + '.invalidated') or os.path.lexists(str(path) + '.not-submitted.json')
                        or os.path.lexists(settled)):
                    raise Failure('review_held', 'Reconcile missing or conflicting contextual startup evidence')
                # The reservation consumed its slot, but there is no session to project or resume.
                host = None
            else:
                host, host_digest, refs = _host(path, reservation, item['writer'])
                if host['session'] in sessions:
                    raise Failure('review_held', 'A contextual replacement must use a fresh session')
                sessions.add(host['session'])
                route = host['pane']
                if groups is not None:
                    groups.append(dict(instance=host['instance'], refs=refs, dispatches=[]))
        elif item['writer'] != host['name'] or fields['round'] == ordinal[0] or item['assignment'] == prior_key[0]:
            raise Failure('review_held', 'Continuation differs from the original contextual host or round')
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
            _settlement(receipt, host, assignment, verdict, reservation, host_digest)
        ordinal = fields['round'], item['attempt']
        prior_key = item['assignment'], item['attempt']
        prior_binding = fields['binding']
        path = following
    if groups is not None:
        return
    if target['dispatch'] is None and previous is None:
        return dict(action='start', writer='fresh', reason='First contextual review in the series', used_writers=[])
    if host is None:
        status, pane, refs, instance = 'unknown', None, None, None
    else:
        status, pane = _runtime.locate(_runtime.snapshot(), route, refs, opened['worktree'])
        instance = _runtime.process(host['instance'])
    invalid = os.path.lexists(str(start) + '.invalidated')
    if active:
        if (invalid or instance != 'live' or status not in (*_runtime.SETTLED, 'working')
                or execution.state(target['dispatch']) != 'active'):
            raise Failure('review_held', 'Expected the original active contextual session')
        return accepted
    previous['pane'] = pane
    writer = previous['previous_dispatch']
    row = dict(dispatch=writer, execution_state=execution.state(writer), runtime=status, session=refs, instance=instance)
    authority = _reconcile._classifications(opened, [row], {})[writer]
    route = contextual_route(previous, authority, 'settled' if status in _runtime.SETTLED else status, instance)
    if target['dispatch'] is None:
        return dict(route, predecessor=previous['predecessor_name'], previous_round=ordinal[0], used_writers=sorted(names))
    held = admit_contextual(route, target, previous, names=names, round_number=ordinal[0], assignment=prior_key[0],
                            invalid=invalid) if route['action'] not in ('wait', 'hold') else None
    if held:
        return dict(previous, **held)
    if route['action'] == 'continue' and 'path' in refs:
        previous['session_file'] = refs['path']
    return dict(previous, **{key: value for key, value in route.items() if key not in ('writer', 'round')})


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
    if (pin['record'] != opened['record'] or target['role'] != 'contextual-a' or target['mode'] != 'full'
            or not re.fullmatch('[a-z][a-z0-9_-]{0,31}', target['writer'])):
        raise Failure('review_held', 'Expected a registered full contextual review dispatch in this delivery')
    root = Path(opened['delivery_root'])
    if any(row['state'] == 'unknown' for row in holds_at(root)):
        raise Failure('review_held', 'Reconcile unresolved external effects before review')
    ledger, _, _, _ = handoff._round(paths['round'], opened['worktree'])
    brief, _, _ = launches._active_brief(opened, ledger, paths['round'], target['role'], target['writer'], target['prerequisite'])
    if opened['factory_run']:
        from ..cli.assignment import active_ticket, ownership
        active_ticket(opened, ownership(opened, brief)[-1])
    item, = (row for row in ledger['assignments'] if row['dispatch'] == dispatch)
    if (launches._claim(item) or launches.launch_status(item) not in ('unclaimed', 'not_started')
            or os.path.lexists(item['outcome']) or os.path.lexists(dispatch + '.launch.host.json')):
        raise Failure('review_held', 'Reconcile the existing launch or publication; do not submit again')
    with dispatch_slot(root, target['prerequisite'], target['assignment'], target['attempt'], dispatch, preparing=False) as model:
        if model != target.get('model'):
            raise Failure('review_held', 'Dispatch differs from the retry model')
    packet = launches._review_packet(paths, root)
    decision = _series(opened, target, _assignments(opened, brief, target))
    if not decision:
        decision = dict(action='start', reason='First contextual review in the series')
    decision.update(name=target['writer'], dispatch_digest=item['sha256'], audit_digest=packet['audit_sha256'])
    if decision['action'] == 'request_decision' and check_approval:
        from ._review_approval import approved
        receipt = approved(opened, dispatch, decision)
        if receipt:
            decision.update(action='replace', reason='Confirmed inactivity of the historical reviewer',
                            restart_reason='owner_approved', restart_approval_digest=receipt)
    decision['token'] = _sha(json.dumps(decision, sort_keys=True, separators=(',', ':')).encode())
    return decision


def resolve(opened, dispatch, *, check_approval=True):
    try:
        return _resolve(opened, dispatch, check_approval)
    except (Failure, *_INVALID) as exc:
        return dict(action='hold', reason=f'Reconcile the original contextual assignment before retrying: {exc}')


def require_launch(opened, dispatch):
    decision = resolve(opened, dispatch)
    if decision['action'] not in ('start', 'continue', 'replace'):
        raise Failure('review_held', decision['reason'])
    return decision


def inspect(args):
    path = Path(args.dispatch).absolute()
    fields, _ = read_dispatch(path, raw=_read(path))
    opened = layout('open', fields.get('record'), '--worktree', args.root)
    with locked(Path(opened['delivery_root'])):
        return resolve(opened, str(path))
