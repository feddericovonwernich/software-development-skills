"""Schedule: the factory-level ownership lock and which tickets may run side by side.

Other packages use this API, never the modules behind it.
"""
from .model import (
    INSPECTION_JUDGMENT, RESUME_JUDGMENT, adopted_owner_live, conflict, effect_scope, effective_limit, eligibility,
    held_effects, manifest_header, manifest_hold, may_adopt_owner, merge_planning, owner_record, planning_facts,
    require_canonical_ticket, require_coordinator, require_resumable, require_resume_binding,
    require_ticket_fields, selection_violations, ticket_identity, ticket_project, write_scope,
)
from .model import require_owner_shape
from .records import parse_owner
