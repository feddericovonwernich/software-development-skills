"""Prepare immutable dispatches and register their exact assignments."""

import hashlib
import json
from pathlib import Path
import re

from ._layout import layout
from ._records import publish, render
from .retry import dispatch_slot
from .core import Failure, component, load_note
from .round import layout_args, locked, publish_or_recover, replace


LANES = ('author', 'fixer', 'verifier', 'contextual-a', 'fresh-b', 'independent')


def prepare(args):
    component(args.assignment)
    component(args.writer)
    if args.attempt < 1:
        raise Failure('invalid_attempt', 'Attempt must be positive')
    path = Path(args.round_file).absolute()
    body_path = Path(args.body).absolute()
    if path.resolve() != path or body_path.resolve() != body_path:
        raise Failure('unsafe_path', 'Symlink aliases are not allowed')
    body = body_path.read_text(encoding='utf-8')
    with locked(path.parent):
        fields, round_body = load_note(path)
        try:
            if fields['gate'] == 'inputs':
                raise Failure('invalid_round', 'Preflight inputs cannot receive assignments')
            if fields.get('checklist') and args.role in ('author', 'fixer'):
                raise Failure('invalid_round', 'A checklist permits verification, not implementation')
            record = Path(fields['record'])
            opened = layout('open', str(record), '--worktree', str(args.root))
            options = layout_args(record, fields['gate'], fields['round'], fields['scope'])
            target = layout(*options, '--role', args.role, '--attempt', str(args.attempt),
                            '--worktree', str(args.root))
            if (str(path) != target['round'] or fields['run'] != opened['run'] or
                    fields['ticket'] != opened['ticket'] or not isinstance(fields['assignments'], list)):
                raise Failure('invalid_round', 'Round does not match the recorded layout')
            assignments = fields['assignments']
            if (not isinstance(fields['decision'], str) or not fields['decision'].strip() or
                    not isinstance(fields['binding'], str) or not re.fullmatch(r'[0-9a-f]{64}', fields['binding']) or
                    fields['mode'] not in ('light', 'full')):
                raise Failure('invalid_round', 'Invalid decision, binding or mode')
            for item in assignments:
                if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
                        not isinstance(item.get('writer'), str) or item.get('role') not in LANES or
                        type(item.get('attempt')) is not int or item['attempt'] < 1 or
                        not isinstance(item.get('sha256'), str) or
                        not re.fullmatch(r'[0-9a-f]{64}', item['sha256'])):
                    raise Failure('invalid_round', 'Malformed assignment metadata')
                component(item['assignment'])
                component(item['writer'])
                previous = layout(*options, '--role', item['role'], '--attempt', str(item['attempt']),
                                  '--worktree', str(args.root))
                if item.get('dispatch') != previous['dispatch'] or item.get('outcome') != previous['outcome']:
                    raise Failure('invalid_round', 'Assignment paths do not match the recorded layout')
        except (KeyError, TypeError) as exc:
            raise Failure('invalid_round', 'Round is missing required fields') from exc
        if any(item.get('assignment') == args.assignment or
               (item.get('role') == args.role and item.get('attempt') == args.attempt) for item in assignments):
            raise Failure('assignment_exists', 'Assignment or role attempt already registered')
        metadata = {key: fields[key] for key in ('record', 'run', 'ticket', 'gate', 'scope', 'round',
                                                  'decision', 'binding', 'mode')}
        metadata.update(role=args.role, writer=args.writer, assignment=args.assignment,
                        attempt=args.attempt, outcome=target['outcome'])
        with dispatch_slot(Path(opened['delivery_root']), args.prerequisite, args.assignment,
                           args.attempt, target['dispatch']) as model:
            metadata['prerequisite'] = args.prerequisite
            if model:
                metadata['model'] = model
            digest = publish_or_recover(Path(target['dispatch']), render(metadata, body))
            assignments.append({'assignment': args.assignment, 'role': args.role, 'attempt': args.attempt,
                                'prerequisite': args.prerequisite, 'writer': args.writer, 'dispatch': target['dispatch'],
                                'outcome': target['outcome'], 'sha256': digest})
            replace(path, fields, round_body)
    return {'dispatch': target['dispatch'], 'outcome': target['outcome'], 'sha256': assignments[-1]['sha256']}


