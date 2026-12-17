"""The Assignment's decisions. Pure: the dispatch, its ledger entry, the submitted fields and observations in; a decision out.

What a submission is worth comes first: the worktree observation (`progress`) and the execution proof
are gathered by the caller and passed in, so every surface that publishes or validates an outcome asks
the same rules. Then dispatch preparation, launch claims and settlement, writer executions, publication,
handoffs, evidence and feedback.
"""
import re
from uuid import UUID

from ...core import Failure, component

DISPOSITIONS = ('COMPLETE', 'PARTIAL', 'IMPEDIMENT', 'NO_PROGRESS')
SAFE_STOPS = ('access', 'authorization', 'uncertain_effects', 'conflicting_requirements')
IMPEDIMENT_CATEGORIES = ('missing_input', 'invalid_input', 'environment', 'dependency',
                         *SAFE_STOPS, 'capability', 'unknown', 'missing_deliverable')
IMPEDIMENT_FIELDS = ('category', 'operation', 'observation', 'impact', 'resolution')
HANDOFFS = ('dependency_repair', 'resource_limit', 'authorized_pause')
# What a worker submits as an outcome (`assignment complete`, or `assignment block --disposition`).
# An impediment is reported as a blocker instead; a handoff comes only with PARTIAL.
COMPLETE_DISPOSITION = 'COMPLETE'
OUTCOME_DISPOSITIONS = ('COMPLETE', 'PARTIAL', 'NO_PROGRESS')
BLOCK_DISPOSITIONS = tuple(d for d in DISPOSITIONS if d != 'COMPLETE')
HANDOFF_DISPOSITION = 'PARTIAL'

# The lanes of a round: the role a dispatch is prepared for. Writers produce; the rest review.
WRITER_LANES = ('author', 'fixer', 'verifier')
LANES = (*WRITER_LANES, 'contextual-a', 'fresh-b', 'independent')
# The review mode of each review lane, and the review lanes of each workflow mode.
REVIEW_MODES = {'contextual-a': 'contextual', 'fresh-b': 'fresh', 'independent': 'independent'}
REVIEW_SEATS = {'light': {'independent'}, 'full': {'contextual-a', 'fresh-b'}}
REVIEW_LANES = set(REVIEW_MODES)
# The assignment role a review dispatch reports; and the one a planning dispatch reports, with the lane it was prepared for.
REVIEWER = 'reviewer'
PLANNER, PLANNER_LANE = 'planner', 'author'

# The processes of a factory, as SOFTWARE_FACTORY_COMPONENT names them.
FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR, WORKER = 'factory_orchestrator', 'ticket_orchestrator', 'worker'
COMPONENTS = (FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR, WORKER)


def model_seat(gate):
    """The factory-models.json seat whose model a dispatch of this gate runs, unless an upgrade is reserved."""
    return 'architecture' if gate == 'architecture' else 'worker'


# The factory-models.json seats of the orchestrators; a worker's seat follows its gate.
ORCHESTRATOR_SEATS = {'factory_orchestrator': 'factoryOrchestrator', 'ticket_orchestrator': 'ticketOrchestrator'}


def process_seat(component, gate):
    """The factory-models.json seat a factory process starts with."""
    return ORCHESTRATOR_SEATS.get(component) or model_seat(gate)


def implementation(fields):
    """Whether the assignment is implementation work, which must change product to complete."""
    return fields['role'] in ('author', 'fixer') and fields['gate'] in ('code', 'final')


def impediment_of(fields):
    if 'impediment' not in fields:
        return None
    value = fields['impediment']
    if (not isinstance(value, dict) or value.keys() != set(IMPEDIMENT_FIELDS)
            or any(not isinstance(text, str) or not text.strip() for text in value.values())
            or value['category'] not in IMPEDIMENT_CATEGORIES):
        raise Failure('invalid_impediment', 'Supply a valid category, operation, observation, impact and resolution')
    return {key: value[key].strip() for key in IMPEDIMENT_FIELDS}


def substantiated(impediment, evidence):
    if not impediment:
        return False
    category = impediment['category']
    return category in SAFE_STOPS or bool(evidence and category not in ('unknown', 'missing_deliverable'))


def incomplete(progress):
    """Whether the observed worktree leaves the assignment's scope or its protected inputs."""
    inputs = progress['protected_inputs']
    return (progress.get('error') or progress['outside_scope'] or inputs['changed_paths']
            or not inputs['retained_intact'])


def stale_proof(dispatch, evidence):
    excluded = dispatch.get('fresh_after_repair')
    return excluded is not None and not any(e.get('sha256') not in excluded for e in evidence)


def needs_change(dispatch, evidence):
    """Whether completing needs a product change: implementation work, unless a recheck bound at dispatch is met."""
    if not implementation(dispatch):
        return False
    recheck = dispatch.get('recheck')
    if not recheck:
        return True
    # Old dispatches kept the exclusion set on the recheck itself.
    excluded = recheck.get('exclude', dispatch.get('fresh_after_repair', ()))
    return not any(e.get('sha256') not in excluded for e in evidence)


def disposition_of(fields):
    """The disposition a submission asks for, and its validated impediment."""
    status = fields.get('status')
    impediment = impediment_of(fields)
    disposition = fields.get('disposition', 'COMPLETE' if status == 'COMPLETE' else
                             'IMPEDIMENT' if impediment else 'NO_PROGRESS')
    if disposition not in DISPOSITIONS or status != ('COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'):
        raise Failure('invalid_outcome', 'Status and assignment disposition conflict')
    if impediment and disposition != 'IMPEDIMENT':
        raise Failure('invalid_impediment', 'Report impediments with the IMPEDIMENT disposition')
    if 'handoff' in fields and disposition != 'PARTIAL':
        raise Failure('invalid_outcome', 'Handoff is only valid for PARTIAL')
    return disposition, impediment


