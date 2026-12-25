"""A reset is a new budget, not permission to rewrite or replace a delivery."""

import hashlib
from html import escape
import json
from pathlib import Path
import secrets
from types import SimpleNamespace

from . import _approval, _delegations, _durable, _permissions, journal
from . import _progress, _reconcile, objective, retry
from . import _runtime
from .._layout import layout
from .._records import render
from .artifact import _read_body
from ..core import Failure, component
from ..delivery.assignment import read_dispatch
from ..delivery.retry import (
    applied_reset, check_request_digest, check_request_key, check_reset_event, check_reset_fresh,
    check_reset_handoff, check_reset_scope, lane_subject, parse_retry_request, reset_event, reset_lane,
    reset_pin, reset_subject, reset_target, reset_text,
)
from ..delivery.ticket import read_brief, require_resumable_status
from ..planning import read_note, with_delegate, within
from .round import locked
from .schedule import _ownership


_APPROVE = 'Approve one round with the same scope and gates'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def _form(data, key):
    offered = data.get('delegate')
    form = (f'<form><p>Retry request {key}</p><p>{data["ticket"]} / {data["prerequisite"]} / {data["step"]} '
            f'— run {data["run"]}, attempt {data["ticket_attempt"]}. Historical stalls: {data["stalls"]}.</p>'
            f'<p>Reason: {escape(data["reason"])}</p><p>Recovery plan: {escape(data["plan"])}</p>'
            f'{_lane(data)}<p>Renew ordinary attempts, one strategy and one model escalation within policy. '
            'Keep history, completed work and all existing restrictions. No publication or external authority.</p>'
            f'<fieldset><legend>Start retry round {data["round"]}?</legend>'
            '<label><input type="radio" name="retry_reset" value="deny" checked>Keep blocked</label>'
            f'<label><input type="radio" name="retry_reset" value="approve">{_APPROVE}</label></fieldset></form>')
    return with_delegate(form, offered, field='retry_reset', label=_APPROVE)


def _lane(data):
    """What the form says of a review lane it renews (#185): the review, and a capability slot that stays unreachable."""
    if 'lane' not in data:
        return ''
    text = f"<p>Review lane {escape(data['step'])}, on its current review round and binding.</p>"
    if data.get('capability') == 'unreachable':
        text += ('<p>Its capability slot cannot reach the continuing original reviewer: the renewed round has no model '
                 'escalation it can spend on it.</p>')
    return text


def _request(directory, key):
    check_request_key(key)
    raw = _durable._read(directory / 'retry-requests' / f'{key}.json', private=True)
    check_request_digest(_digest(raw), key)
    return parse_retry_request(raw)


def verify_event(directory, event, records):
    data = _request(directory.parents[1], event.get('request'))
    check_reset_event(event, data, _digest(_encode(records)), str(directory.parents[1]))


def _state(opened, owner, entry, key, snapshot):
    check_reset_handoff(entry)
    planning = Path(opened['planning_root'])
    scope = SimpleNamespace(root=planning, run=opened['run'], ticket=opened['ticket'],
                            factory_run=opened['factory_run'], attempt=entry['attempt'], worktree=opened['worktree'])
    handoff = entry['handoff']
    journal._handoff(scope, entry, opened, handoff['outcome_sha256'])
    try:
        _reconcile.require(opened, entry, snapshot)
    except (Failure, OSError) as exc:
        raise Failure('reset_held', str(exc)) from exc
    brief, _ = read_brief(Path(opened['ticket_run']))
    _require_resumable(opened, brief)
    objectives = objective.project(opened, brief)
    lanes = retry.lanes(opened, key)
    if any(o['prerequisite'] == key for o in objectives):
        target = reset_target(objectives, key, lanes)
        state, subject = target['retry'], reset_subject(key, target)
        last = target['attempts'][-1]
        dispatch, _ = read_dispatch(Path(last['dispatch']))
        _progress.baseline(Path(opened['worktree']), dispatch, dispatch.get('progress_baseline', {}).get('writes', []))
        product = dispatch['progress_baseline']
    else:
        # #185: a review lane its decision's review stops on for the owner. A reviewer writes no product: the reset binds
        # the review it renews instead.
        from ._review_status import reviews
        status = reset_lane(reviews(opened, brief), key, lanes)
        state = retry.project(Path(opened['delivery_root']), key)
        subject = lane_subject(key, status, state)
        product = subject['review']
    holds = Path(opened['delivery_root']) / 'holds'
    events = [_digest(_durable._read(path)) for path in sorted(holds.glob('event-*.md'))]
    return dict(run=opened['run'], ticket=opened['ticket'], ticket_attempt=entry['attempt'],
                blocked_outcome_sha256=handoff['outcome_sha256'], pin=_digest(_encode(entry)),
                delivery_root=opened['delivery_root'], **subject,
                ledger=_digest(_encode(state['records'])), holds=_digest(_encode(events)),
                product=_digest(_encode(product)), session=str(_approval.session(snapshot, owner, planning)))


