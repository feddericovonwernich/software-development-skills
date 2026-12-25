"""Print the workflow vocabulary that native code reads, from its owners (ADR-007).

The factory-trace extension ships this command's data as vocabulary.json:

    src/bin/factory vocabulary | jq .data > src/extensions/factory-trace/vocabulary.json
"""
from ..core import result
from ..delivery.assignment import (
    CHECKER, COMPLETE_DISPOSITION, FACTORY_ORCHESTRATOR, HANDOFF_DISPOSITION, LANES, MARKS, OUTCOME_DISPOSITIONS, PLANNER,
    PLANNER_LANE, RECORD_NAMES, REVIEW_MODES, REVIEW_SEATS, REVIEWER, STATES, TICKET_ORCHESTRATOR, WORKER, WRITER_LANES,
)
from ..delivery.gate import VERDICTS


def vocabulary():
    """The owners' values, in a fixed key order."""
    return {
        'components': {'factory_orchestrator': FACTORY_ORCHESTRATOR, 'ticket_orchestrator': TICKET_ORCHESTRATOR,
                       'worker': WORKER},
        'lanes': list(LANES),
        'writer_lanes': list(WRITER_LANES),
        'review_modes': dict(REVIEW_MODES),
        'review_seats': {mode: sorted(lanes) for mode, lanes in REVIEW_SEATS.items()},
        'roles': {'reviewer': REVIEWER, 'planner': PLANNER},
        'planner_lane': PLANNER_LANE,
        'dispositions': {'outcome': list(OUTCOME_DISPOSITIONS), 'complete': COMPLETE_DISPOSITION,
                         'handoff': HANDOFF_DISPOSITION},
        'verdicts': list(VERDICTS),
        'checker_lane': CHECKER,
        'finding_marks': list(MARKS),
        'ruling_states': list(STATES),
        'records': dict(RECORD_NAMES),
    }


def show(args):
    return result(vocabulary())


def register(parser):
    parser.set_defaults(handler=show)
