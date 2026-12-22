"""Coordinator-owned dispatch pins and explicitly accepted ticket handoffs."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from . import _ticket_dispatches, _ticket_reconciliation, _ticket_inspection, _ticket_ownership, _ticket_submission
from ._blocked import _fields, validate_blocked_link
from .._layout import layout
from .._records import render
from .artifact import _read_json, current_report
from ..core import Failure, component, result
from ..delivery.ticket import (
    check_pin, handoff_digest, journal_attempt, journal_histories, legacy_journal, pin_appends, read_brief, read_journal,
    read_ticket_dispatch, read_ticket_outcome, require_claimed_handoff, require_current_pin, require_next_attempt,
    require_owner_report, require_replacement_resume, require_same_handoff, saved_attempt,
)
from .round import locked, replace
from .schedule import LOCK_NAMES, STAGING, _ownership


def resumable(args):
    """The run a fresh coordinator session may resume in this planning checkout: its managed journal (ADR-036).

    start-software-factory --resume-run asks this before it starts anything. The run ID has the form every lane
    launcher accepts; the journal must be the run's own canonical, parseable index.
    """
    import re
    from .._layout import RUNS
    run = component(args.run)
    if not re.fullmatch(r'[0-9a-f]{32}', run):
        raise Failure('invalid_component', 'Expected a factory run ID of 32 lowercase hexadecimal characters')
    index = Path(args.root).absolute() / RUNS / run / 'factory/factory-run.md'
    if not os.path.lexists(index):
        raise Failure('invalid_journal', f'No coordinator journal for run {run} in this planning checkout')
    if index.resolve() != index:
        raise Failure('invalid_layout', 'Expected a canonical factory run')
    histories = _open(index, {'run': run})[2]
    return result({'run': run, 'factory_run': str(index), 'tickets': sorted(histories)})


def _saved(path):
    return saved_attempt(_read_json(path))


def _open(path, owner, *, allow_legacy=False):
    if not path.is_file() or path.stat().st_nlink != 1:
        raise Failure('invalid_journal', 'Expected a single coordinator journal; never recreate a missing index')
    raw = path.read_bytes()
    if allow_legacy and legacy_journal(raw):
        return None
    fields, body = read_journal(path, raw=raw)
    return fields, body, journal_histories(fields, body, owner['run'], str(path))


def _pin(scope, saved, history):
    require_next_attempt(scope.attempt, history)
    ticket = _ticket_inspection.inspect_ticket(scope)
    if saved != ticket:
        raise Failure('dispatch_digest', 'Dispatch differs from the saved preparation result')
    if (_ticket_dispatches._launch(ticket['dispatch'])[0] or Path(ticket['outcome']).exists()
            or scope.attempt == 1 and Path(ticket['record']).exists()):
        raise Failure('launch_conflict', 'Pin before reservation or launch; reconcile existing work')
    if scope.attempt > 1:
        previous = history[scope.attempt - 2]
        prior = require_replacement_resume(
            previous, ticket, lambda: read_ticket_dispatch(Path(ticket['dispatch']))[0].get('resume_outcome_sha256'))
        prior_scope = SimpleNamespace(**vars(scope))
        prior_scope.attempt = previous['attempt']
        opened = layout('open', ticket['record'])
        with locked(Path(opened['delivery_root'])):
            _handoff(prior_scope, previous, opened, prior['outcome_sha256'], replacement=ticket)
            from . import _reconcile as writers
            writers.transfer(opened, previous['attempt'])
    ticket['dispatch_sha256'] = ticket.pop('sha256')
    return ticket


def _reconcile(scope, entry, digest):
    checked = _ticket_reconciliation.reconcile_ticket(SimpleNamespace(**vars(scope), require_claim=True,
                                           dispatch_sha256=entry['dispatch_sha256'], outcome_sha256=digest))
    data = checked['data']
    if not checked['ok']:
        error = checked['violations'][0]
        raise Failure(error['code'], error['message'])
    require_claimed_handoff(data, entry, digest)
    return checked


_check_pin = check_pin


def _check_launch(ticket):
    path = Path(ticket['factory_run'])
    journal = _open(path, ticket, allow_legacy=True)
    if journal is None:
        return
    history = journal[2].get(ticket['ticket'], [])
    require_current_pin(history, ticket['attempt'])
    _check_pin(ticket, history[-1])


def _handoff(scope, entry, opened, digest, *, replacement=None):
    ticket = _ticket_inspection._inspect_ticket(scope)
    _check_pin(ticket, entry)
    outcome = Path(ticket['outcome'])
    if not outcome.is_file() or outcome.is_symlink():
        raise Failure('outcome_missing', 'Expected a regular ticket outcome')
    raw = outcome.read_bytes()
    # Only the first inspection may observe a new digest. Acceptance and replay use prior evidence.
    checked = _reconcile(scope, entry, digest if digest is not None else hashlib.sha256(raw).hexdigest())
    data = checked['data']
    fields, narrative = read_ticket_outcome(outcome, raw=raw)
    brief_path = Path(opened['ticket_run'])
    if brief_path.is_symlink() or not brief_path.is_file():
        raise Failure('brief_missing', 'Expected the original delivery brief')
    brief_raw = brief_path.read_bytes()
    brief, _ = read_brief(brief_path, raw=brief_raw)
    report = current_report(opened, brief)
    owner = _ticket_ownership.ownership(opened, brief)[-1]
    require_owner_report(report, owner, scope.attempt, entry, brief, data['outcome_status'], narrative)
    _ticket_inspection._current_scope(opened, owner, replacement)
    link = brief['reports'][-1]
    expected = _fields(ticket, report.get('evidence', []))
    expected.update(status=report['status'], report=str(Path(opened['delivery_root']) / link['path']),
                    report_sha256=link['sha256'])
    if any(fields.get(key) != value for key, value in expected.items()):
        raise Failure('journal_conflict', 'Outcome differs from the dispatch, launch claim or linked report')
    if report['status'] == 'BLOCKED':
        validate_blocked_link(opened, ticket, link, report)
    links = dict(outcome_sha256=data['outcome_sha256'], outcome_status=report['status'],
                 claim_sha256=expected['claim_sha256'], report=expected['report'], report_sha256=link['sha256'],
                 delivery_root=opened['delivery_root'], ticket_run=opened['ticket_run'], worktree=opened['worktree'],
                 record_sha256=hashlib.sha256(Path(opened['record']).read_bytes()).hexdigest(),
                 ticket_run_sha256=hashlib.sha256(brief_raw).hexdigest())
    require_same_handoff(entry, links)
    return checked, links, narrative


def _accepted(root, ticket):
    return _journal(SimpleNamespace(root=root, action='reconcile', ticket=ticket, attempt=None))['data']


def _journal(args):
    with _ownership(args.root) as (owner, parent, _):
        path = Path(owner['factory_run'])
        if args.action == 'init':
            body = _ticket_submission._handoff_body(args.body)
            if path.exists():
                if _open(path, owner)[1] != body:
                    raise Failure('journal_conflict', 'Existing scope or authority differs')
            else:
                if any(item.name not in LOCK_NAMES and not item.name.startswith(STAGING) for item in path.parent.iterdir()):
                    raise Failure('journal_conflict', 'Existing factory records without an index; reconcile before proceeding')
                fields = dict(journal='factory-v1', run=owner['run'], factory_run=str(path), attempts=[])
                # An unnamed inode dies with the process until linked, then has exactly one name.
                fd = os.open('.', os.O_TMPFILE | os.O_WRONLY, 0o600, dir_fd=parent)
                with os.fdopen(fd, 'w', encoding='utf-8') as output:
                    output.write(render(fields, body))
                    output.flush()
                    os.link(f'/proc/self/fd/{fd}', path.name, dst_dir_fd=parent, follow_symlinks=True)
            return owner

        fields, body, histories = _open(path, owner)
        saved = _saved(args.source) if args.action in ('pin', 'accept') else vars(args)
        ticket = component(saved.get('ticket'))
        history = histories.get(ticket, [])
        attempt = journal_attempt(history, saved['attempt'])
        scope = SimpleNamespace(root=args.root, factory_run=str(path), run=owner['run'], ticket=ticket,
                                attempt=attempt, worktree=None)
        paths = layout('factory', scope.run, ticket, path, '--attempt', attempt)
        with locked(Path(paths['record']).parent):
            if args.action == 'pin':
                pin = _pin(scope, saved, history)
                if pin_appends(history, attempt, pin):
                    fields['attempts'].append(pin)
                    replace(path, fields, body)
                return pin

            entry, digest = handoff_digest(args.action, history, attempt, saved)
            opened = layout('open', paths['record'])
            with locked(Path(opened['delivery_root'])):
                checked, links, narrative = _handoff(scope, entry, opened, digest)
                if args.action == 'reconcile':
                    return checked
                inspection = {**checked['data'], **links, 'body': narrative}
                if args.action == 'inspect':
                    return result(inspection, judgment_required=checked['judgment_required'])
                if saved != inspection:
                    raise Failure('journal_conflict', 'Handoff differs from the inspected original')
                if 'handoff' not in entry:
                    from .execution import require_closed
                    require_closed(entry['dispatch'])
                    entry['handoff'] = links
                    replace(path, fields, body)
                return checked


def register(parser):
    actions = parser.add_subparsers(dest='action', required=True)
    parser.set_defaults(handler=_journal)
    actions.add_parser('init').add_argument('--body', required=True)
    actions.add_parser('pin').add_argument('source', metavar='PREPARATION_JSON')
    for name in ('inspect', 'reconcile'):
        action = actions.add_parser(name)
        action.add_argument('ticket')
        action.add_argument('--attempt', required=True)
    action = actions.add_parser('accept')
    action.add_argument('source', metavar='INSPECTION_JSON')
    action.add_argument('--accept', action='store_true', required=True)
    action = actions.add_parser('resumable')
    action.add_argument('run')
    action.set_defaults(handler=resumable)
