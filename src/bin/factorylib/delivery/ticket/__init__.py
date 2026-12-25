"""TicketDelivery: one ticket's run, its pin, brief, ownership, journal, holds and closure.

Other packages use this API, never the modules behind it.
"""
from .model import (
    COORDINATION_SCHEMA, DELIVERY_OPERATIONS, LEGACY_JOURNALS, NEXT_RECOVERY,
    PLANNING_OPERATIONS, RECOGNIZED_OUTCOMES, RECOVERY_STEPS, SECRET_NAMES, TICKET_DISPATCH, accepts_outcome,
    admit_recovery, approved_matrix, assigned_attempt, assignment_identity, attempt_number, blocked_fields,
    blocked_reconciliation, check_blockable, check_blocked_link, check_closure_checks, check_continuation,
    check_coordination_event, check_coordination_names, check_dispatch_refs, check_pin, check_plan_request,
    check_renewal_flags, check_session_header, check_slice_proofs, checkpoint_fields, classify_writer,
    close_objectives, closed, closure_failure, closure_manifest, closure_requirements, closure_route_mode,
    correction_scope, current_children, decomposition_reserved, delivery_access, delivery_state, effects_unknown,
    evidenced, excluded, exhaustion_demonstrated, final_decisions, handoff_digest, handoff_entry, hold_effects,
    hold_evidence_path, hold_resolution, holds_extend, implementation_objective, initial_ownership, journal_attempt,
    journal_histories, launch_claim, ticket_claim, launched_history, legacy_journal, legacy_writers, milestone_plans,
    next_milestone, next_step, objective_decision, obstructed, offers_wakes, orchestrator, owner_approval, require_returned_asks,
    owner_assigned, owner_entry, ownership_step, pin_appends, project_holds, recheck_after, recorded_owners, recorded_ownership,
    recovery_authorization, recovery_event_valid, recovery_step, registered_plan, report_attempt_valid,
    report_closes, report_final, report_index_valid, report_link_valid, report_omits_handoff, report_owner,
    report_valid, require_active_ticket, require_advancing, require_assigned_closure, require_assigned_owner,
    require_assigned_record, require_baseline_classification, require_blocked_handoff, require_blocked_run,
    require_bound_adoption, require_brief_writer, require_claimed_handoff, require_closure_report,
    require_completed_report, require_coordinator, require_current_blocked, require_current_pin,
    require_current_scope, require_dispatch_identity, require_dispatch_pin, require_distinct_replacement,
    require_done_ticket, require_historical_closure, require_hold_authorization, require_independent,
    require_initial_successor, require_integration, require_latest_assignment, require_markdown,
    require_matched_blocked, require_narrative, require_new_hold, require_new_run, require_next_attempt,
    require_no_answer_binding, require_original_owner, require_orphan_pin,
    require_owner_attempt, require_owner_dispatch, require_owner_process, require_owner_report, require_owner_ticket, require_pinned_brief,
    require_pinned_run, require_pinned_ticket_dispatch, require_preserved_refs, require_ready_successor,
    require_reconciled_ticket, require_replacement_owner, require_replacement_resume, require_report_fields,
    require_resolved_holds, require_resumable_brief, require_resumable_status, require_same_handoff,
    require_same_prerequisite, require_same_retry, require_scheduled_delivery, require_successor,
    require_successor_pin, require_ticket_owner, require_transferable_delivery, require_unchanged_request,
    require_unplanned, required_checks, retry_findings, reuses_report, saved_attempt, select_checkpoint,
    successor_eligible, survives, ticket_dispatch_attempt, ticket_handoff_state, ticket_outcome_matches,
    ticket_owner, ticket_state, transfer_action, validate_hold_events, validate_steps, verified_rounds,
    writers_closed,
    # Starting a ticket over (ADR-047)
    STATEMENTS, base_problem, held_restart, kept_start, names_restart, next_restart_state, require_bound_start,
    require_restart_history, require_restarted, restart_basis, restart_event_valid, standing_restart,
    # Upgrade
    check_upgrade_prompt, check_upgrade_receipt, check_upgrade_reservation, require_attachable, require_current_build,
    require_native_owner, require_original_host, require_prompt_target, require_startup_pane,
    require_upgradable_delivery, require_upgrade_host, require_upgrade_pin, require_upgraded_session, upgrade_action,
    upgrade_held, upgrade_hold, upgrade_receipt, upgrade_reservation,
    # Whether a completed attempt must be worked on again (ADR-049)
    UNKNOWN, added, authored, corrected, identity,
    # Assigned units
    assignment_brief, dispatch_body,
    # Blockage
    awaited_review, bears_on_blockage, blockage_rows, delivery_next, waiting_objectives,
    # How a BLOCKED handoff pairs with its planning status (ADR-036)
    PREFLIGHT, STARTED, blocked_pairing, blocked_status_repair, handoff_identity, linked_handoff, paired,
    preflight_copy, recorded_pairing, replay_pairing, require_generic_report, require_no_handoff,
    # Verifying a retained candidate (ADR-022)
    VERIFICATION_CAUSES, admit_verification, check_verification_request, require_verification, unverifiable,
    verification_route,
    # The final commit closure binds (ADR-026)
    approved_test_decisions, approved_tests, final_commit,
    # Decisions the factory takes and publishing the reviewed change (ADR-045)
    decision_view, decisions_text, in_force, recorded, require_closable_decisions, require_reviewed_decisions,
    require_complete_adr, require_reviewed_intake, withdrawn,
    branch_name, check_problems, content_problems, matching_pull, note_authorized, problem, publication,
    publication_overlay, pull_problems, pull_request_body, pull_request_title, require_destination,
    # The confirmed intake a delivery is built from (ADR-046)
    awaits_intake, brief_intake, pending_intake, pinned_intake, require_pinnable, require_pinned_intake, same_planning,
    # What checked reviews leave behind (ADR-051, ADR-052)
    check_debt_ticket, check_issue, delivery_marker, filing_digest, filing_where, find_leftover, fixed_binding, held_items, is_fixed, issue_text, leftover_end,
    leftover_goes, leftover_marker, leftover_text, leftovers, look_pin, new_look_pin, owner_answers, plan_filing, require_answered, require_by_hand, require_end,
    require_ends, require_finished, require_issue_chosen, require_looked, require_other_ticket, require_publishable, require_read, require_ruled,
    search_since, unfinished, was_sent, with_owner,
)
from .runs import delivered, run_tickets
from .records import (
    parse_archive_manifest, parse_closure_manifest, parse_coordination_event, parse_legacy_receipt,
    parse_leftover_end, parse_legacy_request, parse_pin, parse_recovery_event, read_brief, read_hold_event, read_journal, read_report,
    read_ticket_dispatch, read_ticket_outcome,
)
