"""Assignment: one unit of work for one writer, from dispatch to accepted or settled outcome.

Other packages use this API, never the modules behind it.
"""
from .model import (
    DISPOSITIONS, HANDOFFS, IMPEDIMENT_CATEGORIES, IMPEDIMENT_FIELDS, SAFE_STOPS,
    disposition_of, implementation, incomplete, needs_change, progress_decision, stale_proof, substantiated,
    validate_progress,
)
