"""Controlled faults are executable CLI exercises, never live qualification verdicts."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from verification.exercise import ROOT, build


_OBJECTIVE = 'test_factory_objective.ObjectiveTest.test_'
CASES = {
    'VF-022': _OBJECTIVE + 'missing_deliverable_cannot_block_a_ticket',
    'VF-023': _OBJECTIVE + 'completion_without_implementation_never_advances',
    'VF-024': _OBJECTIVE + 'dependency_repair_resumes_on_original_pin',
    'VF-025': 'test_factory_closure.FactoryClosureTest.test_staged_correction_preserves_plan_and_prior_green',
    'VF-026': _OBJECTIVE + 'two_stalls_require_a_different_strategy',
    'VF-027': 'test_factory_retry.FactoryRetryTest.test_stalls_and_upgrade_survive_repairs_and_strategy_uses_retained_model',
    'VF-028': 'test_factory_continuity.WorkerContinuityTest.test_vf028_retains_claim_until_explicit_settlement',
    'VF-029': 'test_factory_continuity.TicketContinuityTest.test_vf029_same_pin_wait_interrupt_and_handoff',
    'VF-030': _OBJECTIVE + 'unauthorized_operation_stops_without_redispatch',
    'VF-031': _OBJECTIVE + 'checkpoint_requires_distinct_integrated_verification',
    'VF-032': _OBJECTIVE + 'exhaustion_requires_concrete_history_and_owner_decision',
}


def run(selected):
    with tempfile.TemporaryDirectory(prefix='controlled-factory-') as tmp:
        project = Path(tmp)
        subprocess.run([ROOT / 'bin/install-software-factory', 'install', project, '--source', ROOT],
                       check=True, stdout=subprocess.DEVNULL)
        sys.path.insert(0, str(ROOT / 'tests'))
        import test_factory_cli
        test_factory_cli.FACTORY = project / '.software-factory/bin/factory'
        results = {}
        for scenario in selected or CASES:
            suite = unittest.defaultTestLoader.loadTestsFromName(CASES[scenario])
            outcome = unittest.TextTestRunner(verbosity=2).run(suite)
            results[scenario] = outcome.wasSuccessful() and outcome.testsRun > 0 and not outcome.skipped
        return {'kind': 'controlled', 'build': build(project), 'cases': results, 'passed': all(results.values())}
