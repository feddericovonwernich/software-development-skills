"""Continuity: the observed state of a delivery and its ticket."""


def delivery_state(pending, violations, coordinator, workers, settled):
    """A delivery's state from its questions, violations, coordinator and workers."""
    if pending or 'effect_unknown' in violations or coordinator == 'blocked' or any(w['state'] == 'blocked' for w in workers):
        return 'blocked'
    if violations - {'outcome_missing', 'incomplete_publication'} or any(w['state'] == 'unknown' for w in workers):
        return 'unknown'
    if any(w.get('action') for w in workers):
        return 'attention'
    if any(w['state'] == 'working' for w in workers):
        return 'waiting'
    if coordinator == 'working':
        return 'working'
    return 'idle' if coordinator in settled else coordinator


def offers_wakes(state, coordinator, workers, settled):
    """Whether workers may keep their wake offers: a settled coordinator's attention, with no worker interrupted or missing."""
    return not (state != 'attention' or coordinator not in settled
                or any(w['state'] in ('interrupted', 'missing') for w in workers))


def ticket_handoff_state(accepted, status):
    """A ticket's state and next action once its outcome is published."""
    if accepted:
        return ('done' if status == 'COMPLETE' else 'blocked'), None
    return 'handoff_ready', 'inspect_ticket_handoff'


def ticket_state(state, coordinator, settled):
    """A ticket's state and next action from its unpublished delivery's state and its coordinator."""
    if state in ('blocked', 'waiting', 'unknown') or coordinator in ('blocked', 'working', 'unknown'):
        return (state if state in ('blocked', 'waiting', 'unknown') else coordinator), None
    if coordinator in (*settled, 'missing'):
        return ('interrupted' if coordinator == 'missing' else 'idle'), 'reconcile_same_pin'
    return 'unknown', None
