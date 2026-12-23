"""The coordinator's repair of a released owner's BLOCKED handoff whose ticket stayed In Progress (ADR-036).

Builds before ADR-036 let a started ticket's owner publish its BLOCKED handoff without the Blocked transition.
Once that owner is released nobody may transition the ticket, and nothing resumes an In Progress ticket. This
operation records the Blocked status the accepted handoff already established, under scheduling ownership,
after verifying the originals and that every writer is closed. It decides nothing new: it neither asks the
current objective whether the ticket may block, nor consumes a reset, nor rewrites an original.
"""

import os
from pathlib import Path
from types import SimpleNamespace

from . import _reconcile, _runtime, execution, journal
from .artifact import current_report
from .intake import resolve
from .project import project_dir
from .round import locked
from .schedule import _ownership
from ..core import Failure, component, result
from ..delivery.ticket import blocked_status_repair, read_brief
from ..planning import (
    RESUMABLE, admit_transition, blocker_note_additions, blocker_note_drift, read_note, require_authorization,
    require_recovery_branch,
)
from ..runtime import git

NEXT = ('Verify that the recorded blocker describes the accepted BLOCKED handoff. This records its status only: '
        'it authorizes no work. Resume through schedule check --resume-journal and prepare-replacement.')


def _drift(root, run, identifier, path, metadata, body):
    """(drift, note additions) since the attempt started the ticket.

    The baseline is the ticket the run's coordination history retained at its latest start (ADR-036). Without
    one, the planning checkout's last commit stands in, and the drift says so.
    """
    from ._durable import transitioned_ticket
    started = transitioned_ticket(root, run, identifier, path)
    limit = []
    if started is None:
        committed = git(root, 'cat-file', 'blob', f'HEAD:{path.relative_to(root).as_posix()}', check=False)
        if committed.returncode:
            return ['ticket: no archived start or committed version to compare'], []
        started = committed.stdout.encode('utf-8')
        limit = ['baseline: the last commit, since the history retained no start of this ticket']
    baseline = read_note(path, raw=started)
    return limit + blocker_note_drift(baseline, (metadata, body)), blocker_note_additions(baseline, (metadata, body))


def reconcile_blocked(args):
    require_authorization(args.authorize, args.reason)
    identifier = component(args.id)
    folder = project_dir(args.root, args.slug)
    path, _, _ = resolve(folder, identifier, 'Ticket ID')
    if path.is_symlink() or path.absolute() != path.resolve():
        raise Failure('unsafe_path', 'Ticket path must not contain symlinks')
    from .recovery import planning_branch, require_access
    from .ticket import _blocking_pin, validate, write_status
    recovery = require_access(args.root, identifier, os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
    if recovery:
        require_recovery_branch(recovery, planning_branch(args.root))
    with _ownership(args.root) as (owner, _, _):
        opened = _blocking_pin(args.root, identifier, recovery)
        history = journal._open(Path(owner['factory_run']), owner)[2].get(identifier)
        if not opened or opened['factory_run'] != owner['factory_run'] or not history:
            raise Failure('dispatch_identity', 'Use the scheduled delivery pinned for this ticket in its planning checkout')
        entry = history[-1]
        if entry.get('record') != opened['record']:
            raise Failure('dispatch_identity', 'Delivery record differs from the planning journal')
        root = Path(opened['delivery_root'])
        with locked(Path(opened['record']).parent), locked(root), locked(folder):
            brief, _ = read_brief(Path(opened['ticket_run']))
            original = path.read_bytes()
            metadata, body = read_note(path, raw=original)
            status = metadata.get('status')
            changes = blocked_status_repair(entry, lambda: current_report(opened, brief), lambda: status)
            scope = SimpleNamespace(root=args.root, run=opened['run'], ticket=identifier, attempt=entry['attempt'],
                                    factory_run=opened['factory_run'], worktree=opened['worktree'])
            journal._handoff(scope, entry, opened, entry['handoff']['outcome_sha256'])
            execution.require_closed(entry['dispatch'])
            # The transfer decision owns writer and effect reconciliation: live or ambiguous writers, pending
            # retries and unresolved effects all hold the repair as they hold a replacement.
            try:
                _reconcile.require(opened, entry, _runtime.snapshot())
            except (Failure, OSError) as exc:
                raise Failure('execution_held', str(exc)) from exc
            if changes:
                admit_transition(status, 'Blocked', args.reason, body)
            # The same identity checks as ticket transition --to Blocked, --allow-pi included.
            args.resume = status in RESUMABLE
            checked = validate(args, identity_only=True)
            if checked['violations']:
                return checked
            drift, added = _drift(args.root, Path(opened['factory_run']).parents[1].name, identifier, path, metadata,
                                  body)
            if changes:
                write_status(path, original, metadata, 'Blocked')
    handoff = entry['handoff']
    judgments = (NEXT, *checked['judgment_required'],
                 'Confirm that every line the blocker note gained describes only the blocker: '
                 + ('; '.join(added) if added else 'none')) + ((
                     f"The ticket changed outside its blocker note since the attempt started it ({'; '.join(drift)}): "
                     'confirm every change is in scope before replacement.',) if drift else ())
    return result({'id': identifier, 'path': str(path), 'from': status, 'to': 'Blocked', 'changed': changes,
                   'reason': args.reason, 'record': opened['record'], 'attempt': entry['attempt'],
                   'dispatch': entry['dispatch'], 'outcome': entry['outcome'],
                   'outcome_sha256': handoff['outcome_sha256'], 'report': handoff['report'],
                   'report_sha256': handoff['report_sha256'], 'drift': drift, 'note_additions': added}, judgment_required=judgments)


def register_reconcile(actions):
    action = actions.add_parser('reconcile-blocked')
    action.add_argument('slug')
    action.add_argument('id')
    action.add_argument('--authorize', action='store_true')
    action.add_argument('--reason', required=True)
    action.add_argument('--allow-pi', action='store_true')
    action.set_defaults(handler=reconcile_blocked)
