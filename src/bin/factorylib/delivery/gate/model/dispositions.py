"""Dispositions: the coordinator's one recorded judgment of a rejecting verdict, and the route it opens (ADR-017).

The verdict stays the reviewer's. A disposition says what the rejection is about: a disputed timing or scope
on unchanged inputs, a genuine defect of the artifact, an incomplete binding, a missing publication or a
real external hold. It never approves anything.
"""
from ....core import Failure

DISPOSITIONS = ('disputed_timing', 'disputed_scope', 'artifact_defect', 'incomplete_binding', 'missing_publication',
                'external_hold')
DISPUTED = ('disputed_timing', 'disputed_scope')
REJECTING = ('REQUEST_CHANGES', 'BLOCKED')
# How many disputes an equivalence key allows before its next rejection needs the owner's adjudication.
DISPUTE_BOUND = 1
# When the seats of one round disagree on what their rejections are about, the more concrete judgment routes.
_PRIORITY = ('artifact_defect', 'incomplete_binding', 'missing_publication', 'external_hold', *DISPUTED)
_FIELDS = ('verdict_sha256', 'round', 'binding', 'technical_sha256', 'disposition', 'reason', 'finding_refs',
           'decided_by')


def equivalence_key(gate, scope, technical_sha256, binding):
    """Rejections of the same decision on the same artifact and binding, whatever round they came in."""
    return [gate, scope, technical_sha256, binding]


def rejecting(checked):
    """The verdicts whose disposition routes a round. In a checked round a ruling decides on a REQUEST_CHANGES (O12)."""
    return ('BLOCKED',) if checked else REJECTING


def check_disposition(request, verdict, existing, checked=False):
    """The disposition record to keep for this rejecting verdict, refused unless it may be recorded.

    request holds the record's fields; verdict is the accepted verdict ({verdict, status}); existing is the
    record already kept for it, or None. Recording the same disposition again returns it unchanged; a
    different one is refused (original_mismatch).
    """
    if verdict.get('verdict') not in REJECTING:
        raise Failure('disposition_not_rejection', 'Only an accepted rejecting verdict has a disposition')
    if verdict['verdict'] not in rejecting(checked):
        raise Failure('disposition_not_rejection', 'A checker rules on the findings of this round: only a BLOCKED verdict has a disposition')
    if request['disposition'] not in DISPOSITIONS:
        raise Failure('invalid_disposition', f"Use one of {', '.join(DISPOSITIONS)}")
    reason = request['reason']
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 600 or any(
            not char.isprintable() and char != '\n' for char in reason):
        raise Failure('invalid_disposition', 'Give a short plain-text reason (1-600 characters)')
    refs = request['finding_refs']
    if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref.strip() for ref in refs):
        raise Failure('invalid_disposition', 'Finding references must be nonblank')
    record = {key: request[key] for key in _FIELDS}
    record['reason'] = reason.strip()
    if request.get('question'):
        record['question'] = request['question']
    if existing is not None:
        if existing != record:
            raise Failure('original_mismatch', 'This rejection already has a different recorded disposition')
        return existing
    return record


def current_disposition(records):
    """The disposition that routes a round's current rejection: None while any rejecting seat has none."""
    if not records or any(record is None for record in records):
        return None
    return min((record['disposition'] for record in records), key=_PRIORITY.index)


def dispute_count(rejections, key):
    """How many rejections on this equivalence key were disputed. rejections: [{key, disposition}], in order."""
    return sum(1 for item in rejections if item['key'] == key and item['disposition'] in DISPUTED)


def prior_disputes(rejections, index, key):
    """How many disputes on key the rejection at index comes after: those of earlier rounds and of its own seat's
    earlier attempts. Its peer's verdict in the same round is concurrent. rejections: [{key, disposition, round, role}].
    """
    item = rejections[index]
    return dispute_count([other for other in rejections[:index]
                          if other.get('round') != item.get('round') or other.get('role') == item.get('role')], key)


def open_disputes(rejections, index, key):
    """The disputes the rejection at index is bound by: its prior_disputes while it has no new judgment (untriaged or
    disputed itself), else none. Admission and the review status both ask it, per rejection."""
    item = rejections[index]
    if item['key'] != key or item['disposition'] not in (None, *DISPUTED):
        return 0
    return prior_disputes(rejections, index, key)


def dispute_bound_reached(rejections, key):
    """Whether a rejection on this key came after the bound of disputes on it, without a new judgment.

    Such a rejection needs the owner's adjudication, never another review of the same artifact and binding. Its
    disputes are counted as the review status counts them (prior_disputes).
    """
    return any(open_disputes(rejections, index, key) >= DISPUTE_BOUND for index in range(len(rejections)))