def _checkpoint(dispatch, fields, disposition, impediment, progress, evidence, proof):
    def reject(reason):
        raise Failure('continuation_required', 'Continue the current assignment. ' + reason)

    if disposition == 'IMPEDIMENT':
        if not substantiated(impediment, evidence):
            reject('Describe a concrete impediment and retain diagnostics, or report an explicit unsuccessful attempt.')
        if impediment['category'] in SAFE_STOPS:
            return disposition
    if disposition == 'NO_PROGRESS' and 'disposition' not in fields:
        reject('Report NO_PROGRESS explicitly with diagnostic evidence.')
    if disposition == 'PARTIAL':
        handoff = fields.get('handoff')
        if (not isinstance(handoff, dict) or handoff.keys() != {'category', 'reason'}
                or handoff['category'] not in HANDOFFS or not isinstance(handoff['reason'], str)
                or len(handoff['reason'].split()) < 2):
            reject('PARTIAL requires a concrete handoff: dependency_repair, resource_limit or authorized_pause.')
    advance = disposition in ('COMPLETE', 'PARTIAL')
    if advance:
        if incomplete(progress):
            reject('Restore approved inputs and resolve changes outside the checkpoint scope.')
        if disposition == 'PARTIAL' or not dispatch.get('recheck') or progress['changed_paths']:
            excluded = dispatch.get('milestone_exclude', {})
            if not any(pair['before'] != pair['after'] and pair['after'] not in excluded.get(name, ())
                       for name, pair in progress['fingerprints'].items()):
                reject('Make a substantive scoped product change, not a cosmetic edit or reversion.')
    executed = proof(advance)
    if not executed:
        reject('Retain fresh execution output in scratch_dir, separate from source and outcome text.' if advance
               else 'Retain diagnostic evidence in scratch_dir, separate from source and outcome text.')
    progress['execution_proof'] = executed
    return disposition


def progress_decision(dispatch, fields, requested, progress, evidence, refs, proof):
    """The disposition this submission publishes, or Failure('continuation_required') with what to do next.

    `requested` is disposition_of(fields); `progress` is the worktree observation, `evidence` the submitted
    references and `refs` the well-formed ones; `proof(fresh)` returns the execution output retained for it.
    """
    disposition, impediment = requested
    changed = bool(progress['changed_paths'])
    if disposition == 'COMPLETE' and progress['outside_scope']:
        raise Failure('outside_scope', 'Completion cannot include changes outside the assigned write scope')
    if dispatch.get('persistence'):
        return _checkpoint(dispatch, fields, disposition, impediment, progress, evidence, proof)
    requires_change = needs_change(dispatch, refs)
    if disposition == 'COMPLETE':
        # ADR-003: a completion that does not qualify is refused, never published as another disposition.
        reason = ('Restore approved inputs and resolve changes outside the assigned scope.'
                  if 'progress_baseline' in dispatch and incomplete(progress) else
                  'Retain fresh execution output from after the repair.' if stale_proof(dispatch, refs) else
                  'Make the scoped product change. A check of existing behaviour completes only when the dispatch '
                  'binds a recheck.' if requires_change and not changed else None)
        if reason:
            raise Failure('continuation_required', 'Continue the current assignment. ' + reason +
                          ' If the attempt failed, report NO_PROGRESS with diagnostic evidence.')
    elif disposition == 'IMPEDIMENT' and not substantiated(impediment, evidence):
        disposition = 'NO_PROGRESS'
    elif disposition == 'PARTIAL' and not (changed or evidence and not requires_change):
        disposition = 'NO_PROGRESS'
    return disposition


def validate_progress(dispatch, outcome):
    """Check a published original against the same rules. Returns False for originals that predate progress capture."""
    disposition = outcome.get('disposition')
    if disposition is None and 'progress_baseline' not in dispatch:
        return False  # Historical originals predate progress capture; retain their existing gates.
    if disposition not in DISPOSITIONS or outcome['status'] != ('COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'):
        raise Failure('invalid_outcome', 'Status and assignment disposition conflict')
    if disposition == 'IMPEDIMENT' and not substantiated(impediment_of(outcome), outcome.get('evidence')):
        raise Failure('invalid_impediment', 'Impediment is not substantiated')
    if disposition != 'COMPLETE' and not (dispatch.get('persistence') and disposition == 'PARTIAL'):
        return False
    if 'progress_baseline' not in dispatch:
        if implementation(dispatch):
            raise Failure('invalid_progress', 'Implementation has no dispatch baseline')
        return False
    progress = outcome.get('progress', {})
    if (incomplete(progress) or stale_proof(dispatch, outcome['evidence'])
            or needs_change(dispatch, outcome['evidence']) and not progress['changed_paths']):
        raise Failure('invalid_progress', 'Completion lacks clean scoped progress')
    return True


# Progress observation (cli/_progress.py).

def status_of(disposition):
    """The outcome status a disposition publishes: COMPLETE, or BLOCKED for every other disposition."""
    return 'COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'


def tracks_progress(role):
    """Whether a dispatch of this lane pins a progress baseline: every lane but the review seats."""
    return role not in REVIEW_LANES


def approved_input_refs(fields):
    """The approved round decisions a producer dispatch protects, by round link."""
    refs = dict(fields.get('approved_inputs') or {})
    if fields.get('approved_tests'):
        tests = fields['approved_tests']
        refs[tests['path']] = tests
    return refs


