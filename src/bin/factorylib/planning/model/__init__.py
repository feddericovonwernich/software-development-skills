"""Planning decisions: projects, intakes, ticket readiness and transitions, questions, docs, ID allocation and bootstrap.

Pure: the fields and bodies of vault notes, and observations, in; decisions out. Commands read the
notes, run the I/O and write what was decided.
"""
from .bodies import (
    field, meaningful, patch_text, section,
)
from .project import (
    PROCESS_IMPROVEMENT, development_log, lifecycle, policies_support_numbering, process_improvement_type, validate_project,
)
from .identity import (
    CODE, NUMBER, TICKET_ID, filename_id, link_target, note_matches, only_note, planning_id, ticket_type,
)
from .intake import (
    DEMO_FIELDS, DEMO_SECTION, INTAKE_FIELDS, INTAKE_SECTIONS, REPLAY_OWNER, intake_of, intake_violations, replay_owner, scope_violations, source_intake_id,
)
from .confirmation import (
    CONFIRM, CONFIRM_FIELD, answered, changed_lines, check_confirmation_event, confirmation_answer, confirmation_asks, confirmation_event, confirmed_text,
    fitting, form_text, how_to_confirm, last_confirmed, misplaced_parts, require_same_scope, text_digest, unconfirmation_event,
)
from .readiness import (
    OWNERSHIP_FIELDS, PI_EVIDENCE_FIELDS, RESUMABLE, ROLES, WIKI_LINK, admit_planning, planning_holds,
    canonical_epic_violations, checklist_violations, epic_parent_violations, is_process_improvement,
    names_ticket, parent_epic, pi_evidence_violations, pi_feedback_entries, planning_ticket, readiness_template,
    registered_type, replay_required, resumes, scenario_violations, ticket_content_judgments, ticket_content_violations,
    ticket_identity_violations, wiki_links,
)
from .transitions import (
    BLOCKER_NOTE_SECTIONS, STATUSES, TRANSITIONS, admit_transition, blocker_note_additions, blocker_note_drift, blocking_record, journal_pin,
    require_authorization,
    ready_version, require_brief_pin, require_closure, require_pin_identity, require_preflight, require_recovery_branch,
    require_restartable, single_pin,
)
from .questions import (
    ANSWER_BINDING_FIELDS, answer_source_conflicts, binding_sequence, canonical_sequence, check_original,
    digest, latest_attempt, next_sequence, question_entry, replacement_conflicts, require_active_asker,
    require_answered_questions, require_body, require_current_owner, require_earlier_attempt,
    require_plain_draft, sequence_file,
)
from .docs import (
    DOC_SECTIONS, adr_gaps, doc_links, implementation_references, missing_sections, placeholder,
)
from .allocation import (
    PI_EVIDENCE, IssuedIds, advance_counter, allocate_number, allocation_type, filed_feedback, filing_location,
    fill_pi_evidence, inventory_filename_id, inventory_note_id, issued_id, new_note_body, note_slug,
    note_template, number_intake, require_pi_evidence, require_single_label, require_unfiled,
    require_unnumbered_intake,
)
from .bootstrap import (
    KEY, SLUG, bootstrap_types, default_types, new_project, require_project_identity, require_reuse_root_alone,
    require_scaffold, require_workspace_slug, strictly_inside,
)
from .content import (
    counters_only, intake_confirmed, permission_record_project, planning_kind, planning_problems,
)
from .permissions import (
    APPROVE, FIELD, FILE_ISSUES, OWNER_ONLY, PERMISSIONS, applied_grant, check_permission_event, file_answer, form_facts,
    grant_event, issue_repository, kept_permissions, merge_checks, narrowed_record, permission_answer, permission_names, permission_state, record_body,
    record_fields, record_standing, record_view, record_write, require_fresh_request, start_answer, withdrawal_event,
    without_ticket_grant,
)
