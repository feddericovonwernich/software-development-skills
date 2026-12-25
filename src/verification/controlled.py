"""Controlled faults are executable CLI exercises, never live qualification verdicts."""

import os
from pathlib import Path
import sys
import tempfile
import unittest

from verification.exercise import ROOT, build, git, install_bundle


_ESCALATION = 'delivery.test_objective_escalation.ObjectiveEscalationTest.test_'
_PROGRESS = 'delivery.test_objective_progress.ObjectiveProgressTest.test_'
_CHECKPOINTS = 'delivery.test_objective_checkpoints.ObjectiveCheckpointTest.test_'
_PERSISTENCE = 'delivery.test_persistence.PersistenceTest.test_'
_RESET = 'delivery.test_reset.ResetTest.test_'
CASES = {
    'VF-022': _ESCALATION + 'missing_deliverable_cannot_block_a_ticket',
    'VF-023': _ESCALATION + 'logs_without_implementation_stall_until_a_different_strategy',
    'VF-024': _CHECKPOINTS + 'dependency_repair_resumes_on_original_pin',
    'VF-025': 'delivery.test_closure_slices.ClosureSliceTest.test_staged_closure_and_a_slice_correction_preserve_plan_and_prior_green',
    'VF-026': _ESCALATION + 'logs_without_implementation_stall_until_a_different_strategy',
    'VF-027': 'delivery.test_retry.FactoryRetryTest.test_stalls_and_upgrade_survive_repairs_and_strategy_uses_retained_model',
    'VF-028': 'delivery.test_continuity.WorkerContinuityTest.test_vf028_retains_claim_until_explicit_settlement',
    'VF-029': 'delivery.test_continuity.TicketContinuityTest.test_vf029_same_pin_wait_interrupt_and_handoff',
    'VF-030': _ESCALATION + 'missing_authority_stops_until_the_owner_decides',
    'VF-031': _CHECKPOINTS + 'checkpoint_requires_distinct_integrated_verification',
    'VF-032': _CHECKPOINTS + 'decomposition_cannot_bypass_exhaustion_only_the_owner_decides',
    'VF-033': _ESCALATION + 'restarted_dependency_needs_fresh_proof_and_a_rejection_reopens_bounded_repair',
    'VF-034': _PROGRESS + 'settled_partial_continues_in_one_reservation',
    'VF-035': _ESCALATION + 'restarted_dependency_needs_fresh_proof_and_a_rejection_reopens_bounded_repair',
    'VF-036': _PROGRESS + 'cosmetic_churn_is_bounded',
    'VF-037': _CHECKPOINTS + 'recovery_invariants_and_a_later_stall_exhausts',
    'VF-038': _PROGRESS + 'settled_partial_continues_in_one_reservation',
    'VF-039': _CHECKPOINTS + 'recovery_invariants_and_a_later_stall_exhausts',
    'VF-041': _PERSISTENCE + 'source_capture_preserves_progress',
    'VF-042': _PERSISTENCE + 'evidence_only_never_completes',
    'VF-043': _PERSISTENCE + 'actionable_partial_must_continue',
    'VF-044': _PERSISTENCE + 'justified_partial_handoff',
    'VF-045': _PROGRESS + 'verified_milestones_advance_without_retries',
    'VF-046': _PROGRESS + 'milestones_reject_cosmetic_reverted_and_recycled_work',
    'VF-047': _CHECKPOINTS + 'a_restarted_dependency_rechecks_each_verified_child',
    'VF-048': _CHECKPOINTS + 'decomposition_preserves_parent_contract',
    'VF-049': _CHECKPOINTS + 'decomposition_cannot_bypass_exhaustion_only_the_owner_decides',
    'VF-050': _RESET + 'only_the_owners_approval_of_the_exact_decision_opens_a_full_round',
    'VF-051': _RESET + 'only_the_owners_approval_of_the_exact_decision_opens_a_full_round',
    'VF-052': _RESET + 'activity_effects_and_drift_refuse_an_approved_reset_which_then_applies_once',
    'VF-053': _RESET + 'activity_effects_and_drift_refuse_an_approved_reset_which_then_applies_once',
    'VF-054': _RESET + 'interrupted',
    'VF-055': _RESET + 'legacy',
    'VF-056': _RESET + 'restart',
    'VF-057': _RESET + 'only_the_owners_approval_of_the_exact_decision_opens_a_full_round',
    'VF-117': 'delivery.test_assigned_unit.AssignedUnitTest.test_vf117',
    'VF-122': 'delivery.test_observed_check.ObservedCheckTest',
    'VF-119': 'delivery.test_retained_verification.RetainedVerificationTest.test_vf119_vf123_only_unedited_bytes_complete_and_close',
    'VF-120': 'delivery.test_retained_admission.SubstituteTest',
    'VF-121': 'delivery.test_retained_admission.AdmissionTest',
    'VF-123': 'delivery.test_retained_verification.RetainedVerificationTest',
    'VF-124': 'delivery.test_retained_submission.RetainedSubmissionTest',
    'VF-125': 'delivery.test_retained_recovery.HistoricalNoProgressTest',
    'VF-112': 'delivery.test_review_route.ImpossibleDispatchTest',
    'VF-113': 'delivery.test_review_route.SettlementTest',
    'VF-114': 'delivery.test_review_preflight.StagedFieldPreflightTest',
    'VF-115': 'delivery.test_review_preflight.MetadataRebindTest.test_vf115',
    'VF-110': 'delivery.test_review_disposition.ReviewBudgetTest',
    'VF-111': 'delivery.test_review_disposition.FindingDispositionTest',
    'VF-116': 'decisions.test_finding_disposition_decision.FindingDispositionDecisionTest.test_vf116',
    **{f'VF-{n:03d}': f'{suite}.test_vf{n:03d}' for suite, cases in (
        ('delivery.test_execution.ExecutionTest', (60, 67, 68, 70, 71, 72, 73)),
        ('cli.test_runtime.RuntimeTest', (61, 62, 63, 64, 65, 66, 69, 80)),
        ('delivery.test_review.ReviewTest', (89, 90, 94)),
        ('delivery.test_review_approval.ReviewTransitionTest', (98,)),
        ('delivery.test_continuity.ReviewerContinuityTest', (100, 101)),
        ('delivery.test_unfinished.UnfinishedTest', (105,)),
    ) for n in cases},
    **{f'VF-{n:03d}': f'{suite}.test_{name}' for suite, names in (
        ('delivery.test_legacy.LegacyTest', {
            'vf074_vf079_the_owner_confirms_the_exact_inventory_before_a_reset_resumes': (74, 79),
            'vf075_vf076_vf077_vf078_activity_effects_and_drift_refuse_an_approved_inventory': (75, 76, 77, 78)}),
        ('delivery.test_review.ReviewTest', {
            'vf087_vf095_a_lost_reviewer_is_replaced_only_on_its_untouched_originals': (87, 95),
            'vf088_a_newer_attempt_a_seen_reviewer_or_an_unknown_effect_holds_the_replacement': (88,),
            'vf091_vf092_a_live_original_continues_only_where_one_pane_shows_it_idle': (91, 92),
            'vf093_vf106_an_attested_history_replaces_the_reviewer_after_a_handover': (93, 106)}),
        ('delivery.test_review_approval.ReviewTransitionTest', {
            'vf096_vf102_only_the_owners_exact_approval_replaces_a_historical_reviewer': (96, 102),
            'vf099_vf103_vf104_a_replacement_keeps_the_peers_verdict_and_ends_the_originals_authority': (99, 103, 104)}),
        ('delivery.test_review_route.SettlementTest', {
            'vf097_unlaunched_is_eligible_and_a_claim_only_one_reservation_wins_is_not': (97,)}),
    ) for name, cases in names.items() for n in cases},
}