def approved_verdicts(ref, decision):
    """The verdict outcomes of an approved input's round by digest, refusing a round whose binding changed."""
    if ref['binding'] != decision.get('binding'):
        raise Failure('invalid_progress', 'Approved input binding changed')
    return {item.get('outcome_sha256'): item['outcome'] for item in decision['assignments']}


def approved_verdict(verdicts, digest):
    """The outcome an approved verdict digest names, refusing one that left its round."""
    if digest not in verdicts:
        raise Failure('invalid_progress', 'Approved input verdict disappeared')
    return verdicts[digest]


def snapshot_protection(snapshot, artifacts):
    """The protected state of each approved snapshot path: its mode and retained digest, or None when removed."""
    return {name: None if entry is None else {'mode': entry['mode'], 'sha256': artifacts[entry['artifact']]}
            for name, entry in snapshot.items()}


def path_unchanged(name, after, oid, dirty, previous):
    """Whether a candidate path still matches the baseline: its dirty capture, its committed blob, or its absence."""
    if name in dirty:
        return after == dirty[name]
    if previous:
        return oid == previous
    return after is None


def publication_inputs(dispatch, refs, captured, authored):
    """The worktree paths a submission's evidence publishes rather than changes.

    `captured[i]` and `authored[i]` are the worktree origins of `refs[i]` (any capture, and authored
    captures only), or None. Capturing an explicit deliverable alongside a separate result must not
    hide a measured change; broad scopes and authored inputs stay excluded.
    """
    inputs = {name for name in authored if name}
    if not dispatch.get('persistence'):
        writes = dispatch.get('progress_baseline', {}).get('writes', ()) if implementation(dispatch) else ()
        results = {ref['sha256'] for ref, name in zip(refs, captured) if ref.get('sha256') and not name}
        for ref, name in zip(refs, captured):
            if name and (name not in writes or not results or results == {ref.get('sha256')}):
                inputs.add(name)
    return inputs


def require_unchanged_progress(recorded, current):
    """Refuse an unaccepted original whose worktree progress changed since it was submitted."""
    if incomplete(current) or recorded['changed_paths'] != current['changed_paths']:
        raise Failure('progress_mismatch', 'Worktree progress changed since submission')


# Dispatch preparation (cli/dispatch.py).

PRODUCER_LANES = ('author', 'fixer')
SHA256 = re.compile(r'[0-9a-f]{64}')


def require_registered_round(brief, opened, link):
    """Refuse a dispatch round the pinned ticket brief does not register, or a brief without a route."""
    if (any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket'))
            or link not in brief['rounds'] or not brief['routes']):
        raise Failure('invalid_brief', 'Unregistered dispatch round')


def require_on_route(fields, active):
    """Refuse a round whose gate, mode, checklist or scope lies outside the active delivery route."""
    gate, scope = fields['gate'], fields['scope']
    if (gate not in ('architecture', 'tests', 'code', 'documentation', 'final')
            or fields['mode'] != active['mode'] or fields.get('checklist', False) != active['checklist']
            or (gate == 'final') != (active['mode'] == 'light' or active['checklist'])
            or (gate in ('tests', 'code') and (scope != 'ticket') != active['staged'])
            or (gate == 'documentation' and not active['docs_required'])):
        raise Failure('invalid_route', 'Round is outside the active delivery route')


def require_after_prerequisites(refs, rounds, link):
    """Refuse a producer round registered before the rounds whose approvals it consumes."""
    if not refs.keys() <= set(rounds[:rounds.index(link)]):
        raise Failure('invalid_gate', 'Open a producer round after its prerequisites')


def require_after_tests(tests, rounds, link):
    """Refuse an implementation round registered before its approved tests round."""
    if link not in rounds or tests['path'] not in rounds[:rounds.index(link)]:
        raise Failure('invalid_gate', 'Open a production round after its approved tests')


def require_review_input(path, name, parent, parts, producers):
    """Refuse workflow history as a review input: producer outcomes, attempt outcomes, ledgers, review control, feedback.

    `path` is the input's delivery-root-relative path, `name` and `parent` its file and directory names,
    `parts` its relative parts; `producers` are the review's accepted producers.
    """
    if (any(path == producer['path'] for producer in producers)
            or (name == 'outcome.md' and parent.startswith('attempt-'))
            or 'review-control' in parts or 'feedback' in parts
            or name in ('verdict.md', 'ticket-run.md', 'round.md', 'dispatch.md')):
        raise Failure('invalid_manifest', 'Review inputs cannot include workflow history')


