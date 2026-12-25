"""GateRound: one review round of one gate, its seats, verdicts and the routes to fill them.

Other packages use this API, never the modules behind it.
"""
from .model import (
    APPROVAL_FIELDS, PROOF_RULE, REVIEWERS,
    VERDICTS, accepted_digests_valid, accepted_inputs, active_route, admit_contextual, admit_round,
    affected_keys, ancestor_name, approval_state, associate, binding_digest, binding_drift, binding_entry,
    binding_impact, binding_reference, bound_categories, candidate_evidence, check_active_path, check_brief_pin,
    check_brief_record, check_checklist_round, check_contextual_dispatch, check_continuation, check_correctable,
    check_correction_complete, check_current_binding, check_decider, check_draft_manifest, check_expected_binding,
    check_fresh_session, check_fresh_writer, check_history_settled, check_inactivity_eligible, check_independence,
    check_lane_may_proceed, check_latest_handoff, check_launch, check_ledger, check_linked, check_ordinal,
    check_planned_slice, check_predecessor_approvals, check_producer_order, check_producing_roles, check_production,
    check_renewable, check_request, check_request_key, check_restart, check_restart_approval,
    check_retry_model, check_review_evidence, check_review_inputs, check_review_ready, check_review_round,
    check_review_token, check_round_record, check_round_request, check_settlement, check_staged_scope,
    check_successor, check_unregistered, code_boundaries, contextual_route, current_target, evidence_start,
    executable, expected_reservation, fingerprint, first_route, frozen_keys, gate_folder, gate_sequence,
    held_prerequisites, historical_inputs, is_digest, latest_seats, link_producers, manifest_shape_valid,
    matches_baseline, predecessor_field, owner_approved, path_mode, posix_path, production_prefix, proof_findings, proof_outputs,
    proven_evidence, record_decision,
    renewal_findings, renewal_start, renewed, require_superseded, review_preflight, review_seats,
    round_approval, round_matches, round_pinned, round_shape_valid, route_change, safe_relative, sequence_prefix,
    series_decision, slice_predecessor, snapshot_revision, staged_test_findings,
    superseded_decisions, technical_artifact, technical_digest, tests_correction, unsatisfied_predecessor,
    replaces, unsettled, unsettled_turn, unstarted, valid_host, valid_revision, validate_history, verify_sequence,
)
from .records import (
    parse_binding_manifest, parse_contextual_record, parse_review_approval, parse_review_request, read_round,
)
from .records import disposition_path, parse_answer_request, parse_owner_answer, read_disposition, render_disposition
from .model import contextual_recommendation, impossible_contextual, ledger_facts
from .model import look_status, obligations_footer, review_obligations, review_status, unsettled_review
from .model import check_look_due, current_look, look_subject  # The last look at what the reviews left open (ADR-052)
from .model import (
    DISPOSITIONS, DISPUTED, REJECTING, check_disposition, check_dispute_bound, corrections,
    current_disposition, dispute_bound_reached, equivalence_key, open_disputes,
    rejecting, rejection_route,
)
from .model import (
    ANSWERS, ANY_GAP, NO_GAP, RISKY_GAPS, RULING_RULE, answer_reason, asked, blocking, carried_gaps, check_answer,
    check_correction_role, check_gaps_answered, check_ruling_finished, check_within_limit, checked_decision,
    fixer_gaps, gaps_that_hold, is_checked, open_items, owed, pins_ruling, reasons_that_count, round_answer,
    ruling_route, standing, to_resolve, unpinned_limit, unruled_findings,
)
from .model import (
    ANSWER_FIELD, APPROVE_ANSWER, check_answer_fresh, check_answer_request, check_decided_answer, check_owner_answer,
    decided_item, delegable_answer, item_subject, look_waiver, owner_answer, require_not_the_owners, rounds_subject,
)
from .model import retained_candidate, retained_writers
