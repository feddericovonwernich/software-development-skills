"""Reviews: seats, independence, approval and the evidence a review may count."""
import re

from ....core import Failure
from ...assignment import CHECKER, LANES, REVIEW_SEATS
from .bindings import technical_digest
from .paths import posix_path
from .preflight import renewal_findings
from .rounds import renewal_boundary
from .sequence import renewed

REVIEWERS = set.union(*REVIEW_SEATS.values())

# The failures of a round's check that mean it is simply not approved, not that it is invalid.
UNAPPROVED = ('review_not_approved', 'review_seats', 'missing_outcome')

# What a reviewer may decide.
VERDICTS = ('APPROVED', 'REQUEST_CHANGES', 'BLOCKED')


def latest_seats(assignments):
    """The latest assignment of each role in a round's ledger, by attempt."""
    latest = {}
    for item in assignments:
        role = item['role']
        if role not in latest or item['attempt'] > latest[role]['attempt']:
            latest[role] = item
    return latest


def round_approval(check):
    """Is this gate round approved? The one answer every surface asks (ADR-011).

    A round is approved only when its whole check passes: its ledger is sound, the latest seats are
    exactly its mode's reviewers, each latest handoff is the accepted one (its outcome_sha256 is the
    latest digest), COMPLETE and APPROVED, the reviewers are distinct and independent of the round's
    producers, its evidence is retained and it is bound to its binding. Seats that say APPROVED are
    not enough.

    check() makes those observations and returns the verified round, or raises the Failure that
    refuses it. Returns dict(approved, round, failure, invalid): round is the verified round when
    approved; failure is the refusal otherwise, and invalid whether it is more than a missing or
    rejecting verdict (UNAPPROVED), for callers that refuse an invalid round instead of passing over it.
    """
    try:
        verified = check()
    except Failure as exc:
        return dict(approved=False, round=None, failure=exc, invalid=exc.code not in UNAPPROVED)
    return dict(approved=True, round=verified, failure=None, invalid=False)


def tests_correction(fields, inputs, reviews, production_evidence, fixer, history, renewals, provenance, *,
                     approved, check_writer):
    """The correction a changed test or final decision makes, or None; refused when tests changed without one.

    A rejected matrix needs a real fix, but has no approval to supersede. approved(link, fields) says
    whether an earlier round is approved; check_writer(fields, role, writer, history, correcting) refuses
    a writer that may not hold the seat.
    """
    digest = technical_digest(inputs)
    if not digest or not reviews:
        return None
    events = {ref['path']: event for event in renewals if event['test_correction'] for ref in event['decisions']}
    pending = previous = None
    for offset in reversed(range(len(reviews))):
        _, link, prior, _, _ = reviews[offset]
        if link in events:
            pending = prior, events[link]
            reviews = [review for review in reviews[offset + 1:] if review[0] >= events[link]['after_rounds']]
            break
    end, test_fixer, settled = None, fixer, False
    for offset, (index, link, prior, count, prior_fixer) in enumerate(reviews):
        if pending:
            # A failed replacement is not a new approval requiring another renewal.
            old, event = pending
            candidate = {**prior, **provenance, 'production_evidence': production_evidence[:count]}
            if renewal_findings(old, candidate, event):
                continue
            if fields['gate'] == 'final':
                previous = pending
            pending = None
        old_inputs = prior['inspection']['inputs']
        old_digest = technical_digest(old_inputs)
        if not old_digest:
            # A legacy rejection can be rebound without changing the retained candidate.
            following = reviews[offset + 1][2]['inspection']['inputs'] if offset + 1 < len(reviews) else inputs
            if all(old_inputs.get(k) == following.get(k) for k in ('artifact', 'revision', 'baseline_revision')):
                continue
        if old_digest == digest:
            # That review checked the correction itself: a later one may also cite its latest producer's proof.
            settled = settled or bool(previous) and fields['gate'] == 'tests' and approved(link, prior)
            if previous and end is None:
                end, test_fixer = count, prior_fixer
            continue
        if old_digest and approved(link, prior):
            raise Failure('invalid_gate', 'Record test correction before replacing approved tests')
        previous = prior, {'after_rounds': index + 1, 'after_reports': 0, 'correction_scope': fields['scope']}
        end, test_fixer, settled = None, fixer, False
    if pending and fields['gate'] == 'final':
        previous = pending
    if not previous:
        return None
    old, event = previous
    candidate = {**fields, **provenance, 'inspection': {'inputs': inputs}}
    proofs = [production_evidence[:end]]
    if settled:
        proofs.append([(position, 'fixer', evidence) for position, _, evidence in production_evidence])
    if not any(renewed(old, {**candidate, 'production_evidence': proof}, event) for proof in proofs):
        if pending:
            return None  # An incomplete renewal still fails the gate.
        raise Failure('invalid_gate', 'Changed tests require a new test fixer and fresh baseline proof')
    if fields['gate'] == 'final':
        writer, position = test_fixer
        check_writer(fields, 'fixer', writer, history[:position], True)
        return {'original': old, 'event': event, 'baseline_count': end}