def evidence_roles(fields, inputs, verified, observations, matches_baseline):
    """The purpose label of each review evidence path: follow copied baseline bytes, keep candidate eligibility path-specific.

    `verified` are the verified predecessor decisions by (gate, scope); `matches_baseline(observations,
    digest, revision)` answers whether a log's recorded revisions are that baseline's.
    """
    labels = {}
    copies = {}
    for item in inputs['evidence']:
        copies.setdefault(item['sha256'], []).append(item['path'])

    def baseline(source, scope):
        proof = source.get('proof')
        if not isinstance(proof, dict):
            return
        classification = proof.get('baseline')
        revision = source.get('revision' if scope.startswith('slice-') else 'baseline_revision')
        if not revision or classification not in ('red', 'existing', 'not_applicable'):
            return
        for item in source['evidence']:
            checks = [name for name in ('baseline_setup', 'baseline') if proof.get(name + '_evidence') == item['path']]
            if checks and (source is not inputs or matches_baseline(observations, item['sha256'], revision)):
                for path in copies.get(item['sha256'], ()):
                    purpose = f'({classification})' if 'baseline' in checks else '(setup only)'
                    labels.setdefault(path, []).append(f"Predecessor {revision} {purpose}: {', '.join(checks)}")

    for (gate, scope), prior in verified.items():
        if gate == 'tests' and scope != 'plan':
            baseline(prior['inspection']['inputs'], scope)
    if fields['gate'] in ('tests', 'final') and fields['scope'] != 'plan' and not fields.get('checklist'):
        baseline(inputs, fields['scope'])
    for digest, paths in copies.items():
        for revision in observations['baselines'].get(digest, ()):
            if isinstance(revision, str) and re.fullmatch('[a-f0-9]{40}(?:[a-f0-9]{24})?', revision):
                for path in paths:
                    parts = labels.setdefault(path, [])
                    if not any(p.startswith(f'Predecessor {revision} ') for p in parts):
                        parts.append(f'Predecessor {revision} (recorded baseline check)')
    if observations['candidate_evidence'] and inputs.get('revision'):
        green = set(observations['green'])
        proof = inputs.get('proof')
        eligible = set(observations['candidate_evidence'])
        for item in inputs['evidence']:
            path = item['path']
            if path not in eligible:
                continue
            if path not in green:
                labels.setdefault(path, []).append(f"Eligible for replay on {inputs['revision']}; not setup or behavior proof")
                continue
            checks = [name for name in ('setup', 'behavior')
                      if isinstance(proof, dict) and proof.get(name + '_evidence') == path]
            if checks or inputs['revision'] in observations['revisions'].get(item['sha256'], ()):
                label = f"Candidate {inputs['revision']}: {', '.join(checks) or 'recorded observation'}"
            else:
                label = f"Eligible for setup or behavior on {inputs['revision']}; verify actual revision and results"
            labels.setdefault(path, []).append(label)
    return {path: '; '.join(parts) for path, parts in labels.items()}


def require_attempt(attempt):
    """Refuse an attempt ordinal that is not a positive integer."""
    if type(attempt) is not int or attempt < 1:
        raise Failure('invalid_attempt', 'Attempt must be positive')


def require_assignable(fields, role):
    """Refuse an assignment the round cannot receive: preflight inputs, or production under a checklist."""
    if fields['gate'] == 'inputs':
        raise Failure('invalid_round', 'Preflight inputs cannot receive assignments')
    if fields.get('checklist') and role in PRODUCER_LANES:
        raise Failure('invalid_round', 'A checklist permits verification, not implementation')


def check_ledger_entry(item):
    """Refuse a malformed assignment entry of a round ledger."""
    if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
            not isinstance(item.get('writer'), str) or item.get('role') not in LANES or
            type(item.get('attempt')) is not int or item['attempt'] < 1 or
            not isinstance(item.get('sha256'), str) or
            not SHA256.fullmatch(item['sha256'])):
        raise Failure('invalid_round', 'Malformed assignment metadata')
    component(item['assignment'])
    component(item['writer'])


def require_new_assignment(assignments, assignment, role, attempt):
    """Refuse an assignment id, or a lane attempt, the round already registers."""
    if any(item.get('assignment') == assignment or
           (item.get('role') == role and item.get('attempt') == attempt) for item in assignments):
        raise Failure('assignment_exists', 'Assignment or role attempt already registered')


def needs_approved_inputs(gate, role):
    """Whether a dispatch binds its predecessors' approvals: production of tests or documentation."""
    return gate in ('tests', 'documentation') and role in PRODUCER_LANES


def needs_approved_tests(gate, role):
    """Whether a dispatch binds its approved tests: production of code."""
    return gate == 'code' and role in PRODUCER_LANES


# Launch claims and settlement (cli/dispatch.py).

# The validation failures that let an authorized settlement retire a published but unsupported original.
RETIRABLE_VIOLATIONS = ('invalid_frontmatter', 'outcome_identity', 'invalid_outcome', 'invalid_verdict',
                        'invalid_evidence', 'review_independence', 'missing_receipt', 'invalid_receipt',
                        'progress_mismatch')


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


def require_never_launched(claim, state, outcome_exists, receipt, writer_inactive, digest):
    """Refuse a never-launched attestation the claim, launch state, outcome, receipt or arguments contradict."""
    if (claim or state not in (None, 'not_started') or outcome_exists
            or receipt is not None or writer_inactive or digest is not None):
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


# Writer executions (cli/execution.py).

EXECUTION_TERMINAL = ('released', 'retired')
EXECUTION_CLOSED = ('legacy', *EXECUTION_TERMINAL)
# The worker environment an execution must agree with, as SOFTWARE_FACTORY_<name>: field.
EXECUTION_ENVIRONMENT = (('RUN_ID', 'run'), ('TICKET_ID', 'ticket'), ('ASSIGNMENT_ID', 'assignment'),
                         ('WORKER_NAME', 'writer'), ('ATTEMPT', 'attempt'), ('DELIVERY_RECORD', 'record'))


def require_coordinator(dispatch, executing, managed, component_name):
    """Refuse a reservation from the dispatch's own execution, or from a managed process that is no coordinator."""
    if executing == dispatch or managed and component_name not in (FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR):
        raise Failure('execution_stale', 'Only a coordinator may reserve a new execution')


