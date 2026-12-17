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