def _claim(item):
    path = Path(item['dispatch'] + '.launch.json')
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise Failure('launch_claim_invalid', 'Unsafe launch claim')
    if not path.exists():
        return None
    raw = path.read_bytes()
    try:
        claim = json.loads(raw)
    except (UnicodeError, ValueError):
        raise Failure('launch_claim_invalid', 'Malformed launch claim') from None
    expected = {key: item[key] for key in ('dispatch', 'outcome', 'assignment')}
    expected['name'] = item['writer']
    if (not isinstance(claim, dict) or any(claim.get(k) != v for k, v in expected.items())
            or claim.get('state') == 'unknown' or claim.get('status') == 'unknown'):
        raise Failure('launch_claim_invalid', 'Launch identity differs from the dispatch')
    return hashlib.sha256(raw).hexdigest()


def launch_status(item):
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in
                                             ('dispatch', 'outcome', 'assignment', 'writer', 'sha256')):
        raise Failure('invalid_assignment', 'Malformed launch identity')
    claim = _claim(item)
    state = item.get('launch_state')
    settlement = Path(item['dispatch'] + '.settled.md')
    outcome = Path(item['outcome'])
    if settlement.is_symlink():
        raise Failure('launch_invalid', 'Unsafe launch settlement')
    if settlement.exists():
        dispatch = Path(item['dispatch'])
        if (dispatch.resolve() != dispatch or not dispatch.is_file() or
                hashlib.sha256(dispatch.read_bytes()).hexdigest() != item['sha256']):
            raise Failure('dispatch_digest', 'Settled dispatch no longer matches its ledger')
        fields, _ = load_note(settlement)
        if (not claim or fields.get('claim_sha256') != claim or fields.get('dispatch_sha256') != item['sha256']
                or fields.get('dispatch') != item['dispatch'] or fields.get('authorized') is not True
                or not isinstance(fields.get('reason'), str) or not fields['reason'].strip()
                or outcome.exists() or outcome.is_symlink() or item.get('outcome_sha256')):
            raise Failure('launch_conflict', 'Launch settlement conflicts with the original attempt')
        return 'settled'
    if state not in (None, 'not_started', 'submitted') or (state == 'not_started' and (claim or outcome.exists())):
        raise Failure('launch_state_unknown', 'Inconsistent or unknown launch state')
    if claim or state == 'submitted':
        if not item.get('outcome_sha256') or outcome.is_symlink() or not outcome.is_file():
            raise Failure('outcome_missing', f"Reconcile claimed assignment {item['assignment']} before advancement")
        if hashlib.sha256(outcome.read_bytes()).hexdigest() != item['outcome_sha256']:
            raise Failure('outcome_digest', 'Claimed outcome changed after acceptance')
        return 'accepted'
    return state or 'unclaimed'


def _registered(args):
    from .artifact import _assignment
    path = Path(args.dispatch).absolute()
    if path.resolve() != path or not path.is_file():
        raise Failure('unsafe_path', 'Dispatch must be a canonical original')
    fields, _ = load_note(path)
    try:
        record, gate, scope = fields['record'], fields['gate'], fields['scope']
        number, role, attempt = fields['round'], fields['role'], fields['attempt']
        if (not isinstance(record, str) or not isinstance(gate, str) or not isinstance(scope, str) or
                type(number) is not int or number < 1 or role not in LANES or
                type(attempt) is not int or attempt < 1 or
                not isinstance(fields['assignment'], str) or not isinstance(fields['writer'], str)):
            raise Failure('invalid_dispatch', 'Dispatch identity is malformed')
        component(fields['assignment'])
        component(fields['writer'])
        identity, paths = _assignment(record, str(args.root), gate, scope, number,
                                      assignment_id=fields['assignment'], role=role, attempt=attempt)
    except (KeyError, TypeError) as exc:
        raise Failure('invalid_dispatch', 'Dispatch identity is incomplete') from exc
    if paths['dispatch'] != str(path):
        raise Failure('invalid_dispatch', 'Dispatch path does not match the pinned assignment')
    opened = layout('open', record, '--worktree', str(args.root))
    if (identity['mode'] not in ('light', 'full') or not isinstance(identity['binding'], str) or
            not re.fullmatch(r'[0-9a-f]{64}', identity['binding'])):
        raise Failure('invalid_dispatch', 'Dispatch binding or workflow mode is invalid')
    return {**fields, 'dispatch': str(path)}, paths, opened


