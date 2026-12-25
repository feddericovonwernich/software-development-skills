"""GateRound decisions. Pure: round ledgers, route history, bindings and observations in; decisions out.

Rounds and their numbering, the delivery route that orders the gates, review bindings, reviewer seats
and their independence, approval, the staged proof and the routes that fill a contextual seat.

The resolver observes the series (the original contextual host, its runtime and its settlement) and
asks contextual_route; a dispatch for the seat is then checked against the route with admit_contextual.

Where a decision needs an observation only on some paths (a round's verdicts, a commit, a checkout
entry), the caller passes a function that observes it, so the model asks for it exactly when and in
the order the rule does.
"""
from .identity import (
    accepted_digests_valid, round_matches, round_pinned, round_shape_valid,
)
from .paths import (
    ancestor_name, gate_folder, posix_path,
)
from .rounds import (
    ROUTE_FLAGS, accepted_inputs, admit_round, check_brief_record, check_checklist_round, check_ordinal,
    check_planned_slice, check_round_request, check_staged_scope, check_unregistered, historical_inputs,
    record_decision, renewal_boundary, route_change, validate_history,
)
from .bindings import (
    BINDING_CATEGORIES, MANIFEST_KEYS, binding_digest, binding_drift, binding_entry, binding_impact,
    binding_reference, bound_categories, check_draft_manifest, is_digest, manifest_shape_valid, safe_relative,
    snapshot_revision, technical_artifact, technical_digest, valid_revision,
)
from .reviews import (
    REVIEWERS, UNAPPROVED, VERDICTS, associate, candidate_evidence, check_current_binding,
    check_expected_binding, check_independence, check_latest_handoff, check_ledger, check_linked,
    check_producer_order, check_producing_roles, check_production, check_review_evidence, check_review_inputs,
    check_review_round, code_boundaries, evidence_start, executable, latest_seats, link_producers,
    proven_evidence, require_superseded, review_seats, round_approval, tests_correction,
)
from .sequence import (
    active_route, affected_keys, check_active_path, check_brief_pin, check_correctable,
    check_correction_complete, check_history_settled, check_lane_may_proceed, check_predecessor_approvals,
    check_proof, check_renewable, check_round_record, current_target, frozen_keys, gate_sequence,
    held_prerequisites, path_mode, production_prefix, renewal_start, renewed, sequence_prefix,
    superseded_decisions, unsatisfied_predecessor, verify_sequence,
)
from .preflight import (
    PROOF_RULE, REMEDIES, check_review_ready, matches_baseline, predecessor_field, proof_findings, proof_outputs, renewal_findings,
    review_preflight, slice_green_findings, slice_predecessor, staged_test_findings,
)
from .series import (
    CAUSES, LAUNCH_ACTIONS, admit_contextual, check_contextual_dispatch, check_continuation, check_fresh_session,
    check_fresh_writer, check_launch, check_restart, check_restart_approval, check_retry_model,
    check_review_token, check_settlement, check_successor, contextual_recommendation, contextual_route,
    expected_reservation, fingerprint, first_route, impossible_contextual, owner_approved, series_decision,
    ledger_facts, replaces, unsettled, unsettled_turn, unstarted, valid_host,
)
from .status import (
    SEAT_STATES, look_status, obligations_footer, review_obligations, review_status, unsettled_review,
)
from .last_look import check_look_due, current_look, look_subject
from .dispositions import (
    DISPOSITIONS, DISPUTED, DISPUTE_BOUND, REJECTING, check_disposition, check_dispute_bound, corrections,
    current_disposition, dispute_bound_reached, dispute_count, equivalence_key, open_disputes, prior_disputes,
    rejecting, rejection_route,
)
from .checked import (
    ANSWERS, ROUND_LIMIT, RULING_RULE, answer_reason, answered_items, blocking, built_on, carried_gaps, check_answer,
    check_correction_role, check_gaps_answered, check_ruling_finished, check_within_limit, checked_decision, fixer_gaps,
    is_checked, may_approve, open_items, owed, pins_ruling, round_answer, ruling_route, standing, to_resolve, unpinned_limit,
    unruled_findings,
)
from .answers import (
    ANSWER_FIELD, APPROVE_ANSWER, check_answer_fresh, check_answer_request, check_decided_answer, check_owner_answer,
    decided_item, item_subject, look_waiver, owner_answer, rounds_subject,
)
from .retained import retained_candidate, retained_writers
from .confirmation import (
    APPROVAL_FIELDS, approval_state, check_decider, check_inactivity_eligible, check_request, check_request_key,
)
