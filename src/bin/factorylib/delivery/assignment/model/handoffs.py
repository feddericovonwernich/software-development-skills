"""Handoffs."""
from ....core import Failure
from .vocabulary import CHECKER, LAST_LOOK, REVIEW_LANES, REVIEW_SEATS
from .dispatch import PRODUCER_LANES, SHA256


def require_producer_snapshot(fields, inputs):
    """Refuse a review round whose producer acceptance snapshot differs from its binding's producers."""
    if fields.get('accepted_producers') != inputs.get('producers', []):
        raise Failure('unaccepted_handoff', 'Review lacks its original producer acceptance snapshot')


def check_approval_evidence(outcome, bound):
    """Refuse an approval citing evidence outside the review's bound evidence."""
    for item in outcome.get('evidence', []):
        if {'path': item['path'], 'sha256': item['sha256']} not in bound:
            raise Failure('invalid_evidence', 'Cite only bound_evidence from assignment context for approval; '
                          'for a plan without applicable evidence explain why with --evidence-not-applicable')


def check_evidence_list(items):
    """Refuse evidence that is not a list of references."""
    if not isinstance(items, list):
        raise Failure('invalid_evidence', 'Evidence must be a list of relative paths and SHA-256 digests')


def check_evidence_reference(entry):
    """Refuse an evidence reference without a path and a SHA-256 digest."""
    if (not isinstance(entry, dict) or not isinstance(entry.get('path'), str) or not isinstance(entry.get('sha256'), str)
            or not SHA256.fullmatch(entry['sha256'])):
        raise Failure('invalid_evidence', 'Malformed evidence reference')


def plan_review(fields):
    """Whether a review judges a plan (architecture, or the tests plan), which may lack applicable evidence."""
    return (fields['gate'], fields['scope']) in (('architecture', 'ticket'), ('tests', 'plan'))


def require_seat(role, mode, *, checked=False):
    """Refuse a review seat the workflow mode does not have. checked: whether a checker rules on this round (ADR-051)."""
    if mode not in ('light', 'full') or role not in REVIEW_SEATS[mode] and not (checked and role == CHECKER):
        raise Failure('review_seats', 'Reviewer seat does not match the selected mode')


def check_verdict(metadata, body, verdicts):
    """Refuse a verdict of a foreign seat, without decision and binding, with inconsistent status, or approving other content.

    `verdicts` are the verdicts a reviewer may decide.
    """
    require_seat(metadata['role'], metadata['mode'])
    if (not isinstance(metadata.get('decision'), str) or not metadata['decision'].strip()
            or not isinstance(metadata.get('binding'), str) or not SHA256.fullmatch(metadata['binding'])):
        raise Failure('invalid_verdict', 'Review requires a valid assigned decision and binding')
    verdict, status = metadata.get('verdict'), metadata.get('status')
    if (not body.strip() or verdict not in verdicts
            or status != ('BLOCKED' if verdict == 'BLOCKED' else 'COMPLETE')):
        raise Failure('invalid_verdict', 'Review requires a body and consistent status and verdict')
    for key in ('decision', 'binding'):
        approved = 'approved_' + key
        if verdict == 'APPROVED':
            if metadata.get(approved) != metadata[key]:
                raise Failure('invalid_verdict', 'Approval must match the assigned decision and binding')
        elif approved in metadata:
            raise Failure('invalid_verdict', 'Only an approval may specify approved content')


def check_verdict_evidence(metadata, evidence):
    """Refuse a not-applicable exception outside a plan review with empty evidence, or a COMPLETE verdict without evidence."""
    if 'evidence_not_applicable' in metadata:
        reason = metadata['evidence_not_applicable']
        if (not plan_review(metadata) or metadata.get('evidence') != []
                or not isinstance(reason, str) or not reason.strip()):
            raise Failure('invalid_evidence', 'Only a plan review with empty evidence may explain an exception')
    elif metadata.get('status') == 'COMPLETE' and not evidence:
        raise Failure('invalid_evidence', 'Complete work requires retained evidence or an explained plan-review exception')


def orchestrated(history, writer):
    """Whether a writer is one of the delivery's ticket orchestrators, by its ownership history."""
    return any(writer == entry['owner'] for entry in history)


def require_independent(history, writer):
    """Refuse a handoff written by any ticket orchestrator of the delivery."""
    if orchestrated(history, writer):
        raise Failure('review_independence', 'A ticket orchestrator cannot write an assigned handoff')


def require_outcome_identity(metadata, identity):
    """Refuse an outcome whose identity conflicts with its dispatch."""
    if any(metadata.get(key) != value for key, value in identity.items()):
        raise Failure('outcome_identity', 'Outcome identity conflicts with its dispatch')


def require_accepted_digest(accepted, digest):
    """Refuse outcome bytes other than the digest already accepted, None when none was (ADR-013)."""
    if accepted is not None and accepted != digest:
        raise Failure('outcome_digest', 'Accepted outcome digest changed')


def require_outcome_status(status):
    """Refuse an outcome status other than COMPLETE or BLOCKED."""
    if status not in ('COMPLETE', 'BLOCKED'):
        raise Failure('invalid_outcome', 'Outcome status must be COMPLETE or BLOCKED')