def associate(record, paths, when, first_seen, revisions, baselines):
    """Record the revisions and baselines a report or outcome associates with its evidence.

    Tracks every explicit association, independently of the earliest reference. paths maps the
    posix_path of each observed evidence path to its digest.
    """
    if 'revision' not in record and not record.get('checks'):
        return
    checks = record.get('checks', [])
    candidate = {entry['sha256'] for entry in record.get('evidence', [])}
    baseline_only = set()
    for check in checks if isinstance(checks, list) else ():
        if not isinstance(check, dict) or not isinstance(check.get('evidence'), str):
            continue
        digest = paths.get(posix_path(check['evidence']))
        if not digest:
            continue
        first_seen[digest] = min(first_seen[digest], when)
        if check.get('name') == 'baseline':
            baseline_only.add(digest)
            if 'revision' in check:
                baselines.setdefault(digest, []).append(check['revision'])
        else:
            if 'revision' in check:
                revisions.setdefault(digest, []).append(check['revision'])
            if 'revision' in record:
                revisions.setdefault(digest, []).append(record['revision'])
            candidate.discard(digest)
    # The report revision covers otherwise unclassified attachments, not a
    # separately named predecessor. A combined log can have both associations.
    if 'revision' in record:
        for digest in candidate - baseline_only:
            revisions.setdefault(digest, []).append(record['revision'])


def candidate_evidence(fields, inputs, reviews, production, first_seen, boundary, revisions, baselines):
    """The bound evidence observed on the current candidate, and the part of it that counts as GREEN.

    Replay may be independent; implementation GREEN also needs producer attribution.
    """
    owned = fields.get('checklist') or fields['scope'] == 'cumulative'
    eligible = set()
    for index, _, prior, count, _ in reviews:
        before = prior['inspection']['inputs']
        if before.get('revision') != inputs.get('revision'):
            boundary = max(boundary, (index + 1, 0))
            eligible.clear()
            if not owned and count == len(production):
                raise Failure('invalid_gate', 'Changed implementation requires fresh production')
        elif count and not owned:
            # Re-reviewing an unchanged candidate need not rerun its checks.
            bound = {e['path']: e['sha256'] for e in before['evidence']}
            eligible.update((e['path'], e['sha256']) for e in production[count - 1][2]
                            if bound.get(e['path']) == e['sha256'])
    if not owned:
        eligible.update((e['path'], e['sha256']) for e in production[-1][2])
    current, green = [], []
    for entry in inputs['evidence']:
        path, digest = entry['path'], entry['sha256']
        if (first_seen[digest] >= boundary and (digest not in baselines or digest in revisions)
                and all(revision == inputs.get('revision') for revision in revisions.get(digest, ()))):
            current.append(path)
            if owned or (path, digest) in eligible:
                green.append(path)
    return current, green


