"""Reports: the final verification report revisions.

Blocking: the blocked report and outcome of a factory ticket.
"""
from ....core import Failure


def report_owner(history, number):
    """The ticket orchestrator that owned the delivery when report revision `number` was published."""
    return next(entry['owner'] for entry in reversed(history) if entry['after_reports'] < number)


def ticket_owner(brief):
    """The ticket orchestrator that owns the delivery now: the latest ownership entry, or the original owner."""
    return brief['ownership'][-1]['owner'] if brief.get('ownership') else brief['owner']


def report_index_valid(brief, opened):
    """Whether the brief's report index is a list and the brief is the pinned record, run and ticket's."""
    return isinstance(brief.get('reports', []), list) and not any(
        brief.get(k) != opened[k] for k in ('record', 'run', 'ticket'))


def report_link_valid(link, name):
    """Whether a report index entry links the expected revision file with a digest."""
    return isinstance(link, dict) and link.get('path') == name and isinstance(link.get('sha256'), str)


def report_valid(report, body, opened, owner):
    """Whether a report revision is the pinned delivery's, has a body, its owner as writer and a final status."""
    return not (any(report.get(k) != opened[k] for k in ('record', 'run', 'ticket')) or not body.strip()
                or report.get('writer') != owner or report.get('status') not in ('COMPLETE', 'BLOCKED'))


def report_final(fields, body):
    """Whether a submitted report has a body and a COMPLETE or BLOCKED status."""
    return bool(body.strip()) and fields.get('status') in ('COMPLETE', 'BLOCKED')


def report_closes(fields):
    """Whether a submitted report is BLOCKED, or COMPLETE with revision, checks and a closure manifest SHA-256."""
    closure = str(fields.get('closure_sha256', ''))
    return fields['status'] != 'COMPLETE' or bool(
        len(closure) == 64 and all(c in '0123456789abcdef' for c in closure)
        and fields.get('checks') and fields.get('revision'))


def report_attempt_valid(fields, brief):
    """Whether a COMPLETE report's attempt, if given, is the registered ticket owner's."""
    return fields.get('status') != 'COMPLETE' or not (
        'attempt' in fields and (type(fields['attempt']) is not int or not brief.get('ownership')
                                 or fields['attempt'] != brief['ownership'][-1]['attempt']))


HANDOFF_FIELDS = frozenset({'assignment', 'dispatch', 'dispatch_sha256', 'claim_sha256', 'outcome', 'report',
                            'report_sha256'})


def report_omits_handoff(fields):
    """Whether a COMPLETE report omits the ticket handoff fields submit-ticket derives (HANDOFF_FIELDS)."""
    return fields.get('status') != 'COMPLETE' or not fields.keys() & HANDOFF_FIELDS


def blocked_fields(ticket, evidence, claim_sha256):
    """The fields a blocked report and its ticket outcome share."""
    fields = {key: ticket[key] for key in ('record', 'run', 'ticket', 'dispatch', 'assignment', 'attempt', 'outcome')}
    fields.update(writer=ticket['orchestrator'], dispatch_sha256=ticket['sha256'],
                  claim_sha256=claim_sha256, status='BLOCKED', evidence=evidence)
    return fields


def require_current_blocked(number, links, boundary, rounds):
    """Refuse to republish a blocked report that is no longer the current one."""
    if number != len(links) or boundary != len(rounds):
        raise Failure('invalid_report', 'The blocked report is no longer current')


def require_owner_attempt(owner, attempt):
    """Refuse to block an attempt that is not the current registered one."""
    if owner.get('attempt') != attempt:
        raise Failure('dispatch_identity', 'Expected the current registered ticket attempt')


def require_owner_ticket(ticket, owner):
    """Refuse a ticket dispatch that differs from the active owner record."""
    if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']:
        raise Failure('dispatch_digest', 'Ticket dispatch differs from the active owner record')


def check_blocked_link(report, outcome, body, *, expected, path, link_sha256, report_body):
    """Refuse a ticket outcome that does not match its current blocked report and launch.

    expected() gives the fields both must carry; report_body() reads the linked report's narrative.
    """
    if 'outcome' not in report and 'report_sha256' not in outcome:
        return
    expected = expected()
    if (any(report.get(k) != v or outcome.get(k) != v for k, v in expected.items())
            or report.get('preflight_ticket_sha256') != outcome.get('preflight_ticket_sha256')
            or report.get('decision') != outcome.get('decision')
            or outcome.get('report') != path or outcome.get('report_sha256') != link_sha256
            or body != report_body()):
        raise Failure('invalid_resume', 'Ticket outcome does not match the current blocked report and launch')
