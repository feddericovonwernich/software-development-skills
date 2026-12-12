"""Prepare immutable dispatches and register their exact assignments."""

from pathlib import Path
import re

from ._layout import layout
from ._records import render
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


def inspect(args):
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
    review = {'contextual-a': 'contextual', 'fresh-b': 'fresh', 'independent': 'independent'}.get(role)
    planning = gate == 'architecture' or (gate == 'tests' and scope == 'plan')
    assignment_role = 'planner' if planning and role == 'author' else role
    result = {'name': identity['writer'], 'dispatch': str(path), 'round_record': paths['round'],
              'record': record, 'run': identity['run'], 'ticket': identity['ticket'],
              'gate': gate, 'round': str(number), 'attempt': str(attempt),
              'assignment_id': identity['assignment'], 'assignment_role': 'reviewer' if review else assignment_role,
              'role': 'review' if review else 'planning' if planning else 'implementation', 'workflow_mode': identity['mode'],
              'workflow_version': 'sdlc-v1', 'layout': opened['layout'], 'scope': scope, 'binding': identity['binding'],
              'outcome': paths['outcome']}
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
    action.set_defaults(handler=inspect)
