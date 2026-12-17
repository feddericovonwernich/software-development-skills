"""Assignment: one unit of work for one writer, from dispatch to accepted or settled outcome.

Other packages use this API, never the modules behind it.
"""
from .model import (
    DISPOSITIONS, HANDOFFS, IMPEDIMENT_CATEGORIES, IMPEDIMENT_FIELDS, SAFE_STOPS,
    disposition_of, implementation, incomplete, needs_change, progress_decision, stale_proof, substantiated,
    validate_progress,
)
from .records import (
    parse_continuation, parse_execution_event, parse_launch_claim, parse_launch_host, parse_upgrade_record,
    read_dispatch, read_feedback, read_outcome, read_settlement, read_validation,
)