def execution_binding(dispatch, fields, digest, claim, claim_sha, worktree):
    """The reserved execution of a dispatch and claim, refusing a claim that differs from its dispatch."""
    identity = {key: fields[key] for key in ('record', 'run', 'ticket', 'assignment', 'attempt', 'outcome')}
    if 'orchestrator' in fields:
        identity.update(role='ticket_orchestrator', scope='ticket', writer=fields['orchestrator'])
    else:
        identity.update({key: fields[key] for key in ('writer', 'role', 'scope', 'gate', 'round', 'binding', 'prerequisite')})
    expected = dict(dispatch=dispatch, assignment=identity['assignment'], name=identity['writer'], outcome=identity['outcome'])
    if (any(claim.get(k) != v for k, v in expected.items()) or type(claim['generation']) is not int
            or claim['generation'] != identity['attempt'] or claim['generation'] < 1
            or not isinstance(claim['execution_id'], str) or str(UUID(claim['execution_id'])) != claim['execution_id']):
        raise Failure('execution_invalid', 'Execution differs from its original dispatch')
    return dict(identity, dispatch=dispatch, dispatch_sha256=digest, claim_sha256=claim_sha,
                execution_id=claim['execution_id'], generation=claim['generation'], worktree=worktree, state='reserved')


def legacy_launch(events, claim):
    """Whether a launch predates the execution protocol, refusing a managed one missing its reservation or identity.

    `events` are the execution events present, by state; `claim` has passed `check_launch_claim`, or is
    empty when no claim exists.
    """
    if not events and not {'execution_id', 'generation'}.intersection(claim):
        return True
    if 'reserved' not in events or not {'execution_id', 'generation'} <= claim.keys():
        raise Failure('execution_invalid', 'Incomplete launch: reconcile the original reservation and claim')
    return False


def check_closing_event(name, state, event):
    """Refuse a release without an active, published execution, or a retirement after release or without a reason."""
    if name == 'released':
        if state != 'active' or not event.get('outcome_sha256'):
            raise Failure('execution_invalid', 'Release without an active execution and publication')
    elif state == 'released' or not isinstance(event['reason'], str) or not event['reason'].strip():
        raise Failure('execution_invalid', 'Invalid retirement history')


def execution_closed(state):
    """Whether an execution state no longer holds writer authority: legacy, released or retired."""
    return state in EXECUTION_CLOSED


def require_execution(info, dispatch, execution_id, generation):
    """Refuse a process that is not the assigned execution, dispatch and generation."""
    if (not info.get('execution_id') or dispatch != info['dispatch']
            or execution_id != info['execution_id'] or generation != str(info['generation'])):
        raise Failure('execution_stale', 'Expected the assigned execution, dispatch and generation')


def require_execution_environment(info, environ):
    """Refuse a worker environment whose run, ticket, assignment, writer, attempt or record differs from the execution."""
    for key, field in EXECUTION_ENVIRONMENT:
        if environ.get('SOFTWARE_FACTORY_' + key) not in (None, '', str(info[field])):
            raise Failure('execution_stale', f'Execution {field} differs from the reserved launch')


def require_slot(entries, expected):
    """Refuse an execution that no longer owns exactly one matching delivery or worker slot."""
    if len(entries) != 1 or not isinstance(entries[0], dict) or any(entries[0].get(k) != v for k, v in expected.items()):
        raise Failure('execution_stale', 'Execution no longer owns its assigned delivery or worker slot')


def unmanaged_legacy(info, managed):
    """Whether a legacy execution runs outside the execution protocol, so no authority applies."""
    return info['state'] == 'legacy' and not managed


def require_active(info, settled):
    """Refuse writer authority to an execution that is not active, or whose dispatch is settled."""
    if info['state'] != 'active' or settled:
        raise Failure('execution_stale', f"Execution {info['execution_id']} is {info['state']}; writer authority denied")


def require_retirement(info, reason, component_name, execution_id, generation):
    """Refuse a retirement without a reason, from a worker, or of another execution or generation."""
    if (not reason.strip() or component_name == 'worker'
            or info.get('execution_id') != execution_id or info.get('generation') != generation):
        raise Failure('execution_stale', 'Retirement requires the exact execution and an independent decision')


def require_worktree(info, worktree):
    """Refuse a transition from another worktree than the authorized one."""
    if info['worktree'] is not None and info['worktree'] != worktree:
        raise Failure('execution_stale', 'Use the original authorized worktree')


def replayed(current, target, info, reason):
    """Whether the transition already happened, refusing a retirement replay with another reason."""
    if current != target:
        return False
    if target == 'retired' and reason != info['reason']:
        raise Failure('execution_conflict', 'Conflicting replay of an immutable writer decision')
    return True


def require_transition(current, target):
    """Refuse a transition out of a closed state, or a release of an execution that is not active."""
    if current not in ('reserved', 'active') or target == 'released' and current != 'active':
        raise Failure('execution_stale', f'Cannot transition {current} execution to {target}')


def require_pinned_launch(opened, info, settled):
    """Refuse an activation for another run or ticket than the pin, or of a settled dispatch."""
    if any(opened[k] != info[k] for k in ('run', 'ticket')) or settled:
        raise Failure('execution_stale', 'Launch does not match the pinned delivery')


def require_ticket_handoff(fields, info):
    """Refuse a ticket handoff without a final status, or that differs from its execution."""
    if (fields.get('status') not in ('COMPLETE', 'BLOCKED') or
            any(fields.get(k) != info[k] for k in ('dispatch', 'dispatch_sha256', 'claim_sha256', 'writer', 'assignment', 'attempt'))):
        raise Failure('execution_held', 'Ticket handoff differs from the original execution')


# Artifact publication (cli/artifact.py, cli/_publication.py, cli/_submission.py).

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
    step = dispatch.get('milestone') or next((s for s in dispatch.get('steps', ()) if s['id'] == dispatch.get('step')),
                                             None)
    return [step['check']] if step else []


def source_purpose(kind, relative, roles, snapshotted, gate, inputs):
    """The purpose a review source shows the reviewer, or None: an evidence label, or a candidate snapshot file."""
    if kind == 'current_evidence':
        return roles.get(relative, 'Supporting evidence (no designated proof role)')
    if kind == 'current_artifact' and snapshotted and gate in ('code', 'final', 'documentation'):
        return f"Candidate {inputs['revision']}: snapshot file"
    return None


