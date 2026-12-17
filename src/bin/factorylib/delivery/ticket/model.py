"""Ticket-wide rules. Pure: records and observations in, decisions out."""


def effects_unknown(holds):
    """Whether an external effect of this delivery may have happened unobserved (ADR-005).

    The ticket must reconcile it before work continues, and may be blocked meanwhile: like an
    uncertain_effects impediment, it is a safe stop that needs no separate --decision.
    """
    return any(hold['state'] == 'unknown' for hold in holds)
