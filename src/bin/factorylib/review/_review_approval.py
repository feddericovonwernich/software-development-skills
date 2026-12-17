"""Owner evidence for a specific settled reviewer whose prior host cannot be observed."""
from html import escape
import os
from pathlib import Path
import re
import secrets

from ..delivery import _approval, _durable
from ..integrations import _runtime
from .._layout import layout
from ..recovery._reset import _digest, _encode
from ..cli.assignment import ownership
from ..core import Failure
from ..delivery.gate import parse_review_approval, parse_review_request
from ..delivery.ticket import read_brief
from ..delivery.round import locked
from ..delivery.schedule import _ownership


_LABEL = 'Confirm this historical reviewer is inactive'


def _form(state, key):
    return (f'<form><p>Reviewer request {key}</p><p>{escape(state["ticket"])} / {escape(state["run"])}: '
            f'{escape(state["previous_dispatch"])} → {escape(state["dispatch"])}</p>'
            '<p>Only confirm if the previous reviewer cannot still write. This does not approve the candidate, '
            'reset retries, or authorize external effects.</p><fieldset><legend>Confirm inactivity?</legend>'
            '<label><input type="radio" name="review_inactive" value="deny" checked>Keep blocked</label>'
            f'<label><input type="radio" name="review_inactive" value="approve">{_LABEL}</label></fieldset></form>')


def _binding(opened, dispatch, decision):
    state = {k: decision[k] for k in ('restart_from', 'preceding_verdict_digest', 'preceding_reservation_digest',
                                     'host_digest', 'settlement_digest', 'previous_dispatch', 'session', 'audit_digest')}
    brief, _ = read_brief(Path(opened['ticket_run']))
    state.update(run=opened['run'], ticket=opened['ticket'], record=opened['record'], dispatch=dispatch,
                 dispatch_digest=decision['dispatch_digest'], owner=ownership(opened, brief)[-1])
    return state


def _receipt(folder, key, binding, session=None):
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise Failure('review_invalid', 'Expected the original reviewer request digest')
    raw = _durable._read(folder / f'{key}.json', private=True)
    if _digest(raw) != key:
        raise Failure('review_invalid', 'Reviewer request changed')
    request = parse_review_request(raw)
    if request['binding'] != binding or session and request['session'] != str(session):
        raise Failure('review_stale', 'Reviewer evidence or owner changed; reconcile before requesting again')
    decision = _approval.verify(Path(request['session']), _form(binding, key), request['offset'],
                                field='review_inactive', label=_LABEL)
    return dict(request=key, approval=decision)


def approved(opened, dispatch, decision):
    folder = _durable._private(Path(opened['delivery_root']) / 'review-decisions', False)
    if not folder.exists() or not opened['factory_run']:
        return None
    binding = _binding(opened, dispatch, decision)
    path = folder / f'{_digest(_encode(binding))}.approved.json'
    if not os.path.lexists(path):
        return None
    raw = _durable._read(path, private=True)
    try:
        if raw == _encode(_receipt(folder, parse_review_approval(raw)['request'], binding)):
            return _digest(raw)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise Failure('review_invalid', 'Unverifiable reviewer approval') from exc
    raise Failure('review_invalid', 'Conflicting reviewer approval')


def decide(args):
    from ._review_recovery import resolve
    with _ownership(args.root) as (owner, _, _):
        opened = layout('open', str(args.record))
        if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != str(args.root):
            raise Failure('review_invalid', 'Use the current planning owner and delivery')
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root):
            decision = resolve(opened, args.dispatch, check_approval=False)
            if decision['action'] != 'request_decision':
                raise Failure('review_held', 'Only a settled historical reviewer awaiting confirmation is eligible')
            binding = _binding(opened, args.dispatch, decision)
            session = _approval.session(_runtime.snapshot(), owner, args.root)
            folder = _durable._private(root / 'review-decisions', True)
            path = folder / f'{_digest(_encode(binding))}.approved.json'
            if not args.request:
                if os.path.lexists(path):
                    raise Failure('review_held', 'Already decided; resolve the review again')
                raw = _encode(dict(binding=binding, session=str(session), offset=session.stat().st_size,
                                   nonce=secrets.token_hex(16)))
                key = _digest(raw)
                _durable._publish(folder / f'{key}.json', raw)
                return dict(request=key, form=_form(binding, key))
            receipt = _receipt(folder, args.request, binding, session)
            if not os.path.lexists(path):
                _durable._publish(path, _encode(receipt))
            elif _durable._read(path, private=True) != _encode(receipt):
                raise Failure('review_stale', 'A different reviewer decision already exists')
            return receipt


def register(actions):
    for verb in ('inactivity-request', 'inactivity-apply'):
        action = actions.add_parser(verb)
        action.add_argument('record', type=Path)
        action.add_argument('dispatch')
        if verb == 'inactivity-apply':
            action.add_argument('--request', required=True)
        action.set_defaults(handler=decide, request=None)