# Handoffs (cli/handoff.py).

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


def require_seat(role, mode):
    """Refuse a review seat the workflow mode does not have."""
    if mode not in ('light', 'full') or role not in REVIEW_SEATS[mode]:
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

    Reviewers stay distinct from producers and from the other review seat on overlapping work, and an
    implementer may not correct tests.
    """
    gate, scope = fields['gate'], fields['scope']
    implementation_work = prior_gate in ('code', 'final')
    overlap = (gate == prior_gate or implementation_work and gate in ('code', 'final')
               or prior_gate == 'final' and gate == 'tests' and scope != 'plan') and (
        scope == prior_scope or scope in ('ticket', 'cumulative') or prior_scope in ('ticket', 'cumulative'))
    review_conflict = overlap and ((role in REVIEW_LANES) != (prior_role in REVIEW_LANES) or
                                   (role, prior_role) in (('contextual-a', 'fresh-b'), ('fresh-b', 'contextual-a')))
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
    if (role in REVIEW_LANES) != ('manifest' in fields):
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


# Continuity of interrupted workers (cli/continuity.py).
#
# `settled` is the runtime adapter's settled agent states. Observations a command makes only on
# the branch that needs them are callables, so it reads no more than before.

# The outcome statuses whose receipt a settled worker's coordinator may be woken for.
WAKE_STATUSES = ('COMPLETE', 'APPROVED', 'REQUEST_CHANGES')


def published_worker(launch_state, accepted, status, execution_state, runtime, settled):
    """A worker's continuity once its outcome exists: (state, publication, action, wake).

    Refuses an accepted handoff whose launch state is not accepted. An unaccepted outcome waits for
    its execution's release; `wake` says whether its coordinator may be woken for the receipt.
    """
    if accepted and launch_state != 'accepted':
        raise Failure('continuity_original', 'Accepted handoff failed original validation')
    if accepted:
        return 'settled', 'accepted', None, False
    if execution_state not in ('legacy', 'released', 'retired'):
        return 'waiting', 'ready', 'await_release', False
    return 'settled', 'ready', 'validate_handoff', status in WAKE_STATUSES and runtime in settled


def unpublished_worker(accepted, claimed, launch_state, runtime, execution_state, session, settled, *,
                       partial, premature_exit, continued):
    """A worker's continuity while its outcome is missing: (state, publication, action).

    `partial()` says whether a receipt was published without its outcome; `premature_exit()` whether
    a second clean exit was recorded; `continued()` whether a continuation was claimed.
    """
    if accepted:
        raise Failure('continuity_original', 'Accepted outcome is missing')
    partial = partial()
    if not claimed and (partial or launch_state not in ('not_started', 'unclaimed')):
        raise Failure('continuity_original', 'No matching launch claim for this state')
    state = 'interrupted' if runtime in settled else runtime
    if state == 'missing' and not partial and execution_state == 'active' and session:
        return state, 'missing', 'reconcile_absence'
    if state in ('interrupted', 'missing') and not partial and premature_exit():
        return state, 'missing', 'reconcile_retirement'
    if state == 'interrupted' and not partial and continued():
        return state, 'missing', 'reconcile_continuation'
    return (state, 'partial' if partial else 'missing',
            'reconcile_publication' if state in ('interrupted', 'missing') else None)


def continuation_stop(stop, resumed, prior_sha256, worker, published):
    """What a worker continuation does with a native stop: (marker, action).

    `marker` is None to only report, 'continue' to claim the first clean stop, or 'exit' to record the
    resumed turn's exit. `prior_sha256` is the digest of the claimed continuation, None when unclaimed;
    `published()` whether the outcome or its receipt exists.
    """
    if resumed is not None and stop is None:
        raise Failure('continuity_held', 'Expected the session that resumed the assignment')
    if stop is None or prior_sha256 is not None and resumed is None:
        # Observing a claim, even after a restart, does not prove that its turn ran.
        return None, 'reconcile_continuation' if prior_sha256 is not None else 'continue_current_assignment'
    session, file = stop
    host = worker['session']
    if (worker['execution_state'] != 'active' or host.get('id') != session or host.get('path', file) != file
            or published()):
        raise Failure('continuity_held', 'Expected the active unpublished execution in its exact session')
    if resumed is not None:
        if prior_sha256 is None or prior_sha256 != resumed:
            raise Failure('continuity_held', 'Cannot identify the resumed continuation')
        return 'exit', 'reconcile_retirement'
    return 'continue', 'continue_current_assignment'


def require_continuable(fields, review):
    """Refuse continuing an assignment that is neither implementation nor review."""
    if not review and not implementation(fields):
        raise Failure('continuity_held', 'Only implementation and review assignments can continue')


def require_reconciled_owner(ticket, settled):
    """Refuse continuing a worker while its ticket owner is not settled or working with a delivery."""
    if ticket.get('coordinator') not in (*settled, 'working') or 'delivery' not in ticket:
        raise Failure('continuity_held', 'Reconcile the ticket owner first')


def require_interrupted(delivery, worker):
    """Refuse continuing a worker that is not the interrupted, unpublished cause of its delivery's attention."""
    if (delivery['state'] != 'attention' or not worker or worker['state'] != 'interrupted'
            or worker['publication'] != 'missing'
            or worker['action'] not in ('reconcile_publication', 'reconcile_continuation')
            or {v['code'] for v in delivery['violations']} != {'outcome_missing'}):
        raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')


