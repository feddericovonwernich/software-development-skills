"""Ticket-wide rules. Pure: records and observations in, decisions out."""


def effects_unknown(holds):
    """Whether an external effect of this delivery may have happened unobserved (ADR-005).

    The ticket must reconcile it before work continues, and may be blocked meanwhile: like an
    uncertain_effects impediment, it is a safe stop that needs no separate --decision.
    """
    return any(hold['state'] == 'unknown' for hold in holds)


def closed(report, links, rounds):
    """Whether verification closed the ticket (ADR-008).

    The current report is a closure (COMPLETE with a closure manifest) published after the last
    round. A later round reopens the ticket, and its objectives answer again.
    """
    return bool(report and report.get('status') == 'COMPLETE' and report.get('closure_sha256')
                and links and links[-1].get('after_rounds') == len(rounds))


# Moved from cli/artifact.py: the final verification report revisions.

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


def report_omits_handoff(fields):
    """Whether a COMPLETE report omits the ticket handoff fields submit-ticket derives."""
    return fields.get('status') != 'COMPLETE' or not fields.keys() & {
        'assignment', 'dispatch', 'dispatch_sha256', 'claim_sha256', 'outcome', 'report', 'report_sha256'}
