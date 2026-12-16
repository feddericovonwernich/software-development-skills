"""Derive the required writer from the operation's durable target, not the caller."""
import os
from pathlib import Path

from ..handoffs import artifact, handoff
from . import assignment, dispatch, round, run
from ..planning import question, ticket
from ..recovery import retry
from .._layout import layout
from ..core import load_note


def writer(args):
    handler = args.handler
    actor = os.environ.get('SOFTWARE_FACTORY_EXECUTION_DISPATCH')
    if args.domain in ('execution', 'runtime', 'upgrade') or args.domain == 'continuity' and args.scope != 'worker':
        return None
    if handler is ticket.transition:
        from ..recovery.recovery import require_access
        recovery = require_access(args.root, args.id, os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
        opened = ticket._blocking_pin(args.root, args.id, recovery)
    elif handler is question.create:
        matches = [str(row[1]) for row in assignment._dispatches(args.factory_run, args.run, args.ticket)
                   if row[3] == args.assignment]
        return matches[0] if len(matches) == 1 else actor
    else:
        if handler in (run.set_route, run.append_brief, round.create, retry.record, assignment._submit_ticket) or (
                handler is artifact._publish and args.relative_dest.startswith('final-verification-report')):
            record = args.record
        elif handler in (handoff.accept, dispatch.prepare, dispatch.settle) or (
                handler is dispatch.inspect and args.reserve):
            path = Path(args.round_file if handler in (handoff.accept, dispatch.prepare) else args.dispatch)
            if not path.is_file() or path.is_symlink():
                return actor  # The domain validator reports the invalid input.
            record = load_note(path)[0].get('record')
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
    owners = assignment.ownership(opened, load_note(brief)[0])
    target = owners[-1].get('dispatch', actor)
    if target and not actor and handler in (handoff.accept, dispatch.settle):
        from . import execution, schedule
        owner = execution.inspect(target)
        if owner['state'] in ('released', 'retired'):
            # A blocked owner may leave a reviewer to reconcile. Never reopen
            # its execution; only the current scheduler can settle the original.
            if (owner['record'] == opened['record'] and
                    str(schedule.require_owner(opened['planning_root'])) == opened['factory_run']):
                return None
    return target