def continuation_peers(worker, workers, assignments, role, review):
    """The closed writers beside a continuing worker, and the active contextual peer a fresh seat runs beside.

    Independent seats in the same bound round may review concurrently, never another implementation
    writer, another attempt or an uncertain publication. Returns (closed, active_peer).
    """
    peers = {row['dispatch'] for row in assignments
             if review and row['role'] in REVIEW_LANES and row['role'] != role}
    closed = []
    active_peer = None
    for other in workers:
        if other is worker:
            continue
        if other['publication'] in ('accepted', 'retired'):
            closed.append(other)
        elif not (other['dispatch'] in peers and other['publication'] in ('missing', 'ready')
                  and other['state'] in ('unclaimed', 'working', 'interrupted', 'waiting', 'settled')
                  and other.get('pane') != worker['pane']):
            raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')
        elif role == 'fresh-b' and (other['runtime'] == 'working' or
                other['state'] == 'interrupted' and other['execution_state'] == 'active'):
            if active_peer or other['execution_state'] != 'active':
                raise Failure('continuity_held', 'Reconcile the active contextual review execution')
            active_peer = other
    return closed, active_peer


def unattributed(closed, active_peer, predecessors):
    """The closed writers still to reconcile beside a working contextual peer.

    A retained session reports its current activity for every old launch. Attribute it only to the
    exact successor verified by the native chain: drop its accepted predecessors in the same live session.
    """
    if active_peer['runtime'] != 'working':
        return closed
    return (w for w in closed if not (
        w['dispatch'] in predecessors and w['publication'] == 'accepted' and w['runtime'] == 'working'
        and w.get('instance') == 'live' and w['pane'] == active_peer['pane']
        and w['session']['id'] == active_peer['session'].get('id')))


def require_delivery_authority(factory_run, planning, status):
    """Refuse continuing without active delivery authority: a factory run needs its planning ticket In Progress.

    `status()` reads the planning ticket's status.
    """
    if factory_run and not planning or planning and status() != 'In Progress':
        raise Failure('continuity_held', 'Expected active delivery authority')


def require_original_approvals(fields, approved_tests):
    """Refuse continuing code production whose test approvals changed; `approved_tests()` reads the current ones."""
    if fields['gate'] == 'code' and fields.get('approved_tests') != approved_tests():
        raise Failure('continuity_held', 'Reconcile original test approvals')


def require_assigned_model(fields, model):
    """Refuse continuing on another model than the one assigned."""
    if fields.get('model') != model:
        raise Failure('continuity_held', 'Reconcile the assigned model')


# Feedback (cli/feedback.py).

FEEDBACK_FIELDS = {'id', 'actor_role', 'run', 'ticket', 'observation', 'impact', 'affected_tool'}
_SECRET = re.compile(r"(?i)(?:\b(?:password|secret|api[_ -]?key|token|authorization)\s*[:=]\s*\S+|\bBearer\s+\S+)")


def sanitized(value):
    """Whether feedback text is one non-blank line, without elision or anything that looks like a secret."""
    return (isinstance(value, str) and bool(value.strip()) and '\n' not in value and '\r' not in value
            and '...' not in value and not _SECRET.search(value))


def entry_ids(value):
    """The feedback entry ids a comma-separated list names, refusing duplicates and malformed ids."""
    ids = [item.strip() for item in value.split(',')]
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*:[1-9][0-9]*', item) for item in ids):
        raise Failure('invalid_feedback', 'Expected distinct comma-separated assignment:sequence IDs')
    return set(ids)


def authorized_assignments(data):
    """The authorized feedback writers by assignment, from the assignments JSON, refusing incomplete or duplicate entries."""
    if not isinstance(data, dict) or not isinstance(data.get('assignments'), list):
        raise Failure('invalid_assignments', 'Assignments JSON must contain an assignments list')
    rows = {}
    for item in data['assignments']:
        if not isinstance(item, dict) or any(not sanitized(item.get(key)) for key in ('assignment', 'writer', 'run', 'ticket', 'role')):
            raise Failure('invalid_assignments', 'Authorized assignment entry is incomplete')
        try:
            identifier = component(item['assignment'])
        except Failure:
            raise Failure('invalid_assignments', 'Authorized assignment identifier is invalid') from None
        if identifier in rows:
            raise Failure('invalid_assignments', 'Duplicate authorized assignment')
        rows[identifier] = {key: item[key] for key in ('writer', 'run', 'ticket', 'role')}
    return rows


