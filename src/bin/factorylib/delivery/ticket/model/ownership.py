"""Ownership: ticket dispatches, their owners and the ticket's ownership history."""
import re

from ....core import Failure, component
from .blocked_status import PREFLIGHT, STARTED, blocked_pairing, recorded_pairing


ORCHESTRATOR_NAME = re.compile(r'[a-z][a-z0-9_-]{0,31}')
TICKET_DISPATCH = re.compile(r'ticket-dispatch(?:-([0-9]{2,}))?\.md')


def orchestrator(fields):
    """The ticket orchestrator a dispatch names, distinct from the dispatch's author."""
    writer = component(fields.get('writer'))
    owner = component(fields.get('orchestrator'))
    if writer == owner:
        raise Failure('dispatch_identity', 'Dispatch author and ticket orchestrator must be distinct')
    return owner


def ticket_dispatch_attempt(name):
    """The attempt a ticket dispatch file name records, or None when it is no ticket dispatch."""
    match = TICKET_DISPATCH.fullmatch(name)
    return int(match.group(1) or 1) if match else None


def require_dispatch_pin(fields, run, ticket, attempt):
    """Refuse a ticket dispatch whose identity differs from its pinned path."""
    if fields.get('run') != run or fields.get('ticket') != ticket or fields.get('attempt') != attempt:
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its pinned path')


def ticket_claim(ticket, name, digest):
    """The launch claim of a ticket attempt: its dispatch identity, attempt and feedback, its owner and digest (ADR-013).

    The first reservation writes it; submission, blocking, continuity and reconciliation expect exactly it.
    """
    claim = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'feedback')}
    claim.update(name=name, dispatch_sha256=digest)
    return claim


def launch_claim(data, expected=None):
    """Whether a parsed launch claim is uncertain, or differs from the expected claim when one is given."""
    if not isinstance(data, dict) or data.get('state') == 'unknown' or data.get('status') == 'unknown':
        return True
    if expected is None:
        return False
    return bool(data.keys() - expected.keys() - {'feedback', 'execution_id', 'generation'}) or any(
        data.get(k) != v or type(data[k]) is not type(v) for k, v in expected.items()
        if k not in ('assignment', 'attempt', 'dispatch_sha256', 'feedback') or k in data)


def require_orchestrator_name(name):
    """Refuse a ticket orchestrator that is not a valid Herdr name."""
    if not ORCHESTRATOR_NAME.fullmatch(name):
        raise Failure('dispatch_identity', 'Expected a valid Herdr orchestrator name')


def require_markdown(body, message, code='invalid_body'):
    """A note body: nonempty Markdown without frontmatter or control characters (ADR-014).

    The one rule for every note a ticket owner writes: the brief, the handoff, the verification
    narrative and the blocked report. Each surface keeps its own failure code and message.
    """
    content = body.lstrip('\ufeff \t\n')
    if not content.strip() or content.splitlines()[0].strip() == '---' or re.search(r'[\x00-\x08\x0b-\x1f\x7f]', body):
        raise Failure(code, message)
    return body


def blocked_reconciliation(saved):
    """The reconciled claimed BLOCKED handoff a replacement must start from."""
    prior = saved.get('data') if isinstance(saved, dict) else None
    if (not isinstance(prior, dict) or saved.get('ok') is not True or saved.get('violations') != []
            or prior.get('status') != 'matched_outcome' or prior.get('outcome_status') != 'BLOCKED'
            or prior.get('launch_claim_present') is not True or type(prior.get('attempt')) is not int
            or not prior.get('dispatch_sha256') or not prior.get('outcome_sha256')):
        raise Failure('invalid_resume', 'Expected saved reconciliation of a claimed BLOCKED handoff')
    return prior


def require_reconciled_ticket(prior, run, ticket, record):
    """Refuse a reconciliation of another factory ticket."""
    if (prior.get('run'), prior.get('ticket'), prior.get('delivery_record')) != (run, ticket, record):
        raise Failure('invalid_resume', 'Reconciliation differs from this factory ticket')


def require_distinct_replacement(name, previous, assignment, attempt, dispatches):
    """Refuse a replacement that reuses the previous orchestrator or another attempt's assignment.

    dispatches() lists the ticket's dispatches as (attempt, path, fields, assignment, ...) rows.
    """
    if (name == previous['orchestrator'] or
            any(row[3] == assignment and row[0] != attempt for row in dispatches())):
        raise Failure('dispatch_identity', 'Expected a distinct replacement assignment and orchestrator')