def check_dispute_bound(rejections, key):
    """Refuse another reviewer for a decision whose disputes reached the bound (dispute_bound)."""
    if dispute_bound_reached(rejections, key):
        raise Failure('dispute_bound', 'A repeated rejection after a dispute needs the owner to adjudicate it, '
                                       'not another review of the same artifact and binding')


def rejection_route(disposition, facts):
    """The next action for the current rejection of a round, from its disposition (None: untriaged).

    facts: record, round (path), number, binding, roles (the rejecting seats), attempts ({role: next
    attempt}), disputes (disputes earlier on its equivalence key), live (the contextual route's continuation
    of a live A, or None) and question (the recorded owner question, if any). Returns the next action
    {action, actor, canBlock, reason, command} with disputed and disposition, so another rule can ask
    whether the current rejection is disputed.
    """
    record, link, roles = facts['record'], facts['round'], facts['roles']
    disputed = disposition in DISPUTED

    def route(action, actor, reason, command=None, can_block=False):
        return dict(action=action, actor=actor, canBlock=can_block, reason=reason, command=command,
                    disposition=disposition, disputed=disputed)

    if disposition is None or disputed:
        if facts['disputes'] >= DISPUTE_BOUND:
            return route('adjudicate', 'owner', 'The same artifact and binding were rejected again after a dispute. '
                         'The owner adjudicates; block with the decision. Do not request another review '
                         'of this binding; bind the owner\'s answer in a new round.',
                         ['assignment', 'block-ticket', record, '--decision', 'DECISION'], can_block=True)
    if disposition is None:
        return route('triage', 'coordinator', f"Record the disposition of the rejecting verdict of {', '.join(roles)} "
                     'with review dispose; the verdict stands until then.',
                     ['review', 'dispose', link, '--assignment', 'ASSIGNMENT', '--attempt', 'ATTEMPT',
                      '--disposition', 'DISPOSITION', '--reason', 'REASON'])
    if disputed:
        live = facts.get('live')
        if live:
            number = max(facts['number'], live['previous_round']) + 1
            return dict(route('open_round', 'coordinator', (
                f"Disputed on unchanged inputs, and the original contextual reviewer is live. Create round {number} on "
                f"the same binding, prepare contextual-a there (the factory names it {live['predecessor']}) with a new assignment, and a "
                'fresh-b review.'), ['round', 'create', record, 'GATE', str(number), '--binding', facts['binding']]),
                nextRound=number, binding=facts['binding'], writer=live['predecessor'],
                excludeAssignments=[live['previous_assignment']], seats=['contextual-a', 'fresh-b'])
        role = roles[0]
        return route('rereview', 'coordinator', (
            f"Disputed on unchanged inputs: ask {', '.join(roles)} again on the same binding with the dispute's "
            'reason. Never treat the dispute as approval.'),
            ['dispatch', 'prepare', link, role, '--attempt', str(facts['attempts'][role]), '--prerequisite',
             facts.get('prerequisite') or 'PREREQUISITE'])
    if disposition == 'artifact_defect':
        return route('correct', 'coordinator', 'Dispatch the author or fixer to correct the artifact with the original '
                     'findings; the corrected artifact needs a new binding and both reviews.')
    if disposition == 'incomplete_binding':
        return route('rebind', 'coordinator', 'Bind the missing retained inputs in a new round; do not copy or invent evidence.',
                     ['round', 'create', record, 'GATE', str(facts['number'] + 1), '--binding', 'BINDING'])
    if disposition == 'missing_publication':
        return route('reconcile', 'coordinator', 'Reconcile the missing publication before another review.')
    if facts.get('question'):
        return route('hold', 'owner', 'An external decision holds this review: wait for the answer to the recorded '
                     'question, or block with the decision.', can_block=True)
    return route('ask', 'owner', 'An external decision holds this review: ask the owner, or block with the decision.',
                 can_block=True)


def corrections(route, rejections):
    """The verdicts of a review that ask for the artifact to change, by digest: what authorizes its author or fixer to
    work on it again (ADR-049).

    route is the review's rejection_route, or None without a rejection; rejections are its current rejecting verdicts,
    [{sha256, verdict, disposition}]. A defect the coordinator confirmed asks for one, and so does a REQUEST_CHANGES
    nobody disposed of yet: the verdict stands until then. A dispute, an incomplete binding, a missing publication and a
    hold do not, and nothing does while the owner must adjudicate a repeated dispute.
    """
    if not route or route['action'] == 'adjudicate':
        return []
    return [item['sha256'] for item in rejections if item['disposition'] == 'artifact_defect'
            or item['disposition'] is None and item['verdict'] == 'REQUEST_CHANGES']
