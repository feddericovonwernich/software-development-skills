"""The Assignment's vocabulary: what a worker submits, the lanes and roles of a round, the seats
whose models a process runs, and the processes of a factory.
"""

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
# Not a seat of any workflow mode: it rules on the findings of a checked round's two seats (ADR-051).
CHECKER = 'checker'
# The folder of the rounds in which that checker looks once more at what the reviews left open. It is no gate (ADR-052).
LAST_LOOK = 'last-look'
LANES = (*WRITER_LANES, 'contextual-a', 'fresh-b', 'independent', CHECKER)
# The review mode of each review lane, and the review lanes of each workflow mode.
REVIEW_MODES = {'contextual-a': 'contextual', 'fresh-b': 'fresh', 'independent': 'independent', CHECKER: 'checker'}
REVIEW_SEATS = {'light': {'independent'}, 'full': {'contextual-a', 'fresh-b'}}
REVIEW_LANES = set(REVIEW_MODES)
# The assignment role a review dispatch reports; and the one a planning dispatch reports, with the lane it was prepared for.
REVIEWER = 'reviewer'
PLANNER, PLANNER_LANE = 'planner', 'author'

# The processes of a factory, as SOFTWARE_FACTORY_COMPONENT names them.
FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR, WORKER = 'factory_orchestrator', 'ticket_orchestrator', 'worker'
COMPONENTS = (FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR, WORKER)


# The reviewers' own seats (ADR-034), by review mode: Reviewer A's seat also serves the single independent review
# of light mode. The architecture gate has its own pair; authors and fixers run on `architecture` or `worker`.
REVIEW_MODEL_SEATS = {'contextual': 'reviewerA', 'fresh': 'reviewerB', 'independent': 'reviewerA',
                      'checker': 'reviewChecker'}
ARCHITECTURE_REVIEW_SEATS = {'contextual': 'architectureReviewerA', 'fresh': 'architectureReviewerB',
                             'independent': 'architectureReviewerA'}
# The seats only reviewers run on.
REVIEWER_SEATS = frozenset({*REVIEW_MODEL_SEATS.values(), *ARCHITECTURE_REVIEW_SEATS.values()})


def model_seat(gate, review_mode=None):
    """The factory-models.json seat whose model a dispatch of this gate and review mode runs, unless an upgrade
    is reserved."""
    if gate == 'architecture':
        return ARCHITECTURE_REVIEW_SEATS.get(review_mode, 'architecture')
    return REVIEW_MODEL_SEATS.get(review_mode, 'worker')


def lane_seat(gate, role):
    """The seat of a dispatch prepared for `role` (a lane of a round) in `gate`."""
    return model_seat(gate, REVIEW_MODES.get(role))


# The factory-models.json seats of the orchestrators; a worker's seat follows its gate.
ORCHESTRATOR_SEATS = {'factory_orchestrator': 'factoryOrchestrator', 'ticket_orchestrator': 'ticketOrchestrator'}


def process_seat(component, gate, review_mode=None):
    """The factory-models.json seat a factory process starts with."""
    return ORCHESTRATOR_SEATS.get(component) or model_seat(gate, review_mode)