def contributes(producer, review):
    """Whether a producer round feeds a review round: same gate and scope, or ticket code and final work feeding code."""
    return ((producer.get('gate'), producer.get('scope')) == (review['gate'], review['scope']) or
            review['gate'] == 'code' and producer.get('scope') == 'ticket' and producer.get('gate') in ('final', 'code'))


def slice_predecessor(slices, scope):
    """The slice whose code a slice's tests follow, or None for the first, refusing a slice the plan lacks."""
    if not isinstance(slices, list) or scope not in slices:
        raise Failure('invalid_gate', 'Slice not in approved plan')
    index = slices.index(scope)
    if not index:
        return None
    previous = slices[index - 1]
    if not isinstance(previous, str):
        raise Failure('invalid_gate', 'Invalid predecessor scope')
    return previous


def requires_production_history(fields):
    """Whether a dispatch must carry its predecessors' approvals: production of tests, code or documentation."""
    return fields['gate'] in ('tests', 'code', 'documentation') and fields['role'] in PRODUCER_LANES


def require_production_history(fields, expected, historical):
    """Refuse production whose recorded approvals differ from the predecessors it requires.

    `expected` are the current approvals by round link; `historical(ref, current)` answers whether a
    recorded approval is an earlier snapshot of the current one.
    """
    actual = fields.get('approved_inputs')
    if fields['gate'] == 'code':
        tests = fields.get('approved_tests')
        if not isinstance(tests, dict) or tests.get('path') != next(iter(expected)):
            raise Failure('invalid_gate', 'Implementation lacks its prior approved test decision')
        actual = {tests['path']: {k: v for k, v in tests.items() if k != 'path'}}
    if not isinstance(actual, dict) or actual.keys() != expected.keys():
        raise Failure('invalid_gate', 'Missing prior approvals for production')
    for link, ref in actual.items():
        verdicts = ref.get('verdicts') if isinstance(ref, dict) else None
        if (not isinstance(verdicts, list) or len(verdicts) < 2 or
                not historical(ref, expected[link])):
            raise Failure('invalid_gate', 'Production conflicts with historical approvals')


def writer_conflict(fields, role, prior_gate, prior_scope, prior_role, correcting_light=False):
    """The independence a writer's prior assignment breaks, as a Failure to raise, or None.

    Reviewers stay distinct from producers and from the other review seat on overlapping work, a checker from
    everyone who worked on it, earlier checkers included (ADR-051), and an implementer may not correct tests.
    """
    gate, scope = fields['gate'], fields['scope']
    implementation_work = prior_gate in ('code', 'final')
    overlap = (gate in (prior_gate, LAST_LOOK) or implementation_work and gate in ('code', 'final')
               or prior_gate == 'final' and gate == 'tests' and scope != 'plan') and (
        scope == prior_scope or scope in ('ticket', 'cumulative') or prior_scope in ('ticket', 'cumulative'))
    review_conflict = overlap and ((role in REVIEW_LANES) != (prior_role in REVIEW_LANES) or
                                   (role, prior_role) in (('contextual-a', 'fresh-b'), ('fresh-b', 'contextual-a'))
                                   or CHECKER in (role, prior_role))
    test_conflict = (implementation_work and prior_role in PRODUCER_LANES and role in PRODUCER_LANES
                     and (gate == 'tests' and scope != 'plan' or gate == 'final' and correcting_light))
    if review_conflict:
        return Failure('review_independence', 'Keep reviewers distinct from producers and the other review seat')
    if test_conflict:
        return Failure('review_independence', 'An implementer cannot correct tests')
    return None


def require_mutable_round(link, rounds, frozen, role, fields):
    """Refuse changing an unregistered or frozen round, or mixing production and bound review in one round."""
    if link not in rounds:
        raise Failure('invalid_brief', 'Round is not registered')
    if link in frozen:
        raise Failure('invalid_route', 'Cannot change a frozen decision')
    if (role in REVIEW_LANES) != ('manifest' in fields or fields.get('gate') == LAST_LOOK):
        raise Failure('invalid_round', 'Use separate production and bound review rounds')


def require_unfrozen_producer(fields, decision):
    """Refuse changing a producer round that feeds a frozen decision."""
    if contributes(fields, decision):
        raise Failure('invalid_route', 'Cannot change producers of a frozen decision')


def test_correction(renewals, position):
    """The latest test-correction renewal in effect at this round position, or None."""
    return next((e for e in reversed(renewals) if e['test_correction'] and e['after_rounds'] <= position), None)


def require_latest_round(ledger, fields):
    """Refuse launching in a round that a newer round of the same gate and scope supersedes."""
    if ledger['round'] >= fields['round']:
        raise Failure('dispatch_stale', 'A newer round supersedes this assignment')


def require_sha256(value):
    """Refuse a digest that is not a lowercase SHA-256: attested outcomes and retained evidence alike (ADR-013)."""
    if not SHA256.fullmatch(value):
        raise Failure('invalid_digest', 'Digest must be a lowercase SHA-256')


def require_attestation(writer, digest, outcome_writer, actual):
    """Refuse an acceptance whose attested writer or digest differs from the outcome."""
    if writer != outcome_writer or (digest is not None and digest != actual):
        raise Failure('attestation_mismatch', 'Attested writer or digest does not match the outcome')