def load(selected, factory):
    """The selected cases, with every test fixture pointed at the given factory CLI."""
    loaded = sorted(name for name in sys.modules if name == 'support' or name.startswith(('support.', 'test_')))
    if loaded:
        # A fixture imported earlier keeps the factory it saw then.
        raise RuntimeError(f'Load controlled cases in a fresh process; already imported: {loaded[:3]}')
    os.environ['FACTORY_TESTS_CLI'] = str(factory)
    # Tests import their own support from tests/ and the process policy from guards/ at the root.
    for path in (ROOT, ROOT / 'tests'):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    return {scenario: unittest.defaultTestLoader.loadTestsFromName(CASES[scenario]) for scenario in selected or CASES}


def run(selected):
    with tempfile.TemporaryDirectory(prefix='controlled-factory-') as tmp:
        project = Path(tmp)
        revision = git(ROOT, 'rev-parse', 'HEAD')
        install_bundle(project, revision)
        results = {}
        for scenario, suite in load(selected, project / '.software-factory/bin/factory').items():
            outcome = unittest.TextTestRunner(verbosity=2).run(suite)
            results[scenario] = outcome.wasSuccessful() and outcome.testsRun > 0 and not outcome.skipped
        return {'kind': 'controlled', 'candidate': revision, 'build': build(project),
                'cases': results, 'passed': all(results.values())}
