"""Pin and inspect delivery runs."""

from pathlib import Path

from ._layout import layout
from ._records import publish, render
from .core import Failure, component


def init(args):
    component(args.owner)
    if args.record:
        data = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
        if data['run'] != args.run or data['ticket'] != args.ticket:
            raise Failure('invalid_layout', 'Pinned run and ticket must match')
        if args.factory_run and data['factory_run'] != str(Path(args.factory_run).absolute()):
            raise Failure('invalid_layout', 'Pinned factory run must match')
    else:
        options = ['--factory-run', str(Path(args.factory_run).absolute())] if args.factory_run else []
        data = layout('pin', args.run, args.ticket, str(args.root), *options)
    publish(Path(data['ticket_run']), render({'run': data['run'], 'ticket': data['ticket'],
                                              'record': data['record'], 'owner': args.owner,
                                              'rounds': []}, '# Ticket run\n'))
    return data


def inspect(args):
    return layout('open', str(Path(args.record).resolve()), '--worktree', str(args.root))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('init')
    action.add_argument('run')
    action.add_argument('ticket')
    action.add_argument('--factory-run')
    action.add_argument('--record')
    action.add_argument('--owner', default='orchestrator')
    action.set_defaults(handler=init)
    action = actions.add_parser('inspect')
    action.add_argument('record')
    action.set_defaults(handler=inspect)
