"""A reset is a new budget, not permission to rewrite or replace a delivery."""

import hashlib
from html import escape
import json
from pathlib import Path
import re
import secrets
from types import SimpleNamespace

from ..delivery import _approval, _durable, journal
from . import _progress, _reconcile, objective, retry
from ..integrations import _runtime
from .._layout import layout
from .._records import render
from ..handoffs.artifact import _read_body
from ..core import Failure, component
from ..delivery.assignment import read_dispatch
from ..delivery.retry import parse_retry_request
from ..delivery.ticket import read_brief
from ..delivery.round import locked
from ..delivery.schedule import _ownership


_APPROVE = 'Approve one round with the same scope and gates'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def _form(data, key):
    return (f'<form><p>Retry request {key}</p><p>{data["ticket"]} / {data["prerequisite"]} / {data["step"]} '
            f'— run {data["run"]}, attempt {data["ticket_attempt"]}. Historical stalls: {data["stalls"]}.</p>'
            f'<p>Reason: {escape(data["reason"])}</p><p>Recovery plan: {escape(data["plan"])}</p>'
            '<p>Renew ordinary attempts, one strategy and one model escalation within policy. '
            'Keep history, completed work and all existing restrictions. No publication or external authority.</p>'
            f'<fieldset><legend>Start retry round {data["round"]}?</legend>'
            '<label><input type="radio" name="retry_reset" value="deny" checked>Keep blocked</label>'
            f'<label><input type="radio" name="retry_reset" value="approve">{_APPROVE}</label></fieldset></form>')


def _request(directory, key):
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise Failure('reset_invalid', 'Use the digest returned by reset-request')
    raw = _durable._read(directory / 'retry-requests' / f'{key}.json', private=True)
    if _digest(raw) != key:
        raise Failure('reset_invalid', 'Retry request changed')
    return parse_retry_request(raw)


def _binding(data):
    return {key: data[key] for key in ('prerequisite', 'assignment', 'attempt', 'round', 'blocked_outcome_sha256')}


def verify_event(directory, event, records):
    data = _request(directory.parents[1], event.get('request'))
    approval = event.get('approval')
    if (data['ledger'] != _digest(_encode(records)) or data['delivery_root'] != str(directory.parents[1])
            or any(event.get(k) != v for k, v in _binding(data).items())
            or not isinstance(approval, dict) or approval.get('session') != data['session']
            or not approval.get('call') or not re.fullmatch('[a-f0-9]{64}', str(approval.get('result')))):
        raise Failure('retry_invalid', 'Reset does not match its request and prior ledger')


def _state(opened, owner, entry, key, snapshot):
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED':
        raise Failure('reset_held', 'Accept and reconcile the current blocked handoff first')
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
    matches = [o for o in objective.project(opened, brief) if o['prerequisite'] == key]
    if len(matches) != 1 or not matches[0].get('resetAvailable'):
        raise Failure('reset_held', 'Only a single demonstrated exhausted implementation objective may be renewed')
    target = matches[0]
    state = target['retry']
    last = target['attempts'][-1]
    dispatch, _ = read_dispatch(Path(last['dispatch']))
    _progress.baseline(Path(opened['worktree']), dispatch, dispatch.get('progress_baseline', {}).get('writes', []))
    holds = Path(opened['delivery_root']) / 'holds'
    events = [_digest(_durable._read(path)) for path in sorted(holds.glob('event-*.md'))]
    return dict(run=opened['run'], ticket=opened['ticket'], ticket_attempt=entry['attempt'],
                blocked_outcome_sha256=handoff['outcome_sha256'], pin=_digest(_encode(entry)),
                delivery_root=opened['delivery_root'], prerequisite=key, step=last.get('step', target['gate']),
                assignment=last['assignment'], attempt=last['attempt'], round=state['round'] + 1,
                stalls=state['totalStalls'], ledger=_digest(_encode(state['records'])), holds=_digest(_encode(events)),
                product=_digest(_encode(dispatch['progress_baseline'])), session=str(_approval.session(snapshot, owner, planning)))


def _text(path):
    text = _read_body(path).strip()
    if not text or len(text) > 600 or any(not char.isprintable() and char != '\n' for char in text):
        raise Failure('reset_invalid', 'Provide a short plain-text reason and recovery plan (1–600 characters each)')
    return text


def reset(args):
    key = component(args.prerequisite)
    with _ownership(args.root) as (owner, _, _):
        opened = layout('open', str(args.record))
        if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != str(args.root):
            raise Failure('reset_held', 'Use the current scheduled delivery in its planning checkout')
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root):
            if args.request:
                for event in retry.project(root, key)['records']:
                    if event.get('disposition') == 'reset' and event['request'] == args.request:
                        return event
            history = journal._open(Path(owner['factory_run']), owner)[2].get(opened['ticket'])
            if not history:
                raise Failure('reset_held', 'No current journal pin')
            state = _state(opened, owner, history[-1], key, _runtime.snapshot())
            if not args.request:
                folder = _durable._private(root / 'retry-requests', True)
                state.update(reason=_text(args.reason), plan=_text(args.recovery_plan), nonce=secrets.token_hex(16),
                             offset=Path(state['session']).stat().st_size)
                raw = _encode(state)
                request = _digest(raw)
                _durable._publish(folder / f'{request}.json', raw)
                return dict(request=request, form=_form(state, request))
            request = _request(root, args.request)
            if any(request.get(k) != v for k, v in state.items()):
                raise Failure('reset_stale', 'Execution state changed; reconcile before requesting a new decision')
            approval = _approval.verify(Path(state['session']), _form(request, args.request), request['offset'],
                                        field='retry_reset', label=_APPROVE)
            directory = root / 'retries' / key
            with retry._lock(directory, create=True):
                records = retry._records(directory, key)
                event = dict(_binding(state), disposition='reset', sequence=len(records) + 1,
                             objective_history=True, request=args.request, approval=approval)
                verify_event(directory, event, records)
                retry._state([*records, event])
                _durable._publish(directory / f'record-{event["sequence"]:06}.md',
                                  render(event, '# Owner-approved retry round\n').encode())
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