def check_review_inputs(fields, brief, inputs):
    """Refuse a review not linked to its brief, or a decision review without its designated technical artifact."""
    if any(brief.get(key) != fields[key] for key in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
    if fields['gate'] in ('architecture', 'tests', 'final') and not fields.get('checklist') and not technical_digest(inputs):
        raise Failure('invalid_gate', 'Designate the architecture handoff, plan or test diff from first review')


def executable(fields):
    """Whether a review judges executable work, whose evidence must come from the current candidate."""
    return fields['gate'] in ('final', 'code', 'tests') and fields['scope'] != 'plan'


def code_boundaries(fields, prior, before, inputs, index, boundary, test_boundary, matrices):
    """Where current code evidence may start after an earlier round, as (boundary, test_boundary).

    A changed candidate restarts it; so does a changed test matrix for this scope, even at the same
    commit. matrices holds the last technical digest seen per test scope and is updated.
    """
    if (prior['gate'] in ('code', 'final', 'tests') and prior['scope'] != 'plan'
            and before.get('revision') != inputs.get('revision')):
        boundary = index + 1
    if (prior['gate'] == 'tests' and prior['scope'] != 'plan'
            and fields['scope'] in (prior['scope'], 'cumulative')):
        # A rejected code decision may not be in the renewal list.
        # Changed assertions still invalidate GREEN at the same commit.
        scope = prior['scope']
        digest = technical_digest(before)
        if scope in matrices and matrices[scope] != digest:
            test_boundary = index + 1
        matrices[scope] = digest
    return boundary, test_boundary


def check_producer_order(prior, fields, same):
    """Refuse a producing round from another record, or one that does not precede its review."""
    if prior['record'] != fields['record'] or (same and prior['round'] >= fields['round']):
        raise Failure('invalid_round', 'Producer must precede its review in this run')


def require_superseded(item, assignments):
    """Refuse a producer handoff that was never accepted unless a later attempt of its role replaced it."""
    if any(other.get('role') == item['role'] and other.get('attempt') > item.get('attempt')
           for other in assignments):
        return
    raise Failure('unaccepted_handoff', 'Producer original was never accepted')


def proven_evidence(outcome):
    """The evidence of a production outcome that its execution proof covers."""
    evidence = outcome['evidence']
    proof = outcome.get('progress', {}).get('execution_proof')
    if proof is not None:
        evidence = [e for e in evidence if e['sha256'] in proof]
    return evidence


def check_producing_roles(fields, roles):
    """Refuse a review without the producing round its gate needs: implementation, or verification-only checklist work."""
    if fields.get('checklist'):
        if fields['gate'] != 'final' or roles - {'verifier'}:
            raise Failure('invalid_round', 'Verification-only review cannot substitute for implementation')
    elif not roles.intersection({'author', 'fixer'}) and fields['scope'] != 'cumulative':
        raise Failure('unaccepted_handoff', 'Review requires an accepted producing round')


def check_production(fields, production, tests, predecessors):
    """Refuse production that did not consume the current approvals before it.

    predecessors() resolves the current predecessor approvals; it is asked only for test and documentation reviews.
    """
    if fields['gate'] in ('tests', 'documentation') and production != predecessors():
        raise Failure('invalid_gate', 'Production must consume current predecessor approvals')
    if fields['gate'] == 'code' and fields['scope'] != 'cumulative' and (not tests or production != tests):
        raise Failure('invalid_gate', 'Implementation must consume the current test decision and both verdicts')


def link_producers(inputs, originals, derive):
    """Bind the accepted producing originals in brief order: derive them into a draft, or refuse a binding that differs."""
    if derive:
        inputs['producers'] = originals
        if technical_digest(inputs) in {item['sha256'] for item in originals}:
            raise Failure('invalid_manifest', 'Technical artifact cannot be a producer outcome')
    elif inputs.get('producers', []) != originals:
        raise Failure('unaccepted_handoff', 'Binding must link the accepted producing originals in brief order')


def evidence_start(boundary, test_boundary, correction):
    """Where the current candidate's evidence starts: after the last change of candidate, tests or correction."""
    start = (max(boundary, test_boundary), 0)
    if correction:
        start = max(start, renewal_boundary(correction['event']))
    return start


def check_expected_binding(binding):
    """Refuse a review check without an externally supplied SHA-256 binding."""
    if not isinstance(binding, str) or not re.fullmatch(r'[0-9a-f]{64}', binding):
        raise Failure('invalid_binding', 'An externally supplied SHA-256 binding is required')


def check_current_binding(fields, binding):
    """Refuse a round whose binding differs from the supplied one."""
    if fields['binding'] != binding:
        raise Failure('stale_binding', 'Round binding differs from the supplied artifact binding')


def check_ledger(assignments, observe):
    """Refuse a malformed round ledger or a duplicate assignment or role attempt.

    observe(item) validates each assignment's launch originals, in ledger order.
    """
    names = set()
    lanes = set()
    for item in assignments:
        if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
                not isinstance(item.get('writer'), str) or not item['writer'].strip() or
                item.get('role') not in LANES or
                type(item.get('attempt')) is not int or item['attempt'] < 1):
            raise Failure('invalid_round', 'Malformed assignment ledger')
        observe(item)
        lane = item['role'], item['attempt']
        if item['assignment'] in names or lane in lanes:
            raise Failure('invalid_round', 'Duplicate assignment or role attempt')
        names.add(item['assignment'])
        lanes.add(lane)


