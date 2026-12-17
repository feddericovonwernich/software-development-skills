"""Coordinator-owned dispatch pins and explicitly accepted ticket handoffs."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from ..cli import assignment
from ..handoffs._blocked import _fields, validate_blocked_link
from .._layout import layout
from .._records import render
from ..handoffs.artifact import _read_json, current_report
from ..core import Failure, component, result
from .ticket import read_brief, read_journal, read_ticket_dispatch, read_ticket_outcome
from .round import locked, replace
from .schedule import _ownership


def _saved(path):
    saved = _read_json(path)
    if (not isinstance(saved, dict) or saved.get('ok') is not True or saved.get('violations') != []
            or not isinstance(saved.get('data'), dict) or type(saved['data'].get('attempt')) is not int):
        raise Failure('invalid_journal_input', 'Expected a saved successful factory result for one attempt')
    return saved['data']


def _open(path, owner, *, allow_legacy=False):
    if not path.is_file() or path.stat().st_nlink != 1:
        raise Failure('invalid_journal', 'Expected a single coordinator journal; never recreate a missing index')
    raw = path.read_bytes()
    if allow_legacy and raw.partition(b'\n')[0].strip() in (b'# Factory run', b'round-first-v1', b'Layout: round-first-v1'):
        return None
    fields, body = read_journal(path, raw=raw)
    if (fields.get('journal') != 'factory-v1' or fields.get('run') != owner['run']
            or fields.get('factory_run') != str(path) or not body.strip() or not isinstance(fields.get('attempts'), list)):
        raise Failure('invalid_journal', 'Not this run’s managed journal; preserve prior indexes unchanged')
    histories = {}
    for entry in fields['attempts']:
        if not isinstance(entry, dict):
            raise Failure('invalid_journal', 'Expected a dispatch pin')
        ticket = component(entry.get('ticket'))
        history = histories.setdefault(ticket, [])
        if (type(entry.get('attempt')) is not int or entry['attempt'] != len(history) + 1
                or not entry.get('dispatch_sha256') or not isinstance(entry.get('handoff', {}), dict)
                or 'handoff' in entry and not entry['handoff'].get('outcome_sha256')
                or history and history[-1].get('handoff', {}).get('outcome_status') != 'BLOCKED'):
            raise Failure('invalid_journal', 'Conflicting or incomplete attempt history')
        history.append(entry)
    return fields, body, histories


def _pin(scope, saved, history):
    if scope.attempt not in (len(history), len(history) + 1):
        raise Failure('journal_conflict', 'Expected the next attempt or an exact retry')
    ticket = assignment.inspect_ticket(scope)
    if saved != ticket:
        raise Failure('dispatch_digest', 'Dispatch differs from the saved preparation result')
    if (assignment._launch(ticket['dispatch'])[0] or Path(ticket['outcome']).exists()
            or scope.attempt == 1 and Path(ticket['record']).exists()):
        raise Failure('launch_conflict', 'Pin before reservation or launch; reconcile existing work')
    if scope.attempt > 1:
        previous = history[scope.attempt - 2]
        prior = previous.get('handoff', {})
        if (prior.get('outcome_status') != 'BLOCKED' or previous.get('orchestrator') == ticket['orchestrator']
                or read_ticket_dispatch(Path(ticket['dispatch']))[0].get('resume_outcome_sha256') != prior['outcome_sha256']):
            raise Failure('invalid_resume', 'Replacement requires the next attempt on the accepted BLOCKED original')
        prior_scope = SimpleNamespace(**vars(scope))
        prior_scope.attempt = previous['attempt']
        opened = layout('open', ticket['record'])
        with locked(Path(opened['delivery_root'])):
            _handoff(prior_scope, previous, opened, prior['outcome_sha256'], replacement=ticket)
            from ..recovery import _reconcile as writers
            writers.transfer(opened, previous['attempt'])
    ticket['dispatch_sha256'] = ticket.pop('sha256')
    return ticket


def _reconcile(scope, entry, digest):
    checked = assignment.reconcile_ticket(SimpleNamespace(**vars(scope), require_claim=True,
                                           dispatch_sha256=entry['dispatch_sha256'], outcome_sha256=digest))
    data = checked['data']
    if not checked['ok']:
        error = checked['violations'][0]
        raise Failure(error['code'], error['message'])
    if (not digest or data['status'] != 'matched_outcome' or not data['launch_claim_present']
            or data['writer'] != entry.get('orchestrator') or data['delivery_record'] != entry.get('record')
            or any(data[key] != entry.get(key) for key in ('assignment', 'dispatch', 'outcome'))):
        raise Failure('journal_conflict', 'Expected the claimed handoff for the pinned assignment')
    return checked


def _check_pin(ticket, entry):
    pin = dict(ticket)
    pin['dispatch_sha256'] = pin.pop('sha256')
    if pin != {key: value for key, value in entry.items() if key != 'handoff'}:
        raise Failure('dispatch_digest', 'Dispatch differs from the journal pin')


def _check_launch(ticket):
    path = Path(ticket['factory_run'])
    journal = _open(path, ticket, allow_legacy=True)
    if journal is None:
        return
    history = journal[2].get(ticket['ticket'], [])
    if len(history) != ticket['attempt'] or 'handoff' in history[-1]:
        raise Failure('journal_conflict', 'Launch requires the current unsettled dispatch pin')
    _check_pin(ticket, history[-1])


def _handoff(scope, entry, opened, digest, *, replacement=None):
    ticket = assignment._inspect_ticket(scope)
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
    owner = assignment.ownership(opened, brief)[-1]
    if (not report or owner.get('attempt') != scope.attempt or owner.get('sha256') != entry['dispatch_sha256']
            or len(brief['reports']) <= owner['after_reports'] or report['status'] != data['outcome_status']
            or brief['reports'][-1].get('after_rounds') != len(brief['rounds']) or not narrative.strip()):
        raise Failure('invalid_report', 'Expected the active owner’s current linked verification report')
    assignment._current_scope(opened, owner, replacement)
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
    if 'handoff' in entry and entry['handoff'] != links:
        raise Failure('journal_conflict', 'Accepted handoff changed')
    return checked, links, narrative


def _accepted(root, ticket):
    return _journal(SimpleNamespace(root=root, action='reconcile', ticket=ticket, attempt=None))['data']


def _journal(args):
    with _ownership(args.root) as (owner, parent, _):
        path = Path(owner['factory_run'])
        if args.action == 'init':
            body = assignment._handoff_body(args.body)
            if path.exists():
                if _open(path, owner)[1] != body:
                    raise Failure('journal_conflict', 'Existing scope or authority differs')
            else:
                if any(item.name != 'owner.lock' for item in path.parent.iterdir()):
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
        attempt = len(history) if saved['attempt'] is None else assignment._attempt(saved['attempt'])
        if not attempt:
            raise Failure('journal_conflict', 'No retained dispatch for this ticket')
        scope = SimpleNamespace(root=args.root, factory_run=str(path), run=owner['run'], ticket=ticket,
                                attempt=attempt, worktree=None)
        paths = layout('factory', scope.run, ticket, path, '--attempt', attempt)
        with locked(Path(paths['record']).parent):
            if args.action == 'pin':
                pin = _pin(scope, saved, history)
                if len(history) == attempt:
                    if history[-1] != pin:
                        raise Failure('journal_conflict', 'Cannot replace a dispatch pin')
                else:
                    fields['attempts'].append(pin)
                    replace(path, fields, body)
                return pin

            if len(history) != attempt:
                raise Failure('journal_conflict', 'Expected the current pinned attempt')
            entry = history[-1]
            digest = entry.get('handoff', {}).get('outcome_sha256')
            if args.action == 'accept':
                if not saved.get('outcome_sha256'):
                    raise Failure('invalid_journal_input', 'Supply the saved independent inspection')
                digest = saved['outcome_sha256']
            elif args.action == 'reconcile' and not digest:
                raise Failure('journal_conflict', 'No accepted outcome to reconcile')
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
