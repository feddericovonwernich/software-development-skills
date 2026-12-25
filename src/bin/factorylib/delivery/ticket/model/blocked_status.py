"""How a BLOCKED ticket handoff pairs with its planning ticket's status (ADR-036).

A BLOCKED handoff before production leaves its ticket Ready and binds the unchanged ticket bytes. After start
the ticket is Blocked. Publication, the coordinator's repair, a reset and resumption all ask this one rule, so
no published handoff can leave its ticket in a status that nothing may resume from.
"""
from ....core import Failure
from .reports import HANDOFF_FIELDS

PREFLIGHT = 'preflight'
STARTED = 'started'
TRANSITION_FIRST = ('record the blocker in the ticket, then run ticket transition SLUG ID --to Blocked '
                    '--authorize --reason TEXT from the planning checkout before publishing the BLOCKED handoff')


def blocked_pairing(status, inputs_only):
    """The pairing a BLOCKED handoff makes with a ticket in this status: PREFLIGHT or STARTED.

    PREFLIGHT is a Ready ticket whose every linked round is an inputs round (inputs_only() says so); the report
    binds its bytes. STARTED is a Blocked ticket. Any other status pairs with nothing: Failure('blocked_status')
    naming the transition its still-active owner makes first.
    """
    if status == 'Ready' and inputs_only():
        return PREFLIGHT
    if status == 'Blocked':
        return STARTED
    raise Failure('blocked_status', f'A started ticket blocks as Blocked, not {status}: {TRANSITION_FIRST}')


def paired(report, status, ticket_sha256, inputs_only):
    """Whether a linked BLOCKED handoff report pairs with its planning ticket as it recorded (ADR-036).

    The one decision replay and resumption both ask. A report linked before production names its outcome and
    pairs only with the Ready ticket whose bytes it binds (ticket_sha256 is the ticket's digest now), while every
    linked round is an inputs round. One linked after start pairs only with the Blocked ticket.
    """
    if recorded_pairing(report) == PREFLIGHT:
        return bool(status == 'Ready' and report.get('outcome')
                    and report.get('preflight_ticket_sha256') == ticket_sha256 and inputs_only())
    return status == 'Blocked'


def preflight_copy(sha256):
    """The delivery-root name of the Ready ticket bytes a handoff before production binds.

    block-ticket retains them before it publishes the report, so they can be restored after an interruption.
    """
    return f'preflight-ticket-{sha256}.md'


def restore(sha256):
    """How to restore the Ready ticket a handoff before production binds; an earlier build retained no copy."""
    return (f'restore the ticket bytes with SHA-256 {sha256} from {preflight_copy(sha256)} in the delivery root, '
            'which block-ticket retains; a handoff an earlier build published has no such copy, so recover them '
            'from Git or the coordination history (factory archive inspect RUN), or keep the ticket held')


def replay_pairing(report, status, ticket_sha256, inputs_only):
    """Whether an interrupted publication may finish: exactly when its handoff would then resume (paired()).

    Failure('blocked_status') names the way back.
    """
    if paired(report, status, ticket_sha256, inputs_only):
        return
    if recorded_pairing(report) == PREFLIGHT:
        raise Failure('blocked_status', 'This handoff was linked before production and pairs only with the '
                      f'unchanged Ready ticket its report binds (the ticket is {status}): '
                      f'{restore(report.get("preflight_ticket_sha256"))}, then replay assignment block-ticket')
    raise Failure('blocked_status', f'This report was published after start and pairs only with the Blocked ticket, '
                  f'not {status}: {TRANSITION_FIRST}')


def handoff_identity(owner, outcome, claim_sha256):
    """What only block-ticket writes into this owner's BLOCKED handoff report: attempt, dispatch, claim, outcome.

    owner is the current ownership entry, outcome the path its dispatch assigns and claim_sha256 its launch
    claim's digest. None for a standalone owner, which has no dispatch: its BLOCKED reports are never a managed
    handoff. Replay and every guard ask this one identity.
    """
    if not owner.get('dispatch'):
        return None
    return {'attempt': owner['attempt'], 'dispatch': owner['dispatch'], 'dispatch_sha256': owner['sha256'],
            'claim_sha256': claim_sha256, 'outcome': outcome}