def review_seats(latest, mode):
    """The review seats of a mode, refused unless the round's latest reviewers fill exactly those."""
    reviewers = REVIEW_SEATS[mode]
    if REVIEWERS.intersection(latest) != reviewers:
        raise Failure('review_seats', 'Review seats do not match the selected mode')
    return reviewers


def check_review_round(latest, reviewers, inspection, checked=False):
    """Refuse a review round with seats other than the reviewers', or without a retained binding manifest. A round that a
    checker rules on has that lane too (ADR-051)."""
    if set(latest) - ({CHECKER} if checked else set()) != reviewers or inspection is None:
        raise Failure('invalid_round', 'Use a distinct post-author review with a retained binding manifest')


def check_review_evidence(inputs, plan):
    """Refuse a review without retained requirements and artifact, or without evidence unless it reviews a plan."""
    if not inputs['requirements'] or not inputs['artifact'] or (not inputs['evidence'] and not plan):
        raise Failure('invalid_evidence', 'Review requires retained requirements, artifact and applicable evidence')


def check_linked(link, links):
    """Refuse a review the ticket brief does not list."""
    if link not in links:
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')


def check_independence(latest, reviewers, authors):
    """Refuse reviewers that share a writer, or that wrote, fixed or verified what they review."""
    reviewer_writers = [latest[role]['writer'] for role in reviewers]
    if len(set(reviewer_writers)) != len(reviewer_writers) or authors.intersection(reviewer_writers):
        raise Failure('review_independence', 'Reviewers must be distinct and independent of authors, fixers and verifiers')


def check_latest_handoff(role, item, reviewers, outcome, digest, checked=False):
    """Refuse a latest handoff that is not explicitly accepted, not complete, or a review that does not approve. In a checked
    round the ruling decides what a verdict means, so only its acceptance is asked."""
    if item.get('outcome_sha256') != digest:
        raise Failure('unaccepted_handoff', 'Latest handoff must be explicitly accepted')
    if checked:
        return
    if outcome['status'] != 'COMPLETE' or (role in reviewers and outcome.get('verdict') != 'APPROVED'):
        raise Failure('review_not_approved', 'Latest handoff does not approve advancing this gate')
