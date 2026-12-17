"""Transfer: whether the writers of a delivery are closed before its ownership moves.

Legacy attestation: an owner's confirmation that historical writers are inactive.
"""
import hashlib
import re

from ....core import Failure


def obstructed(runtime, session):
    """Whether a writer's runtime may still be acting."""
    return runtime in ('working', 'blocked') or (runtime == 'unknown' and bool(session))


def classify_writer(state, runtime, session, settled, *, never_launched=False, instance=None):
    """How a writer stands for transfer: held, released, retired, observed inactive, attested-capable or not launched.

    settled names the runtime states of an agent that finished its turn.
    """
    if never_launched and state == 'legacy':
        return 'not_launched'
    if obstructed(runtime, session):
        return 'held'
    if instance is not None:
        if not (instance == 'live' and runtime in settled
                or instance in ('gone', 'different_boot') and runtime == 'missing'):
            return 'held'
    if state in ('released', 'retired'):
        return state
    if state != 'legacy':
        return 'held'
    if runtime in settled or instance == 'gone':
        return 'observed_inactive'
    if runtime == 'missing' or runtime == 'unknown' and not session:
        return 'legacy_unknown'
    return 'held'


def writers_closed(writers, review_approvals):
    """Whether no writer is held; a review restart can resolve only its approved predecessor, never transfer."""
    return all(state != 'held' and (state != 'legacy_unknown' or dispatch in review_approvals)
               for dispatch, state in writers.items())


def require_blocked_handoff(entry, questions):
    """Refuse a transfer without an accepted BLOCKED handoff and with unresolved questions. questions() lists them."""
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED' or questions():
        raise Failure('execution_held', 'Expected accepted BLOCKED handoff and no unresolved questions')


def require_transferable_delivery(delivery):
    """Refuse a transfer while originals, retries, effects or worker publications are unresolved."""
    if (delivery.get('report_status') != 'BLOCKED' or delivery['violations'] or delivery['pending_retries']):
        raise Failure('execution_held', 'Reconcile all originals, pending retries and external effects')
    for row in delivery['workers']:
        if row['publication'] not in ('accepted', 'retired'):
            raise Failure('execution_held', 'Unresolved worker publication')


def transfer_action(writers):
    """Whether a transfer may proceed, must hold, or needs an owner's legacy attestation."""
    action = 'hold' if 'held' in writers.values() else 'proceed'
    if action == 'proceed' and 'legacy_unknown' in writers.values():
        action = 'request_legacy'
    return action


def handoff_entry(history, attempt):
    """The journal pin of the handoff an attempt transfers."""
    if not 1 <= attempt <= len(history):
        raise Failure('execution_held', 'No current handoff for this attempt')
    return history[attempt - 1]


def owner_entry(history, attempt):
    """The journal pin of the current managed delivery owner."""
    if not history or not attempt or len(history) not in (attempt, attempt + 1):
        raise Failure('execution_held', 'No matching managed delivery owner')
    return history[attempt - 1]


def require_historical_closure(digests, fields):
    """Refuse a historical launch with neither a settlement nor a verified publication."""
    if 'settlement' not in digests and ('outcome' not in digests or 'orchestrator' not in fields and 'receipt' not in digests):
        raise Failure('legacy_invalid', 'No historical settlement or verified publication')


def legacy_writers(decision):
    """The writers an owner must attest, when a transfer waits only on historical inactivity gaps."""
    if decision['action'] != 'request_legacy':
        raise Failure('legacy_held', 'Only verified historical inactivity gaps can be attested')
    return [d for d, state in decision['writers'].items() if state == 'legacy_unknown']


def require_scheduled_delivery(opened, owner, root):
    """Refuse a legacy decision outside the scheduled delivery and planning owner."""
    if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != root:
        raise Failure('legacy_invalid', 'Use the scheduled delivery and planning owner')


def require_unchanged_request(request, state):
    """Refuse a legacy decision whose inventory or delivery changed since it was requested."""
    if any(request.get(k) != v for k, v in state.items()):
        raise Failure('legacy_stale', 'Historical inventory or delivery changed; request a new decision')


def check_session_header(header, planning, kind, name):
    """Refuse an owner session whose header is not the scheduling owner's original planning session."""
    if (not isinstance(header, dict) or header.get('type') != 'session' or header.get('cwd') != planning
            or not header.get('id') or kind == 'id' and header['id'] != name):
        raise Failure('reset_held', 'Owner session identity changed')


def owner_approval(entries, form, *, field, label, session):
    """The owner's affirmative answer to this exact native ask form, or why there is none.

    Trusts only the native ask call and its matching result in the owner session: a tool argument,
    chat message, copied response or environment flag is not a decision. entries yields
    (raw line, entry) pairs of the session.
    """
    call = approval = None
    for raw, entry in entries:
        try:
            message = entry.get('message', {})  # None: the line is not JSON
        except AttributeError as exc:
            raise Failure('reset_held', 'Reconcile incomplete coordinator session') from exc
        if message.get('role') == 'assistant':
            for part in message.get('content', []):
                if (part.get('type') == 'toolCall' and part.get('name') == 'ask'
                        and part.get('arguments', {}).get('html') == form):
                    if call:
                        raise Failure('reset_held', 'Multiple approval submissions; request a fresh decision')
                    call = part.get('id')
        if not call or message.get('role') != 'toolResult' or message.get('toolCallId') != call:
            continue
        if approval:
            raise Failure('reset_held', 'Conflicting approval results; request a fresh decision')
        answers = (message.get('details') or {}).get('answers') or []
        if (message.get('toolName') != 'ask' or message.get('isError') is not False or len(answers) != 1
                or answers[0].get('name') != field or answers[0].get('answer') != label
                or not any(part.get('type') == 'text' and re.fullmatch(
                    r'User answers:\s*\{\s*"' + field + r'"\s*:\s*"approve"\s*\}\s*', part.get('text', ''))
                           for part in message.get('content', []))):
            raise Failure('reset_denied', 'No affirmative owner decision; keep blocked')
        approval = dict(session=session, call=call, result=hashlib.sha256(raw.rstrip(b'\n')).hexdigest())
    if approval is None:
        raise Failure('approval_required', 'Use the exact returned form in the scheduling owner’s native ask tool')
    return approval
