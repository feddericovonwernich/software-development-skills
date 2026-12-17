"""GateRound: one review round of one gate, its seats, verdicts and the routes to fill them.

Other packages use this API, never the modules behind it.
"""
from .model import (
    VERDICTS, accepted_digests_valid, admit_contextual, contextual_route, latest_seats, round_matches, round_pinned,
    round_shape_valid,
)
from .records import (
    parse_binding_manifest, parse_contextual_record, parse_review_approval, parse_review_request, read_round,
)
