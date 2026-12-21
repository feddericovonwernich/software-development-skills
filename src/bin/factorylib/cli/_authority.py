"""Derive the required writer from the operation's durable target, not the caller."""
import os
from pathlib import Path
import sys

from .._layout import layout
from ..delivery.assignment import read_dispatch
from ..delivery.gate import read_round
from ..delivery.ticket import read_brief


def _is(handler, module, *names):
    # A handler's own module is loaded before it runs, so this is identity
    # without importing every command just to compare against it.
    loaded = sys.modules.get(f'factorylib.{module}')
    return loaded is not None and any(handler is getattr(loaded, name) for name in names)


CLOSED_OWNER = ('Only the pinned ticket owner transitions its ticket, while it is active. For a closed owner\'s '
                'accepted BLOCKED handoff the coordinator runs ticket reconcile-blocked SLUG ID --authorize --reason '
                'TEXT (ADR-036); otherwise resume the ticket through its replacement owner')


def refused(args):
    """The next action a refusal of this command's writer authority names, if any; the refusal is execution's."""
    return CLOSED_OWNER if _is(args.handler, 'cli.ticket', 'transition') else ''


def writer(args):
    handler = args.handler
    actor = os.environ.get('SOFTWARE_FACTORY_EXECUTION_DISPATCH')
    if args.domain in ('execution', 'runtime', 'upgrade') or args.domain == 'continuity' and args.scope != 'worker':
        return None
    if _is(handler, 'cli.ticket', 'transition'):
        from . import ticket
        from .recovery import require_access
        recovery = require_access(args.root, args.id, os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
        opened = ticket._blocking_pin(args.root, args.id, recovery)
    elif _is(handler, 'cli.question', 'create'):
        from . import _ticket_dispatches
        matches = [str(row[1]) for row in _ticket_dispatches._dispatches(args.factory_run, args.run, args.ticket)
                   if row[3] == args.assignment]
        return matches[0] if len(matches) == 1 else actor
    else:
        if (_is(handler, 'cli.run', 'set_route', 'append_brief') or _is(handler, 'cli.round', 'create')
                or _is(handler, 'cli.retry', 'record') or _is(handler, 'cli.assignment', '_submit_ticket')
                or _is(handler, 'cli.artifact', '_publish')
                and args.relative_dest.startswith('final-verification-report')):
            record = args.record
        elif (_is(handler, 'cli.handoff', 'accept') or _is(handler, 'cli.dispatch', 'prepare', 'settle')
              or _is(handler, 'cli.dispatch', 'inspect') and args.reserve):
            reads_round = _is(handler, 'cli.handoff', 'accept') or _is(handler, 'cli.dispatch', 'prepare')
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
    from . import _ticket_ownership
    owners = _ticket_ownership.ownership(opened, read_brief(brief)[0])
    target = owners[-1].get('dispatch', actor)
    if target and not actor and (_is(handler, 'cli.handoff', 'accept')
                                 or _is(handler, 'cli.dispatch', 'settle')):
        from . import execution, schedule
        owner = execution.inspect(target)
        if owner['state'] in ('released', 'retired'):
            # A blocked owner may leave a reviewer to reconcile. Never reopen
            # its execution; only the current scheduler can settle the original.
            if (owner['record'] == opened['record'] and
                    str(schedule.require_owner(opened['planning_root'])) == opened['factory_run']):
                return None
    return target
