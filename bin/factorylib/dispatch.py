"""Prepare immutable dispatches and register their exact assignments."""

from pathlib import Path
import re

from ._layout import layout
from ._records import render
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
        text = render(metadata, body)
        digest = publish_or_recover(Path(target['dispatch']), text)
        assignments.append({'assignment': args.assignment, 'role': args.role, 'attempt': args.attempt,
                            'writer': args.writer, 'dispatch': target['dispatch'],
                            'outcome': target['outcome'], 'sha256': digest})
        replace(path, fields, round_body)
    return {'dispatch': target['dispatch'], 'outcome': target['outcome'], 'sha256': assignments[-1]['sha256']}


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('prepare')
    action.add_argument('round_file')
    action.add_argument('role', choices=LANES)
    action.add_argument('--assignment', required=True)
    action.add_argument('--attempt', type=int, required=True)
    action.add_argument('--writer', required=True)
    action.add_argument('--body', required=True)
    action.set_defaults(handler=prepare)
