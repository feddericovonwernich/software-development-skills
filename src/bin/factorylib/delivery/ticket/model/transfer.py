"""Transfer: whether the writers of a delivery are closed before its ownership moves.

Legacy attestation: an owner's confirmation that historical writers are inactive.
"""
import hashlib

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


def require_returned_asks(entries, key, returned):
    """Refuse a request whose native asks were not exactly the returned ones, each once and in order.

    entries are those of `owner_approval`. An ask belongs to the request when it carries its key, so a page that somebody edited
    counts too. Where a harness shows the choices apart from the form, its adapter reports the whole question as `asked`.
    """
    def plain(ask):
        return dict(ask, multiSelect=ask.get('multiSelect') or False) if isinstance(ask, dict) else ask
    made = [plain(ask) for _, entry in entries if entry is not None
            for ask in entry.get('asked', [form for _, form in entry['asks']]) if key in str(ask)]
    if made != returned:
        if made == returned[:len(made)]:
            raise Failure('approval_required', f'The owner was asked {len(made)} of {len(returned)} pages')
        raise Failure('reset_held', 'What the owner was asked is not what the factory returned, each page once and in order; make a new request')


def _labels(ask):
    options = ask.get('options')
    return [option.get('label') if isinstance(option, dict) else None for option in options] if isinstance(options, list) else None


def require_one_answerer(approvals):
    """Whether the delegate answered every page of a request; refused when the owner answered some and the delegate others."""
    found = {bool(approval.get('delegate')) for approval in approvals}
    if len(found) != 1:
        raise Failure('reset_held', 'The owner and the delegate each answered some of the pages; make a new request for one of them')
    return found.pop()


def owner_approval(entries, form, *, field, label, session, delegate=None, choices=None):
    """The owner's affirmative answer to this exact native ask form, or why there is none.

    Trusts only the native ask call and its matching result in the owner session: a tool argument,
    chat message, copied response or environment flag is not a decision. entries yields
    (raw line, entry) pairs of the session, each entry as the session's harness adapter reads it
    (runtime.approval_entries): None for a line that is not an entry, otherwise its native asks
    `(call, form)` and results `{call, ok, answers: [(question, label)], confirmed: {question}}`.
    The one answer must be to the form's question, which a harness names by the form's field or by
    the form itself, and confirmed as approving. delegate: the label of the delegate's own choice, where the form has one; the
    approval then says `delegate`. Whether that counts is Delegation's to say. choices: the labels of the form, which a harness that
    shows them apart from it must have shown, so that nobody is left without their own.
    """
    call = approval = None
    for raw, entry in entries:
        if entry is None:
            raise Failure('reset_held', 'Reconcile incomplete coordinator session')
        for index, (ask, asked) in enumerate(entry['asks']):
            if asked == form:
                if call:
                    raise Failure('reset_held', 'Multiple approval submissions; request a fresh decision')
                if choices and 'asked' in entry and _labels(entry['asked'][index]) != choices:
                    raise Failure('reset_held', 'The choices that were shown are not those of the form; make a new request')
                call = ask
        for result in entry['results']:
            if not call or result['call'] != call:
                continue
            if approval:
                raise Failure('reset_held', 'Conflicting approval results; request a fresh decision')
            answers = result['answers']
            one = result['ok'] and len(answers) == 1 and answers[0][0] in (field, form)
            by_delegate = bool(one and delegate and answers[0][1] == delegate and answers[0][0] in result.get('delegated', ()))
            if not by_delegate and not (one and answers[0][1] == label and answers[0][0] in result['confirmed']):
                raise Failure('reset_denied', 'No affirmative owner decision; keep blocked')
            approval = dict(session=session, call=call, result=hashlib.sha256(raw.rstrip(b'\n')).hexdigest(),
                            **(dict(delegate=True) if by_delegate else {}))
    if approval is None:
        raise Failure('approval_required', 'Use the exact returned form in the scheduling owner’s native ask tool')
    return approval