def settle(args):
    fields, paths, _ = _registered(args)
    with locked(Path(paths['round']).parent):
        claim = _claim(fields)
        outcome = Path(paths['outcome'])
        ledger, _ = load_note(Path(paths['round']))
        item = next(row for row in ledger['assignments'] if row['dispatch'] == paths['dispatch'])
        if (not claim or not args.reason.strip() or outcome.exists() or outcome.is_symlink()
                or item.get('outcome_sha256')):
            raise Failure('launch_conflict', 'Only a claimed attempt without an original can be retired')
        settlement = Path(paths['dispatch'] + '.settled.md')
        publish(settlement, render({'dispatch': paths['dispatch'], 'dispatch_sha256': item['sha256'],
                                    'claim_sha256': claim, 'authorized': args.authorized, 'reason': args.reason},
                                   '# Authorized retirement without outcome\n'))
    return {'settlement': str(settlement), 'assignment': fields['assignment']}


def inspect(args):
    fields, paths, opened = _registered(args)
    path = Path(paths['dispatch'])
    identity = fields
    record, gate, scope = fields['record'], fields['gate'], fields['scope']
    number, role, attempt = fields['round'], fields['role'], fields['attempt']
    root = Path(opened['delivery_root'])
    with locked(Path(paths['round']).parent):
        ledger, _ = load_note(Path(paths['round']))
        for item in ledger['assignments']:
            if item['role'] != role:
                continue
            if item['attempt'] > attempt:
                raise Failure('dispatch_stale', 'A later attempt exists for this lane')
            if item['attempt'] < attempt:
                launch_status(item)
            elif (item.get('launch_state') not in (None, 'not_started') or item.get('outcome_sha256')
                  or item.get('prerequisite') != fields.get('prerequisite')):
                raise Failure('dispatch_held', 'Attempt is not available for launch')
            else:
                digest = item['sha256']
        with dispatch_slot(root, fields.get('prerequisite'), fields['assignment'], attempt,
                           str(path), preparing=False) as model:
            outcome = Path(paths['outcome'])
            if (fields.get('model') != model or _claim(fields) or outcome.exists() or outcome.is_symlink()
                    or Path(str(path) + '.settled.md').exists()):
                raise Failure('dispatch_held', 'Dispatch is reserved, settled or conflicts with the retry ledger')
            if args.reserve:
                if args.digest != digest:
                    raise Failure('dispatch_digest', 'Dispatch changed since inspection')
                claim = {'dispatch': str(path), 'outcome': str(outcome),
                         'name': fields['writer'], 'assignment': fields['assignment']}
                publish(Path(str(path) + '.launch.json'), json.dumps(claim))
    review = {'contextual-a': 'contextual', 'fresh-b': 'fresh', 'independent': 'independent'}.get(role)
    planning = gate == 'architecture' or (gate == 'tests' and scope == 'plan')
    assignment_role = 'planner' if planning and role == 'author' else role
    result = {'name': identity['writer'], 'dispatch': str(path), 'round_record': paths['round'],
              'record': record, 'run': identity['run'], 'ticket': identity['ticket'],
              'gate': gate, 'round': str(number), 'attempt': str(attempt),
              'assignment_id': identity['assignment'], 'assignment_role': 'reviewer' if review else assignment_role,
              'role': 'review' if review else 'planning' if planning else 'implementation', 'workflow_mode': identity['mode'],
              'workflow_version': 'sdlc-v1', 'layout': opened['layout'], 'scope': scope, 'binding': identity['binding'],
              'outcome': paths['outcome'], 'sha256': digest}
    if 'model' in fields:
        result['model'] = fields['model']
    if scope not in ('ticket', 'cumulative'):
        result['round_scope'] = scope
    if review:
        result.update(review_mode=review, review_binding_id=identity['binding'])
        if review == 'contextual':
            result.update(review_scope=scope, verdict=paths['outcome'])
    return result


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('prepare')
    action.add_argument('round_file')
    action.add_argument('role', choices=LANES)
    action.add_argument('--assignment', required=True)
    action.add_argument('--prerequisite', required=True)
    action.add_argument('--attempt', type=int, required=True)
    action.add_argument('--writer', required=True)
    action.add_argument('--body', required=True)
    action.set_defaults(handler=prepare)
    action = actions.add_parser('inspect')
    action.add_argument('dispatch')
    action.set_defaults(handler=inspect, reserve=False)
    action = actions.add_parser('reserve')
    action.add_argument('dispatch')
    action.add_argument('--digest', required=True)
    action.set_defaults(handler=inspect, reserve=True)
    action = actions.add_parser('settle')
    action.add_argument('dispatch')
    action.add_argument('--authorized', action='store_true', required=True)
    action.add_argument('--reason', required=True)
    action.set_defaults(handler=settle)