def _require_resumable(opened, brief):
    """A reset renews a budget only for a ticket that can resume: its planning status pairs with the handoff."""
    from ._blocked import inputs_only
    from .artifact import current_report
    planning = brief.get('planning')
    path = Path(planning['path']) if planning else None
    if path is None or path.is_symlink() or not path.is_file():
        raise Failure('reset_held', 'Expected the regular pinned planning ticket')
    raw = path.read_bytes()
    try:
        require_resumable_status(read_note(path, raw=raw)[0].get('status'), None, current_report(opened, brief),
                                 _digest(raw), inputs_only(brief))
    except Failure as exc:
        raise Failure('reset_held', f'Reconcile the planning ticket before a reset: {exc}') from exc


def _text(path):
    return reset_text(_read_body(path))


def reset(args):
    key = component(args.prerequisite)
    with _ownership(args.root) as (owner, _, _):
        opened = layout('open', str(args.record))
        check_reset_scope(opened, owner, str(args.root))
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root):
            if args.request:
                event = applied_reset(retry.project(root, key)['records'], args.request)
                if event is not None:
                    return event
            history = journal._open(Path(owner['factory_run']), owner)[2].get(opened['ticket'])
            state = _state(opened, owner, reset_pin(history), key, _runtime.snapshot())
            if not args.request:
                folder = _durable._private(root / 'retry-requests', True)
                state.update(reason=_text(args.reason), plan=_text(args.recovery_plan), nonce=secrets.token_hex(16),
                             offset=Path(state['session']).stat().st_size)
                offered, alone = _delegations.offering(opened['planning_root'], lambda: _permissions.delivery_project(opened), lambda: (['budgets'], ''))
                state.update(offered)
                raw = _encode(state)
                request = _digest(raw)
                _durable._publish(folder / f'{request}.json', raw)
                return dict(request=request, form=_form(state, request), **alone)
            request = _request(root, args.request)
            check_reset_fresh(request, state)
            offered, directory = request.get('delegate'), root / 'retries' / key
            with _delegations.fenced(opened['planning_root'], lambda: _permissions.delivery_project(opened), offered) as standing:
                approval = _approval.verify(Path(state['session']), _form(request, args.request), request['offset'],
                                            field='retry_reset', label=_APPROVE, offered=offered, standing=standing)
                title = f'Retry round approved by {within(approval)}' if approval.get('delegate') else 'Owner-approved retry round'
                with retry._lock(directory, create=True):
                    records = retry._records(directory, key)
                    event = reset_event(state, len(records) + 1, args.request, approval)
                    verify_event(directory, event, records)
                    retry._state([*records, event])
                    _durable._publish(directory / f'record-{event["sequence"]:06}.md', render(event, f'# {title}\n').encode())
            return event


def show(args):
    with _ownership(args.root) as (owner, _, _):
        record = Path(owner['factory_run']).parent / component(args.ticket) / 'delivery.json'
        root = Path(layout('open', str(record))['delivery_root'])
        data = _request(root, args.request)
        return dict(form=_form(data, args.request))


def register(actions):
    for verb in ('reset-request', 'reset-apply'):
        action = actions.add_parser(verb)
        action.add_argument('record', type=Path)
        action.add_argument('prerequisite')
        if verb == 'reset-request':
            action.add_argument('--reason', type=Path, required=True)
            action.add_argument('--recovery-plan', type=Path, required=True)
            action.set_defaults(request=None)
        else:
            action.add_argument('--request', required=True)
        action.set_defaults(handler=reset)
    action = actions.add_parser('reset-form')
    action.add_argument('ticket')
    action.add_argument('--request', required=True)
    action.set_defaults(handler=show)
