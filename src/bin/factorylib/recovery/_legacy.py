"""One owner attestation for a verified inventory of closed historical publications."""
import os
from pathlib import Path
import re
import secrets

from ..delivery import _approval, _durable
from . import _progress, _reconcile
from ..integrations import _runtime
from .._layout import layout, validation_pass
from ._reset import _digest, _encode
from ..core import Failure, component
from ..delivery.assignment import read_dispatch
from ..delivery.retry import read_retry_record
from ..delivery.ticket import parse_legacy_receipt, parse_legacy_request, read_brief
from ..delivery.round import locked
from ..delivery.schedule import _ownership


_APPROVE = 'Confirm these historical writers are inactive'


def _form(data, key):
    return (f'<form><p>Legacy request {key}</p><p>{data["ticket"]} / run {data["run"]}, '
            f'attempt {data["attempt"]}. {len(data["inventory"])} historical launches have validated outcomes '
            'or retirements but no observable session. Review the retained inventory before confirming. '
            'This does not authorize a retry, replacement, publication or external effect.</p>'
            '<fieldset><legend>Can you independently confirm that none can still write?</legend>'
            '<label><input type="radio" name="legacy_inactive" value="deny" checked>Keep blocked</label>'
            f'<label><input type="radio" name="legacy_inactive" value="approve">{_APPROVE}</label></fieldset></form>')


def _request(root, key):
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise Failure('legacy_invalid', 'Expected the original inventory digest')
    raw = _durable._read(root / 'execution-requests' / f'{key}.json', private=True)
    if _digest(raw) != key:
        raise Failure('legacy_invalid', 'Historical inventory changed')
    return parse_legacy_request(raw)


def _original(dispatch):
    path = Path(dispatch)
    raw = _durable._read(path)
    fields, _ = read_dispatch(path, raw=raw)
    outcome = fields['outcome']
    result = {'dispatch': _digest(raw), 'claim': _digest(_durable._read(Path(dispatch + '.launch.json')))}
    for key, name in [('host', dispatch + '.launch.host.json'), ('settlement', dispatch + '.settled.md'),
                      ('outcome', outcome), ('receipt', outcome + '.receipt.json')]:
        if os.path.lexists(name):
            result[key] = _digest(_durable._read(Path(name)))
    if 'settlement' not in result and ('outcome' not in result or 'orchestrator' not in fields and 'receipt' not in result):
        raise Failure('legacy_invalid', 'No historical settlement or verified publication')
    return result


def _path(root, entry):
    digest = entry['handoff']['outcome_sha256']
    if not re.fullmatch('[a-f0-9]{64}', digest):
        raise Failure('legacy_invalid', 'Invalid handoff digest')
    return root / 'execution-reconciliation' / digest


def approved(opened, entry, writers=None):
    root = Path(opened['delivery_root'])
    directory = _durable._private(_path(root, entry), False)
    if not directory.exists():
        return {}
    # Only the current blocked attempt must still have its original product.
    # A successor legitimately changes it, but cannot change the old evidence.
    snapshot = _evidence(opened) if writers is not None else None
    accepted = {}
    for path in directory.iterdir():
        try:
            receipt = parse_legacy_receipt(_durable._read(path, private=True))
            key = receipt['request']
            request = _request(root, key)
            if (path.name != f'{key}.json' or request['pin'] != _digest(_encode(entry))
                    or request['record'] != opened['record'] or request['root'] != str(root)
                    or receipt['approval'] != _decision(request, key)
                    or any(_original(d) != item for d, item in request['inventory'].items())):
                raise Failure('legacy_invalid', 'Changed historical decision or originals')
            if snapshot is not None and (request['writers'] != writers or request['product'] != snapshot['product']
                                         or not _same_history(request, snapshot['history'])):
                continue
            accepted.update(request['inventory'])
        except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
            raise Failure('legacy_invalid', 'Unverifiable historical decision') from exc
    return accepted


