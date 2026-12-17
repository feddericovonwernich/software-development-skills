"""Artifact publication."""
from ....core import Failure
from .vocabulary import LANES, REVIEW_LANES
from .dispatch import needs_approved_inputs, needs_approved_tests
from .progress import completion_requirement

# The identity an outcome or verdict carries from its dispatch.
OUTCOME_IDENTITY = ('record', 'run', 'ticket', 'gate', 'scope', 'round', 'decision', 'binding', 'mode',
                    'role', 'writer', 'assignment', 'attempt', 'outcome')


def select_assignment(assignments, assignment_id=None, role=None, attempt=None):
    """The one ledger entry the destination names, refusing none, several, or a malformed one."""
    matches = [item for item in assignments if isinstance(item, dict) and
               (assignment_id is None or item.get('assignment') == assignment_id) and
               (role is None or item.get('role') == role) and (attempt is None or item.get('attempt') == attempt)]
    if len(matches) != 1:
        raise Failure('assignment_missing', 'Destination does not identify exactly one round assignment')
    item = matches[0]
    if item.get('role') not in LANES or not isinstance(item.get('attempt'), int) or not isinstance(item.get('writer'), str):
        raise Failure('invalid_assignment', 'Round assignment is malformed')
    return item


def dispatch_identity(dispatch, item, pinned, round_fields):
    """The identity an outcome inherits from its dispatch, refusing one that conflicts with its ledger entry or round.

    `pinned` holds the record, run, ticket, gate, scope, round and outcome path the layout pins.
    """
    identity = {key: dispatch.get(key) for key in OUTCOME_IDENTITY}
    expected = {**pinned, 'role': item['role'], 'writer': item['writer'], 'assignment': item['assignment'],
                'attempt': item['attempt']}
    if not isinstance(item.get('prerequisite'), str) or item['prerequisite'] != dispatch.get('prerequisite'):
        raise Failure('dispatch_identity', 'Dispatch prerequisite differs from the assignment')
    if any(identity.get(key) != value for key, value in expected.items()):
        raise Failure('dispatch_identity', 'Dispatch identity conflicts with the round assignment')
    for key in ('decision', 'binding', 'mode'):
        if identity[key] != round_fields.get(key):
            raise Failure('dispatch_identity', 'Dispatch identity conflicts with the round record')
    if needs_approved_inputs(pinned['gate'], item['role']):
        identity['approved_inputs'] = dispatch.get('approved_inputs')
    if needs_approved_tests(pinned['gate'], item['role']):
        identity['approved_tests'] = dispatch.get('approved_tests')
    return identity


def merge_identity(fields, identity, report):
    """The submitted fields with the verified identity, refusing another writer or a conflicting identity field."""
    if not isinstance(fields, dict) or not report and fields.get('writer') != identity['writer']:
        raise Failure('writer_mismatch', 'Artifact writer must match the assigned or pinned writer')
    if any(key in fields and fields[key] != value for key, value in identity.items()):
        raise Failure('identity_conflict', 'Artifact fields conflict with verified identity')
    return {**fields, **identity}


def require_reviewer(role):
    """Refuse a verdict for a dispatch that is not a review seat."""
    if role not in REVIEW_LANES:
        raise Failure('invalid_dispatch', 'Verdicts require a reviewer dispatch')


def require_producer(role):
    """Refuse an outcome for a review seat, which submits a verdict even when blocked."""
    if role in REVIEW_LANES:
        raise Failure('invalid_dispatch', 'Reviewers must submit an artifact verdict, including when blocked')


def require_evidence_or_exception(evidence, not_applicable, supplied):
    """Refuse evidence that is not a list, or a not-applicable exception alongside evidence."""
    if not isinstance(evidence, list) or (not_applicable is not None and (evidence or supplied)):
        raise Failure('invalid_evidence', 'Supply evidence records or an exception, not both')


def checks_bound_references(role, refs):
    """Whether a verdict's evidence references must come from the bound evidence: a fresh review citing any."""
    return bool(role == 'fresh-b' and refs)


def require_bound_references(refs, allowed):
    """Refuse fresh verdict references outside the bound evidence."""
    if not allowed.issuperset(refs):
        raise Failure('invalid_evidence', 'Fresh verdict references must come from bound_evidence')


