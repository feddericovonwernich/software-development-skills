"""Launch claims and settlement."""
from ....core import Failure, component
from .vocabulary import LANES, PLANNER, PLANNER_LANE, REVIEWER, REVIEW_MODES
from .dispatch import PRODUCER_LANES, SHA256
from .executions import execution_closed

# The validation failures that let an authorized settlement retire a published but unsupported original.
RETIRABLE_VIOLATIONS = ('invalid_frontmatter', 'outcome_identity', 'invalid_outcome', 'invalid_verdict',
                        'invalid_evidence', 'review_independence', 'missing_receipt', 'invalid_receipt',
                        'progress_mismatch',
                        # A verdict or ruling whose lane was given other files than are there now, and a ruling on a round
                        # that is no longer its decision's latest: neither can ever be accepted (ADR-051).
                        'lane_source_changed', 'dispatch_stale')


def check_launch_identity(item):
    """Refuse a ledger entry that lacks the dispatch, outcome, assignment, writer and digest of a launch."""
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in
                                             ('dispatch', 'outcome', 'assignment', 'writer', 'sha256')):
        raise Failure('invalid_assignment', 'Malformed launch identity')


def launch_identity(dispatch, fields):
    """The identity a launch claim of a dispatch carries: dispatch, outcome, assignment and writer name.

    `fields` is a ledger entry or worker dispatch, whose writer is `writer`, or a ticket dispatch, whose
    writer is its `orchestrator`.
    """
    name = fields['orchestrator'] if 'orchestrator' in fields else fields['writer']
    return dict(dispatch=dispatch, outcome=fields['outcome'], assignment=fields['assignment'], name=name)


def check_launch_claim(claim, identity, *, ticket=False):
    """Refuse a launch claim that is no mapping, whose state is unknown, or whose identity differs (ADR-013).

    `identity` is the dispatch's `launch_identity`. Every reader asks this check, for every claim,
    legacy included. A ticket claim from before the execution protocol (no execution id or
    generation) never recorded its assignment, so only there may the assignment be absent.
    """
    if not isinstance(claim, dict) or claim.get('state') == 'unknown' or claim.get('status') == 'unknown':
        raise Failure('launch_claim_invalid', 'Malformed or unknown launch claim')
    optional = ticket and not {'execution_id', 'generation'}.intersection(claim)
    if any(claim.get(key) != value for key, value in identity.items()
           if not (optional and key == 'assignment' and key not in claim)):
        raise Failure('launch_claim_invalid', 'Launch identity differs from the dispatch')


def check_settlement(fields, item, state, claim, rejected, receipt):
    """Refuse a settlement that conflicts with the attempt it retires.

    `claim`, `rejected` and `receipt` are the digests of the launch claim, the retired outcome and its
    publication receipt, each None when absent.
    """
    never_launched = claim is None and rejected is None and receipt is None
    if (fields.get('never_launched', False) is not never_launched
            or (never_launched and state not in (None, 'not_started'))
            or fields.get('claim_sha256') != claim or fields.get('dispatch_sha256') != item['sha256']
            or fields.get('dispatch') != item['dispatch'] or fields.get('authorized') is not True
            or not isinstance(fields.get('reason'), str) or not fields['reason'].strip()
            or fields.get('receipt_sha256') != receipt
            or (fields.get('violation') == 'incomplete_work' and
                (item.get('role') not in PRODUCER_LANES or not claim or not rejected or not receipt))
            or ((fields.get('violation') in ('missing_receipt', 'invalid_receipt', 'incomplete_publication',
                                             'incomplete_work', 'progress_mismatch')
                 or (not never_launched and claim is None)) and fields.get('writer_inactive') is not True)
            or fields.get('rejected_sha256') != rejected or 'outcome_sha256' in item):
        raise Failure('launch_conflict', 'Launch settlement conflicts with the original attempt')


def check_launch_state(state, claim, outcome_exists):
    """Refuse a recorded launch state that is unknown or contradicts the claim and outcome."""
    if state not in (None, 'not_started', 'submitted') or (state == 'not_started' and (claim or outcome_exists)):
        raise Failure('launch_state_unknown', 'Inconsistent or unknown launch state')


def claimed(item, state, claim):
    """Whether the attempt was claimed, submitted or accepted, so its original outcome must stand."""
    return bool(claim or state == 'submitted' or 'outcome_sha256' in item)


def check_dispatch_identity(fields):
    """Refuse a dispatch whose record, gate, scope, round, lane, attempt, assignment or writer is malformed."""
    record, gate, scope = fields['record'], fields['gate'], fields['scope']
    number, role, attempt = fields['round'], fields['role'], fields['attempt']
    if (not isinstance(record, str) or not isinstance(gate, str) or not isinstance(scope, str) or
            type(number) is not int or number < 1 or role not in LANES or
            type(attempt) is not int or attempt < 1 or
            not isinstance(fields['assignment'], str) or not isinstance(fields['writer'], str)):
        raise Failure('invalid_dispatch', 'Dispatch identity is malformed')
    component(fields['assignment'])
    component(fields['writer'])


def check_dispatch_binding(identity):
    """Refuse a dispatch whose workflow mode or review binding is invalid."""
    if (identity['mode'] not in ('light', 'full') or not isinstance(identity['binding'], str) or
            not SHA256.fullmatch(identity['binding'])):
        raise Failure('invalid_dispatch', 'Dispatch binding or workflow mode is invalid')