def _same_history(request, history):
    prior = request['history']
    if any(history.get(path) != digest for path, digest in prior.items()):
        return False
    # A subsequent, separately validated reset on this handoff is the only
    # allowable append before transfer. Never forgive a changed hold or ledger.
    for path in history.keys() - prior.keys():
        fields, _ = read_retry_record(Path(path))
        if (Path(path).parent.parent != Path(request['root']) / 'retries' or fields.get('disposition') != 'reset'
                or fields.get('blocked_outcome_sha256') != request['blocked']):
            return False
    return True


def _decision(request, key):
    return _approval.verify(Path(request['session']), _form(request, key), request['offset'],
                            field='legacy_inactive', label=_APPROVE)


def _evidence(opened):
    root = Path(opened['delivery_root'])
    product = dict(role='author')
    _progress.baseline(Path(opened['worktree']), product, [])
    brief, _ = read_brief(Path(opened['ticket_run']))
    files = [Path(brief['planning']['path']), *map(Path, brief['rounds']),
             *sorted((root / 'holds').glob('event-*.md')), *sorted((root / 'retries').glob('*/record-*.md'))]
    return dict(product=_digest(_encode(product)), history={str(p): _digest(_durable._read(p)) for p in files})


def _snapshot(opened, entry, owner):
    view = _runtime.snapshot()
    _reconcile.validate(opened, entry)
    decision = _reconcile.project(opened, entry, view)
    if decision['action'] != 'request_legacy':
        raise Failure('legacy_held', 'Only verified historical inactivity gaps can be attested')
    inventory = {d: _original(d) for d, state in decision['writers'].items() if state == 'legacy_unknown'}
    return dict(run=opened['run'], ticket=opened['ticket'], record=opened['record'], attempt=entry['attempt'],
                root=opened['delivery_root'], pin=_digest(_encode(entry)), inventory=inventory, writers=decision['writers'],
                blocked=entry['handoff']['outcome_sha256'], **_evidence(opened),
                session=str(_approval.session(view, owner, Path(opened['planning_root']))))


def decide(args):
    with _ownership(args.root) as (owner, _, _), validation_pass():
        record = (Path(owner['factory_run']).parent / component(args.ticket) / 'delivery.json'
                  if args.operation == 'legacy-form' else args.record)
        opened = layout('open', str(record))
        if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != str(args.root):
            raise Failure('legacy_invalid', 'Use the scheduled delivery and planning owner')
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root):
            entry = _reconcile.current(opened)
            if 'handoff' not in entry:
                raise Failure('legacy_invalid', 'Expected the accepted blocked original')
            directory = _path(root, entry)
            if args.operation != 'legacy-request':
                request = _request(root, args.request)
                path = directory / f'{args.request}.json'
                if args.operation == 'legacy-apply' and os.path.lexists(path):
                    approved(opened, entry)
                    return parse_legacy_receipt(_durable._read(path, private=True))
            state = _snapshot(opened, entry, owner)
            if args.operation == 'legacy-request':
                folder = _durable._private(root / 'execution-requests', True)
                state.update(offset=Path(state['session']).stat().st_size, nonce=secrets.token_hex(16))
                raw = _encode(state)
                key = _digest(raw)
                _durable._publish(folder / f'{key}.json', raw)
                return dict(request=key, form=_form(state, key), inventory=str(folder / f'{key}.json'))
            if any(request.get(k) != v for k, v in state.items()):
                raise Failure('legacy_stale', 'Historical inventory or delivery changed; request a new decision')
            if args.operation == 'legacy-form':
                return dict(form=_form(request, args.request))
            receipt = dict(request=args.request, approval=_decision(request, args.request))
            _durable._private(directory.parent, True)
            _durable._private(path.parent, True)
            _durable._publish(path, _encode(receipt))
            return receipt


def register(actions):
    for name in ('legacy-request', 'legacy-form', 'legacy-apply'):
        action = actions.add_parser(name)
        if name == 'legacy-form':
            action.add_argument('ticket')
        else:
            action.add_argument('record', type=Path)
        if name != 'legacy-request':
            action.add_argument('--request', required=True)
        action.set_defaults(handler=decide, operation=name)