def require_generic_report(fields, identity):
    """Refuse a hand-published BLOCKED report of a factory ticket owner that carries handoff fields.

    Only block-ticket writes them, so a report published by hand can neither pass for the handoff nor be
    mistaken for it. A standalone run (identity None) may still link a blocked worker's outcome.
    """
    if identity is not None and fields.get('status') == 'BLOCKED' and fields.keys() & HANDOFF_FIELDS:
        raise Failure('invalid_report', 'A factory ticket owner publishes its BLOCKED handoff with assignment '
                      f'block-ticket; a report published by hand omits {", ".join(sorted(HANDOFF_FIELDS))}')


def linked_handoff(reports, identity):
    """Whether these reports of one owner include its BLOCKED handoff: a report bound to its handoff_identity().

    A matching dispatch with an unreadable current launch claim fails closed (launch_claim_invalid), even
    when the report recorded none. With a readable claim, a report that recorded none is not a handoff;
    a report that recorded a different claim fails closed.
    """
    if identity is None:
        return False
    rest = {key: value for key, value in identity.items() if key != 'claim_sha256'}
    for report in reports:
        if report.get('status') != 'BLOCKED' or any(report.get(key) != value for key, value in rest.items()):
            continue
        if report.get('claim_sha256') == identity['claim_sha256'] is not None:
            return True
        if identity['claim_sha256'] is None or report.get('claim_sha256') is not None:
            raise Failure('launch_claim_invalid', 'A BLOCKED handoff names this dispatch, but its launch claim is '
                          'missing or differs from the one it recorded')
    return False


AFTER_HANDOFF = {'In Progress': 'moves its ticket to In Progress', 'report': 'publishes another report revision',
                 'round': 'registers another round', 'decision': 'records or withdraws a decision',
                 'intake': 'pins its intake'}


def require_no_handoff(reports, identity, action):
    """Refuse what an owner does after linking its BLOCKED handoff (ADR-036): an AFTER_HANDOFF action.

    reports are the current owner's linked reports. The handoff fixes the ticket's status, its report and its
    round boundary, so only a replacement owner, after handover, continues the ticket.
    """
    if linked_handoff(reports, identity):
        raise Failure('blocked_status', f'This owner already linked its BLOCKED handoff and no longer '
                      f'{AFTER_HANDOFF[action]}: finish the handoff with assignment block-ticket; a replacement '
                      'owner continues after handover')


def recorded_pairing(report):
    """The pairing a published BLOCKED report recorded: PREFLIGHT when it binds the Ready ticket's bytes."""
    return PREFLIGHT if 'preflight_ticket_sha256' in report else STARTED


def blocked_status_repair(entry, report, status):
    """Whether reconciling a released owner's accepted BLOCKED handoff moves its ticket In Progress to Blocked.

    entry is the ticket's latest journal pin; report() and status() read the linked report and the planning
    ticket's status, only once the pin has an accepted BLOCKED handoff. Only a started handoff qualifies: False
    when the ticket is already Blocked (nothing to do), True from In Progress; Failure naming the next safe
    action for anything else.
    """
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED':
        raise Failure('execution_held', 'Accept the current BLOCKED handoff with journal inspect and journal accept first')
    report = report()
    if not report or report.get('status') != 'BLOCKED':
        raise Failure('invalid_report', 'Expected the linked BLOCKED report of the accepted handoff')
    if recorded_pairing(report) == PREFLIGHT:
        raise Failure('invalid_resume', 'A handoff blocked before production resumes only on its unchanged Ready '
                      f'ticket: {restore(report["preflight_ticket_sha256"])}, then run schedule check --resume-journal')
    status = status()
    if status == 'Blocked':
        return False
    if status != 'In Progress':
        raise Failure('invalid_transition', f'Expected the started ticket In Progress or Blocked, not {status}')
    return True
