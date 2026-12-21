"""How a BLOCKED ticket handoff pairs with its planning ticket's status (ADR-036).

A BLOCKED handoff before production leaves its ticket Ready and binds the unchanged ticket bytes. After start
the ticket is Blocked. Publication, the coordinator's repair, a reset and resumption all ask this one rule, so
no published handoff can leave its ticket in a status that nothing may resume from.
"""
from ....core import Failure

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


def replay_pairing(report, status, ticket_sha256, inputs_only):
    """Whether an interrupted publication may finish: exactly when its handoff would then resume (ADR-036).

    A report linked before production binds the unchanged Ready ticket (ticket_sha256 is the ticket's digest
    now); one linked after start needs the Blocked ticket. Failure('blocked_status') names the way back.
    """
    if recorded_pairing(report) == PREFLIGHT:
        if status != 'Ready' or report.get('preflight_ticket_sha256') != ticket_sha256 or not inputs_only():
            raise Failure('blocked_status', 'This handoff was linked before production and pairs only with the '
                          f'unchanged Ready ticket its report binds (the ticket is {status}): restore those bytes, '
                          'kept by run init in the coordination history (factory archive inspect RUN), then replay '
                          'assignment block-ticket')
        return
    if blocked_pairing(status, inputs_only) == PREFLIGHT:
        raise Failure('blocked_status', 'Planning ticket is Ready, but this report was published after start')


def linked_handoff(reports):
    """Whether these reports of one owner include its BLOCKED handoff: block-ticket's report naming its outcome."""
    return any(report.get('status') == 'BLOCKED' and report.get('outcome') for report in reports)


def require_open_handoff(target, reports):
    """Refuse to start or resume a ticket whose current owner already linked its BLOCKED handoff (ADR-036).

    reports are the current owner's linked reports. Each pairs with the status the ticket has now, so only a
    replacement owner, after handover, moves the ticket to In Progress again.
    """
    if target == 'In Progress' and linked_handoff(reports):
        raise Failure('blocked_status', 'This owner already linked its BLOCKED handoff, which pairs with the current '
                      'status: finish it with assignment block-ticket. A replacement owner resumes the ticket')


def require_no_further_report(reports):
    """Refuse another report revision from an owner whose BLOCKED handoff is linked: its outcome names that report."""
    if linked_handoff(reports):
        raise Failure('blocked_status', 'This owner already linked its BLOCKED handoff and publishes no further '
                      'report revision; a replacement owner publishes the next one after handover')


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
                      'ticket: restore the ticket bytes its report binds, then run schedule check --resume-journal')
    status = status()
    if status == 'Blocked':
        return False
    if status != 'In Progress':
        raise Failure('invalid_transition', f'Expected the started ticket In Progress or Blocked, not {status}')
    return True