def check_dispatch_refs(fields):
    """Refuse a ticket dispatch without a valid branch and base."""
    for key in ('branch', 'base'):
        value = fields.get(key)
        if (not isinstance(value, str) or not value.strip() or value != value.strip() or
                any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise Failure('dispatch_identity', f'Ticket dispatch requires a valid {key}')


def require_dispatch_identity(fields, identity, dispatch):
    """Refuse a ticket dispatch whose identity differs from its factory paths."""
    if (type(fields.get('attempt')) is not int or
            any(fields.get(key) != value for key, value in identity.items()) or
            ('dispatch' in fields and fields['dispatch'] != dispatch)):
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its factory paths')


def require_preserved_refs(fields, original):
    """Refuse a replacement that changes the original repository, branch or base."""
    if any(fields[key] != original.get(key) for key in ('repository', 'branch', 'base')):
        raise Failure('dispatch_identity', 'Replacement must preserve the original repository, branch and base')


def require_no_answer_binding(fields):
    """Refuse an answer binding on a first ticket dispatch: only a replacement can bind one."""
    if 'answer_binding' in fields:
        raise Failure('dispatch_identity', 'Only a replacement dispatch can bind an answer')


def recorded_ownership(brief):
    """The brief's ownership history and whether it is standalone, owned by its original owner alone."""
    history = brief.get('ownership', [])
    reports = brief.get('reports', [])
    if not isinstance(history, list) or not isinstance(reports, list) or not brief.get('owner'):
        raise Failure('invalid_brief', 'Invalid ownership or report history')
    if not history:
        return [{'owner': brief['owner'], 'after_reports': 0}], True
    return history, False


def ownership_step(entry, attempt, boundary, reports, factory_run):
    """The attempt and report boundary of the next ownership entry, which must advance both in order."""
    if (not factory_run or not isinstance(entry, dict) or type(entry.get('attempt')) is not int
            or entry['attempt'] <= attempt or type(entry.get('after_reports')) is not int
            or not boundary <= entry['after_reports'] <= len(reports)):
        raise Failure('invalid_brief', 'Invalid ownership sequence')
    return entry['attempt'], entry['after_reports']


def require_owner_dispatch(entry, fields, attempt, opened, outcome):
    """Refuse an ownership entry that conflicts with its ticket dispatch."""
    if (entry.get('owner') != orchestrator(fields) or fields.get('attempt') != attempt
            or any(fields.get(k) != opened[k] for k in ('run', 'ticket', 'factory_run', 'record'))
            or fields.get('outcome') != outcome):
        raise Failure('dispatch_identity', 'Ticket ownership conflicts with its assignment')
    if 'answer_binding' in fields and attempt == 1:
        raise Failure('dispatch_identity', 'Only a replacement dispatch can bind an answer')


def require_original_owner(history, brief):
    """Refuse an ownership history whose first owner is not the brief's original owner."""
    if history[0]['owner'] != brief['owner'] or history[0]['after_reports'] != 0:
        raise Failure('invalid_brief', 'Original ticket owner changed')


def require_pinned_ticket_dispatch(fields, run, ticket, attempt, factory_run, record, outcome):
    """Refuse a retained ticket dispatch whose identity differs from its pinned path."""
    if (fields.get('run') != run or fields.get('ticket') != ticket or
            type(fields.get('attempt')) is not int or fields['attempt'] != attempt or
            fields.get('factory_run') != factory_run or
            fields.get('record') != record or fields.get('outcome') != outcome):
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its pinned path')


def ticket_outcome_matches(fields, identity, record, writer):
    """Whether a ticket outcome is a COMPLETE or BLOCKED original of its dispatch's writer."""
    outcome_writer = component(fields.get('writer'))
    return not (type(fields.get('attempt')) is not int or fields.get('status') not in ('COMPLETE', 'BLOCKED')
                or fields.get('record', record) != record
                or any(fields.get(key) != value for key, value in identity.items()) or outcome_writer != writer)


def require_current_scope(attempts, owner, replacement, claims, outcomes):
    """Refuse a stale or ambiguous ticket assignment: the latest dispatch must be this owner's or its replacement's.

    claims and outcomes are the launch claim and outcome file names found beside the dispatches.
    """
    latest = owner['attempt']
    if replacement:
        latest += 1
        if replacement['attempt'] != latest or replacement['orchestrator'] == owner['owner']:
            raise Failure('invalid_resume', 'Expected a distinct replacement on the next attempt')
    expected_claims = {row[1].name + '.launch.json' for row in attempts}
    expected_outcomes = {row[5]['outcome'].rpartition('/')[2] for row in attempts if row[0] <= owner['attempt']}
    if (max((row[0] for row in attempts), default=0) != latest or len({row[3] for row in attempts}) != len(attempts)
            or any(name not in expected_claims for name in claims)
            or any(name not in expected_outcomes for name in outcomes)):
        raise Failure('invalid_resume', 'Stale or ambiguous ticket assignment')


def require_active_ticket(ticket, owner, outcome_exists):
    """Refuse a ticket that is not the owner's current, unpublished dispatch."""
    if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner'] or outcome_exists:
        raise Failure('dispatch_identity', 'Reconcile the original ticket outcome and settle outstanding dispatches')


def require_blocked_run(ok, data, brief):
    """Refuse to resume a run that is not reconciled with a current owner and BLOCKED report."""
    owner = data['ownership'][-1]
    report = data['report']
    if (not ok or not data['planning'] or not report or report['status'] != 'BLOCKED'
            or report['writer'] != owner['owner'] or 'attempt' not in owner
            or len(brief['reports']) <= owner['after_reports']
            or brief['reports'][-1].get('after_rounds') != len(data['rounds'])
            or any(a['launchState'] not in ('accepted', 'settled')
                   for r in data['rounds'] for a in r['assignments'])):
        raise Failure('invalid_resume', 'Expected a reconciled run with a current owner and BLOCKED report')
    return owner, report


def require_resumable_status(status, expected_status, report, ticket_sha256, inputs_only):
    """Refuse to resume unless the planning ticket pairs with the blocked report as it recorded (ADR-036).

    The pairing is blocked_pairing's: Blocked after start, or Ready, unchanged and blocked before production.
    inputs_only() says whether every linked round is an inputs round.
    """
    if expected_status is not None and status != expected_status:
        raise Failure('invalid_resume', 'Scheduling status differs from the pinned planning ticket')
    try:
        pairing = blocked_pairing(status, inputs_only)
    except Failure:
        pairing = None
    if status == 'Ready':
        if (pairing != PREFLIGHT or report.get('preflight_ticket_sha256') != ticket_sha256
                or not report.get('outcome')):
            raise Failure('invalid_resume', 'Expected an unchanged Ready ticket blocked before production')
    elif pairing != STARTED or recorded_pairing(report) != STARTED:
        hint = ('; the coordinator reconciles a released owner\'s accepted BLOCKED handoff with '
                'ticket reconcile-blocked SLUG ID --authorize --reason TEXT') if status == 'In Progress' else ''
        raise Failure('invalid_resume', f'Planning status differs from the blocked handoff{hint}')


def require_matched_blocked(matched, reconciliation, report):
    """Refuse a resume whose original launch and BLOCKED outcome no longer match the reconciled handoff."""
    if (not matched['ok'] or not matched['data']['launch_claim_present']
            or matched['data'].get('outcome_status') != 'BLOCKED'):
        raise Failure('invalid_resume', 'Expected the original launch claim and matched BLOCKED outcome')
    if reconciliation is not None and (matched['data'] != reconciliation or 'outcome' not in report):
        raise Failure('invalid_resume', 'Expected the same reconciled handoff and linked blocked report')


def require_completed_report(report, owner, links, rounds):
    """Refuse a ticket submission without settled work and the owner's current COMPLETE closure report."""
    if (not report or report['status'] != 'COMPLETE' or report['writer'] != owner['owner']
            or len(links) <= owner['after_reports'] or links[-1].get('after_rounds') != len(rounds)
            or not re.fullmatch(r'[0-9a-f]{64}', str(report.get('closure_sha256', '')))
            or any(a['launchState'] not in ('accepted', 'settled')
                   for r in rounds for a in r['assignments'])):
        raise Failure('invalid_report', 'Expected settled work and a current COMPLETE report; use block-ticket for blockers')


def require_done_ticket(ticket, link):
    """Refuse a submission before the authorized Done transition on this exact report."""
    if ticket.get('status') != 'Done':
        raise Failure('invalid_ticket', 'Complete the authorized planning ticket transition before submitting')
    if ticket.get('verificationReportSha256') != link['sha256']:
        raise Failure('invalid_report', 'The current report differs from the report that authorized Done')


def require_assigned_closure(verified, record, link):
    """Refuse a closure that does not match the assigned record and report."""
    if verified['record'] != record or verified['report_sha256'] != link['sha256']:
        raise Failure('invalid_report', 'Closure does not match the assigned report')


def require_owner_process(env, owner, ticket):
    """Refuse a process that is not the active ticket owner (ADR-014).

    The owner is the ticket orchestrator launched under the owner's name for the ticket's
    assignment, the owner's attempt and the ticket's dispatch. A process launched for another
    dispatch is not the owner; one whose environment names no dispatch is judged by the rest.
    """
    if (env.get('SOFTWARE_FACTORY_COMPONENT') != 'ticket_orchestrator'
            or env.get('SOFTWARE_FACTORY_WORKER_NAME') != owner['owner']
            or env.get('SOFTWARE_FACTORY_ASSIGNMENT_ID') != ticket['assignment']
            or env.get('SOFTWARE_FACTORY_ATTEMPT', '1') != str(owner['attempt'])
            or env.get('SOFTWARE_FACTORY_DISPATCH', ticket['dispatch']) != ticket['dispatch']):
        raise Failure('dispatch_identity', 'Expected the active ticket owner, assignment and attempt')


def require_ticket_owner(ticket, owner, env):
    """Refuse a submission unless the ticket is the owner's and the caller is its owner process."""
    if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']:
        raise Failure('dispatch_identity', 'Expected the active ticket owner, assignment and attempt')
    require_owner_process(env, owner, ticket)


def require_report_fields(report, fields):
    """Refuse a report that conflicts with the ticket outcome it backs."""
    if any(key in report and (type(report[key]) is not type(value) or report[key] != value)
           for key, value in fields.items()):
        raise Failure('invalid_report', 'Report conflicts with the assigned ticket outcome')
