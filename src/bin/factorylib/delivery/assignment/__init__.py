"""Assignment: one unit of work for one writer, from dispatch to accepted or settled outcome.

Other packages use this API, never the modules behind it.
"""
from .model import (
    BLOCK_DISPOSITIONS, COMPLETE_DISPOSITION, COMPONENTS, DISPOSITIONS, FACTORY_ORCHESTRATOR, HANDOFF_DISPOSITION, HANDOFFS,
    IMPEDIMENT_CATEGORIES, IMPEDIMENT_FIELDS, LANES, OUTCOME_DISPOSITIONS, PLANNER, PLANNER_LANE, REVIEW_LANES,
    REVIEW_MODES, REVIEW_SEATS, REVIEWER, SAFE_STOPS, TICKET_ORCHESTRATOR, WORKER, WRITER_LANES, model_seat, process_seat,
    disposition_of, implementation, incomplete, needs_change, progress_decision, stale_proof, substantiated,
    validate_progress,
)
from .records import (
    CONTINUITY_MARKER, EXECUTION_EVENT, LAUNCH_CLAIM, LAUNCH_HOST, OUTCOME, RECEIPT, RECORD_NAMES, REVIEW_HOST,
    REVIEW_SETTLEMENT, SETTLEMENT, VERDICT,
    parse_continuation, parse_execution_event, parse_launch_claim, parse_launch_host, parse_upgrade_record,
    read_dispatch, read_feedback, read_outcome, read_settlement, read_validation,
)