def feedback_entries(fields, stem, authorized, ids):
    """The sanitized entries of one feedback original and its violations, as (entries, violations).

    `stem` is the original's file stem, `authorized` the authorized writers (or None to accept any) and
    `ids` the entry ids already collected, which this adds to.
    """
    entries, violations = [], []
    assignment, writer = fields.get('assignment'), fields.get('writer')
    base = {key: fields.get(key) for key in ('run', 'ticket', 'role')}
    if (not isinstance(assignment, str) or stem != assignment or not isinstance(writer, str) or
            not all(sanitized(value) for value in base.values())):
        return entries, [{'code': 'invalid_feedback', 'message': 'Invalid assignment identity'}]
    try:
        component(assignment)
    except Failure:
        return entries, [{'code': 'invalid_feedback', 'message': 'Invalid assignment identity'}]
    if authorized is not None and (assignment not in authorized or authorized[assignment] != {'writer': writer, **base}):
        return entries, [{'code': 'unauthorized_feedback', 'message': 'Feedback assignment is not authorized'}]
    items = fields.get('entries')
    if not isinstance(items, list) or not items:
        return entries, [{'code': 'invalid_feedback', 'message': 'Feedback entries are missing'}]
    for item in items:
        if not isinstance(item, dict) or set(item) - (FEEDBACK_FIELDS | {'suggestion'}) or not FEEDBACK_FIELDS <= set(item):
            violations.append({'code': 'invalid_feedback', 'message': 'Invalid feedback entry'})
            continue
        identifier = item.get('id')
        if (not isinstance(identifier, str) or not re.fullmatch(re.escape(assignment) + r':[1-9][0-9]*', identifier)
                or identifier in ids):
            violations.append({'code': 'duplicate_feedback_id', 'message': 'Invalid or duplicate feedback ID'})
            continue
        projected = {key: item.get(key) for key in FEEDBACK_FIELDS}
        if (projected['run'] != base['run'] or projected['ticket'] != base['ticket'] or
                projected['actor_role'] != f"{writer}/{base['role']}" or
                not all(sanitized(value) for key, value in projected.items() if key != 'id') or
                ('suggestion' in item and not sanitized(item['suggestion']))):
            violations.append({'code': 'invalid_feedback', 'message': 'Feedback entry is not sanitized or lacks authorized context'})
            continue
        ids.add(identifier)
        projected['assignment'], projected['writer'] = assignment, writer
        if 'suggestion' in item:
            projected['suggestion'] = item['suggestion']
        entries.append(projected)
    return entries, violations


# Moved from cli/git.py: the write scope a worker declares, and what its workspace preflight refuses.

def scope_paths(values):
    """The declared scope, refused unless every entry is a repository-relative literal path."""
    for value in values:
        segments = value.split('/')
        if (not value or value.startswith('/') or '..' in segments or value.startswith(':')
                or all(segment in ('', '.') for segment in segments)):
            raise Failure('invalid_path', f'Expected a repository-relative literal path: {value}')
    return values


def in_scope(path, scope):
    """Whether a repository path lies in a declared scope entry or below it."""
    return any(path == prefix.rstrip('/') or path.startswith(prefix.rstrip('/') + '/') for prefix in scope)


def preflight_violations(branch, base, base_is_ancestor, outside_scope):
    """What a work branch's preflight refuses: an unrelated base, a detached HEAD, the base itself, out-of-scope changes."""
    problems = []
    if base and not base_is_ancestor:
        problems.append({'code': 'base_not_ancestor', 'message': 'Agreed base is not an ancestor of HEAD'})
    if not branch:
        problems.append({'code': 'detached_head', 'message': 'A dedicated work branch is required'})
    if base and base == branch:
        problems.append({'code': 'base_branch', 'message': 'Current branch is the agreed base'})
    if outside_scope:
        problems.append({'code': 'outside_scope', 'message': 'Worktree has changes outside the declared scope'})
    return problems


def preflight_judgment(base, scope):
    """What the coordinator still has to judge after a work branch's preflight."""
    judgment = ['Confirm branch ownership, scope, worktree isolation and separate commit, push and PR authorizations']
    if not base:
        judgment.append('Identify and verify the agreed base')
    if not scope:
        judgment.append('Identify the approved scope and classify existing changes')
    return judgment


RUN_EVIDENCE = '.sdlc/orchestrations'


def is_run_evidence(path):
    """Whether a repository path is local orchestration evidence, which is never committed or published."""
    return path == RUN_EVIDENCE or path.startswith(RUN_EVIDENCE + '/')


def planning_violations(mismatch, pr, pr_evidence):
    """What a planning base check refuses, and what it leaves to judgment.

    pr is the pull request as the host reported it, or None when none was named.
    """
    problems, judgment = [], []
    if mismatch:
        problems.append({'code': 'planning_content_mismatch',
                         'message': 'Approved artifacts are missing or differ on the planning base'})
    if pr is not None:
        if pr.get('state') != 'MERGED' or not pr.get('mergedAt'):
            problems.append({'code': 'planning_pr_not_merged', 'message': 'Planning PR is not merged'})
        judgment.append('Confirm the PR and its base correspond to the agreed planning repository and base')
    elif pr_evidence:
        judgment.append('Verify merged planning PR evidence and its relationship to the agreed planning base')
    else:
        problems.append({'code': 'planning_pr_proof_missing', 'message': 'Merged planning PR proof is required'})
    return problems, judgment


def checkpoint_violations(outside, evidence, red, all_commits_green, scope):
    """What a milestone checkpoint refuses, and what it leaves to judgment."""
    problems = []
    if outside:
        problems.append({'code': 'outside_scope', 'message': 'Staged changes include paths outside the declared scope'})
    if evidence:
        problems.append({'code': 'run_evidence_staged', 'message': 'Local orchestration evidence must not be committed'})
    if red and all_commits_green:
        problems.append({'code': 'red_checkpoint',
                         'message': 'A standalone RED checkpoint conflicts with the all-commits-green policy'})
    judgment = ['Confirm milestone approval, commit authorization, and whether staged content belongs to scope']
    if not scope:
        judgment.append('Identify the approved scope')
    return problems, judgment


def delivery_violations(outside, outgoing, scope):
    """What an outgoing delivery check refuses, and what it leaves to judgment."""
    problems = []
    if outside:
        problems.append({'code': 'outside_scope', 'message': 'Outgoing changes include paths outside the declared scope'})
    if any(is_run_evidence(p) for p in outgoing):
        problems.append({'code': 'run_evidence_outgoing',
                         'message': 'Outgoing changes include local orchestration evidence'})
    judgment = ['Verify exact-revision approvals, GREEN checks, outgoing history, and separate publication authorizations',
                'Confirm actual pushed and PR states independently; local upstream is not proof of publication']
    if not scope:
        judgment.append('Identify the approved scope')
    return problems, judgment
