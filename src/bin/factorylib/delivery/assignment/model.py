"""What a submission is worth. Pure: the dispatch, the submitted fields and observations in; a decision out.

The worktree observation (`progress`) and the execution proof are gathered by the caller and passed in,
so every surface that publishes or validates an outcome asks the same rules.
"""
from ...core import Failure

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