def require_retirable(reason, outcome_safe, item, authorized):
    """Refuse a retirement without a reason and authorization, of an accepted attempt or an unsafe outcome path."""
    if not reason.strip() or not outcome_safe or 'outcome_sha256' in item or not authorized:
        raise Failure('launch_conflict', 'Retirement must match an inactive, unaccepted assignment')


def require_claimed_producer(claim, published, role):
    """Refuse rejecting incomplete work that is not a claimed, published author or fixer handoff."""
    if not claim or not published or role not in PRODUCER_LANES:
        raise Failure('launch_conflict', 'Expected a claimed producer handoff')


def require_complete_original(metadata):
    """Refuse rejecting as incomplete an original that was not submitted as COMPLETE."""
    if metadata['status'] != 'COMPLETE':
        raise Failure('launch_conflict', 'Reconcile the blocked original')


def proves_never_launched(claim, state, outcome_exists, receipt_exists):
    """Whether a dispatch's originals prove it was never submitted: no claim, launch state, outcome or receipt.

    A claim proves nothing either way: the writer may have received the dispatch, so it is never eligible.
    """
    return not (claim or state not in (None, 'not_started') or outcome_exists or receipt_exists)


def never_launched_settlement(observed):
    """Whether `dispatch settle --never-launched` would accept a dispatch: dict(eligible, observed) (ADR-019).

    observed holds the presence of the dispatch's claim, launch host, outcome, receipt and settlement, its
    launch_state and its execution state. Settlement also needs a closed execution, as `dispatch settle`
    requires one. A claim or a launch host is ambiguous: the writer may have received the dispatch.
    """
    eligible = (not observed['host'] and not observed['settled'] and execution_closed(observed['execution'])
                and proves_never_launched(observed['claim'], observed['launch_state'], observed['outcome'],
                                          observed['receipt']))
    return dict(eligible=eligible, observed=observed)


def require_never_launched(claim, state, outcome_exists, receipt, writer_inactive, digest):
    """Refuse a never-launched attestation the claim, launch state, outcome, receipt or arguments contradict."""
    if (not proves_never_launched(claim, state, outcome_exists, receipt is not None)
            or writer_inactive or digest is not None):
        raise Failure('launch_conflict', 'Cannot rule out a prior launch')


def needs_inactive_writer(never_launched, unsupported, claim, writer_inactive, digest):
    """Whether retiring requires confirming an inactive writer and the retained digest."""
    return not never_launched and bool(unsupported or not claim or writer_inactive or digest is not None)


def require_inactive_writer(rejection, writer_inactive, digest):
    """Refuse a retirement that does not confirm the inactive writer and the exact retained digest."""
    expected = rejection.get('rejected_sha256', rejection.get('receipt_sha256'))
    if not writer_inactive or digest != expected:
        raise Failure('launch_conflict', 'Confirm inactive writer and the exact retained digest')


def check_writer_ledger(ledger, record):
    """Refuse a round ledger of the writer history that belongs to another record or is malformed (ADR-013).

    Every reader asks this one check: the ledger needs its record, an integer round, a gate and scope,
    and a list of mapping entries.
    """
    if (ledger.get('record') != record or type(ledger.get('round')) is not int
            or not isinstance(ledger.get('assignments'), list)
            or not isinstance(ledger.get('gate'), str) or not isinstance(ledger.get('scope'), str)
            or any(not isinstance(item, dict) for item in ledger['assignments'])):
        raise Failure('invalid_round', 'Malformed writer history')


def check_writer_entry(item):
    """Refuse a writer ledger entry without a lane and prerequisite."""
    if not isinstance(item, dict) or item.get('role') not in LANES or not item.get('prerequisite'):
        raise Failure('invalid_assignment', 'Invalid writer assignment')


def competing_writer(item, fields):
    """Whether another producer dispatch holds the same prerequisite, so it must be closed first."""
    return (item.get('dispatch') != fields['dispatch'] and item['role'] in PRODUCER_LANES
            and item['prerequisite'] == fields['prerequisite'])


def lane_attempt(item, attempt, prerequisite):
    """How a ledger attempt of the launching lane relates to it: 'earlier' (must be closed) or 'current'.

    Refuses a later attempt, and a current one already launched, accepted or bound to another prerequisite.
    """
    if item['attempt'] > attempt:
        raise Failure('dispatch_stale', 'A later attempt exists for this lane')
    if item['attempt'] < attempt:
        return 'earlier'
    if (item.get('launch_state') not in (None, 'not_started') or item.get('outcome_sha256')
            or item.get('prerequisite') != prerequisite):
        raise Failure('dispatch_held', 'Attempt is not available for launch')
    return 'current'


def require_review_token(token, decision):
    """Refuse a contextual reservation not bound to the resolved reviewer decision."""
    if (token or decision['action'] != 'start') and token != decision['token']:
        raise Failure('review_stale', 'Resolve the current reviewer before reserving this assignment')


def binds_review_token(role, token, factory_run, managed):
    """Whether a contextual reservation's claim carries the review decision token."""
    return bool(role == 'contextual-a' and (token or factory_run or managed))


def launch_view(gate, scope, role):
    """How a launch presents its lane: assignment role, kind of work ('review', 'planning' or 'implementation') and review mode."""
    review = REVIEW_MODES.get(role)
    planning = gate == 'architecture' or (gate == 'tests' and scope == 'plan')
    assignment_role = PLANNER if planning and role == PLANNER_LANE else role
    return dict(assignment_role=REVIEWER if review else assignment_role,
                role='review' if review else 'planning' if planning else 'implementation', review_mode=review)
