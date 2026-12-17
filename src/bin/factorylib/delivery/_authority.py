"""Derive the required writer from the operation's durable target, not the caller."""
import os
from pathlib import Path
import sys

from .._layout import layout
from .assignment import read_dispatch
from .gate import read_round
from .ticket import read_brief


def _is(handler, module, *names):
    # A handler's own module is loaded before it runs, so this is identity
    # without importing every command just to compare against it.
    loaded = sys.modules.get(f'factorylib.{module}')
    return loaded is not None and any(handler is getattr(loaded, name) for name in names)


def writer(args):
    handler = args.handler
    actor = os.environ.get('SOFTWARE_FACTORY_EXECUTION_DISPATCH')
    if args.domain in ('execution', 'runtime', 'upgrade') or args.domain == 'continuity' and args.scope != 'worker':
        return None
    if _is(handler, 'planning.ticket', 'transition'):
        from ..planning import ticket
        from ..recovery.recovery import require_access
        recovery = require_access(args.root, args.id, os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
        opened = ticket._blocking_pin(args.root, args.id, recovery)
    elif _is(handler, 'planning.question', 'create'):
        from ..cli import assignment
        matches = [str(row[1]) for row in assignment._dispatches(args.factory_run, args.run, args.ticket)
                   if row[3] == args.assignment]
        return matches[0] if len(matches) == 1 else actor
    else:
        if (_is(handler, 'delivery.run', 'set_route', 'append_brief') or _is(handler, 'delivery.round', 'create')
                or _is(handler, 'recovery.retry', 'record') or _is(handler, 'cli.assignment', '_submit_ticket')
                or _is(handler, 'handoffs.artifact', '_publish')
                and args.relative_dest.startswith('final-verification-report')):
            record = args.record
        elif (_is(handler, 'handoffs.handoff', 'accept') or _is(handler, 'delivery.dispatch', 'prepare', 'settle')
              or _is(handler, 'delivery.dispatch', 'inspect') and args.reserve):
            reads_round = _is(handler, 'handoffs.handoff', 'accept') or _is(handler, 'delivery.dispatch', 'prepare')
            path = Path(args.round_file if reads_round else args.dispatch)
            if not path.is_file() or path.is_symlink():
                return actor  # The domain validator reports the invalid input.
            record = (read_round if reads_round else read_dispatch)(path)[0].get('record')
        else:
            return actor
        if not record:
            return actor
        opened = layout('open', str(Path(record).absolute()))
    if not opened or not opened['factory_run']:
        return actor
    brief = Path(opened['ticket_run'])
    if not brief.is_file():
        return actor
    from ..cli import assignment
    owners = assignment.ownership(opened, read_brief(brief)[0])
    target = owners[-1].get('dispatch', actor)
    if target and not actor and (_is(handler, 'handoffs.handoff', 'accept')
                                 or _is(handler, 'delivery.dispatch', 'settle')):
        from . import execution, schedule
        owner = execution.inspect(target)
        if owner['state'] in ('released', 'retired'):
            # A blocked owner may leave a reviewer to reconcile. Never reopen
            # its execution; only the current scheduler can settle the original.
            if (owner['record'] == opened['record'] and
                    str(schedule.require_owner(opened['planning_root'])) == opened['factory_run']):
                return None
    return target