def verdict_fields(dispatch, verdict, evidence, not_applicable):
    """The fields a verdict publishes: its identity, status, evidence, exception and, for an approval, what it approves."""
    fields = {key: dispatch[key] for key in OUTCOME_IDENTITY}
    fields.update(verdict=verdict, status='BLOCKED' if verdict == 'BLOCKED' else 'COMPLETE', evidence=evidence)
    if not_applicable is not None:
        fields['evidence_not_applicable'] = not_applicable
    if verdict == 'APPROVED':
        fields.update(approved_binding=fields['binding'], approved_decision=fields['decision'])
    return fields


def require_complete_evidence(status, evidence):
    """Refuse COMPLETE work without retained evidence."""
    if status == 'COMPLETE' and not evidence:
        raise Failure('invalid_evidence', 'Complete work requires retained evidence')


def proof_exclusions(dispatch, progress, evidence, captured, fresh):
    """The evidence digests that cannot prove execution: stale repairs, changed product bytes and captured worktree inputs.

    `captured[i]` is the worktree origin of `evidence[i]`, or None.
    """
    excluded = set(dispatch.get('fresh_after_repair', ())) if fresh else set()
    excluded.update(entry['sha256'] for entry in progress['changed_paths'].values() if entry)
    excluded.update(item['sha256'] for item, name in zip(evidence, captured) if name)
    return excluded


def receipt_operation(role):
    """The publication a receipt records for this lane: a verdict for review seats, an outcome otherwise."""
    return 'verdict' if role in REVIEW_LANES else 'outcome'


def publication_writes(published, accepted, existing, receipt):
    """Which originals a publication still writes, as (receipt, outcome).

    `published` is whether the identical outcome already exists, `accepted` whether the ledger accepted
    one, `existing` the retained receipt bytes (or None) and `receipt` the expected ones. Refuses adopting
    an original without a receipt, recreating an accepted one and a conflicting retry.
    """
    if published:
        if existing is None:
            raise Failure('missing_receipt', 'Cannot adopt an unsupported original')
    elif accepted:
        raise Failure('outcome_missing', 'Cannot recreate an accepted original')
    if existing is not None and existing != receipt:
        raise Failure('invalid_receipt', 'Retry conflicts with the original publication receipt')
    return existing is None, not published


# The worker environment a submission must agree with, as SOFTWARE_FACTORY_<name>: field.
WORKER_ENVIRONMENT = (('RUN_ID', 'run'), ('WORKER_NAME', 'writer'), ('ASSIGNMENT_ID', 'assignment'),
                      ('TICKET_ID', 'ticket'), ('ATTEMPT', 'attempt'))


def require_worker(fields, dispatch, environ):
    """Refuse a submission from a worker pinned to another dispatch, run, writer, assignment, ticket or attempt."""
    pin = environ.get('SOFTWARE_FACTORY_DISPATCH')
    if pin and pin != dispatch:
        raise Failure('worker_mismatch', 'Use the active worker dispatch')
    for name, key in WORKER_ENVIRONMENT:
        value = environ.get('SOFTWARE_FACTORY_' + name)
        if value and value != str(fields[key]):
            raise Failure('worker_mismatch', f'Active worker {key} differs from the registered dispatch')


def remaining_checks(dispatch):
    """The checks a refused submission still owes: the current milestone's or checkpoint's, none for an ordinary dispatch."""
    if completion_requirement(dispatch)['kind'] not in ('implement', 'recheck'):
        return []
    step = dispatch.get('milestone') or next((s for s in dispatch.get('steps', ()) if s['id'] == dispatch.get('step')),
                                             None)
    return [step['check']] if step else []


def source_purpose(kind, relative, roles, snapshotted, gate, inputs, artifacts=None):
    """The purpose a review source shows the reviewer, or None: an evidence label, the designated technical
    artifact's role and digest (artifacts, absent from historical dispatches), or a candidate snapshot file."""
    if kind == 'current_evidence':
        return roles.get(relative, 'Supporting evidence (no designated proof role)')
    if kind != 'current_artifact':
        return None
    parts = [(artifacts or {}).get(relative)]
    if snapshotted and gate in ('code', 'final', 'documentation'):
        parts.append(f"Candidate {inputs['revision']}: snapshot file")
    return '; '.join(part for part in parts if part) or None
