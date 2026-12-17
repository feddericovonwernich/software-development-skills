"""Journal: the coordinator's dispatch pins and accepted ticket handoffs."""
from ....core import Failure, component


LEGACY_JOURNALS = (b'# Factory run', b'round-first-v1', b'Layout: round-first-v1')


def legacy_journal(raw):
    """Whether a factory index predates managed journals: its first line names the older layout."""
    return raw.partition(b'\n')[0].strip() in LEGACY_JOURNALS


def journal_histories(fields, body, run, path):
    """Each ticket's dispatch pins in this run's managed journal, checked to form one consistent history."""
    if (fields.get('journal') != 'factory-v1' or fields.get('run') != run
            or fields.get('factory_run') != path or not body.strip() or not isinstance(fields.get('attempts'), list)):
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
    return histories


def saved_attempt(saved):
    """The data of a saved successful factory result for one attempt, the only input a journal accepts."""
    if (not isinstance(saved, dict) or saved.get('ok') is not True or saved.get('violations') != []
            or not isinstance(saved.get('data'), dict) or type(saved['data'].get('attempt')) is not int):
        raise Failure('invalid_journal_input', 'Expected a saved successful factory result for one attempt')
    return saved['data']


def attempt_number(value):
    """A ticket attempt number: an integer from 1 to 999999."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise Failure('invalid_attempt', 'Attempt must be a positive integer') from None
    if number < 1 or number > 999999:
        raise Failure('invalid_attempt', 'Attempt must be between 1 and 999999')
    return number


def journal_attempt(history, requested):
    """The attempt a journal operation acts on: the requested one, or the latest pinned."""
    attempt = len(history) if requested is None else attempt_number(requested)
    if not attempt:
        raise Failure('journal_conflict', 'No retained dispatch for this ticket')
    return attempt


def require_next_attempt(attempt, history):
    """Refuse a pin that is neither the next attempt nor an exact retry of the latest."""
    if attempt not in (len(history), len(history) + 1):
        raise Failure('journal_conflict', 'Expected the next attempt or an exact retry')


def require_replacement_resume(previous, ticket, resume_digest):
    """Refuse a replacement pin unless it is a distinct owner resuming the accepted BLOCKED original.

    resume_digest() reads the outcome digest the replacement dispatch resumes.
    """
    prior = previous.get('handoff', {})
    if (prior.get('outcome_status') != 'BLOCKED' or previous.get('orchestrator') == ticket['orchestrator']
            or resume_digest() != prior['outcome_sha256']):
        raise Failure('invalid_resume', 'Replacement requires the next attempt on the accepted BLOCKED original')
    return prior


def pin_appends(history, attempt, pin):
    """Whether a pin is new; an exact retry of the latest pin changes nothing, and any other is refused."""
    if len(history) == attempt:
        if history[-1] != pin:
            raise Failure('journal_conflict', 'Cannot replace a dispatch pin')
        return False
    return True


def check_pin(ticket, entry):
    """Refuse a ticket dispatch that differs from its journal pin."""
    pin = dict(ticket)
    pin['dispatch_sha256'] = pin.pop('sha256')
    if pin != {key: value for key, value in entry.items() if key != 'handoff'}:
        raise Failure('dispatch_digest', 'Dispatch differs from the journal pin')


def require_current_pin(history, attempt):
    """Refuse a launch that is not the current, unsettled pin of its ticket."""
    if len(history) != attempt or 'handoff' in history[-1]:
        raise Failure('journal_conflict', 'Launch requires the current unsettled dispatch pin')


def handoff_digest(action, history, attempt, saved):
    """The pinned entry a handoff operation acts on and the outcome digest it expects, if any."""
    if len(history) != attempt:
        raise Failure('journal_conflict', 'Expected the current pinned attempt')
    entry = history[-1]
    digest = entry.get('handoff', {}).get('outcome_sha256')
    if action == 'accept':
        if not saved.get('outcome_sha256'):
            raise Failure('invalid_journal_input', 'Supply the saved independent inspection')
        digest = saved['outcome_sha256']
    elif action == 'reconcile' and not digest:
        raise Failure('journal_conflict', 'No accepted outcome to reconcile')
    return entry, digest


def require_claimed_handoff(data, entry, digest):
    """Refuse a reconciliation that is not the claimed handoff of the pinned assignment."""
    if (not digest or data['status'] != 'matched_outcome' or not data['launch_claim_present']
            or data['writer'] != entry.get('orchestrator') or data['delivery_record'] != entry.get('record')
            or any(data[key] != entry.get(key) for key in ('assignment', 'dispatch', 'outcome'))):
        raise Failure('journal_conflict', 'Expected the claimed handoff for the pinned assignment')


def require_owner_report(report, owner, attempt, entry, brief, status, narrative):
    """Refuse a ticket handoff not backed by its active owner's current linked verification report."""
    if (not report or owner.get('attempt') != attempt or owner.get('sha256') != entry['dispatch_sha256']
            or len(brief['reports']) <= owner['after_reports'] or report['status'] != status
            or brief['reports'][-1].get('after_rounds') != len(brief['rounds']) or not narrative.strip()):
        raise Failure('invalid_report', 'Expected the active owner’s current linked verification report')


def require_same_handoff(entry, links):
    """Refuse a handoff that differs from the one the journal already accepted."""
    if 'handoff' in entry and entry['handoff'] != links:
        raise Failure('journal_conflict', 'Accepted handoff changed')
