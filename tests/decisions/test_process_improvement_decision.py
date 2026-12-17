"""Is this ticket process improvement, and is its evidence and type right? (ADR-009)

One answer for every surface. `is_process_improvement(type, queue)` in Planning
says a ticket is PI when its canonical type is PI or its queue is `PI` or
`process-improvement`; the schedule holds it and readiness refuses a type and
queue that disagree. Allocation judges PI evidence as readiness does
(`meaningful`), and project validation and bootstrap accept only the exact
reserved PI type.
"""
from pathlib import Path
import sys
import unittest

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure
from factorylib.delivery.schedule import eligibility

TYPES = {'E': {'name': 'Epic', 'level': 'epic'}, 'T': {'name': 'Task', 'level': 'ticket'},
         'PI': {'name': 'Process Improvement', 'level': 'ticket'}}
PROJECT = {'projectKey': 'DEM', 'ticketTypes': TYPES}
TEMPLATE = (ROOT / 'resources/obsidian-vault/tickets-system/templates/process-improvement-template.md').read_text()
EVIDENCE = {'feedback_entry_ids': 'a:1', 'actor_role': 'worker', 'run_ticket': 'r/DEM-T-001',
            'observation': 'The review stalled', 'impact': 'An hour lost', 'affected_tool': 'factory review'}


def readiness_says_pi(identifier, queue):
    """Whether readiness treats the ticket as PI: it then asks for an explicit request."""
    meta = {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready', 'queue': queue}
    messages = [v['message'] for v in planning.ticket_identity_violations(
        identifier, identifier, True, meta, PROJECT, resumed=False, allow_pi=False)]
    return 'Process improvement requires an explicit request' in messages, messages


def schedule_says_pi(identifier, queue):
    item = dict(id=identifier, queue=queue, active=False, status='Ready', confirmed=True, planning_verified=True,
                dependencies=[], pi_authorized=False)
    _, _, _, held, _ = eligibility(2, [(item, [Path('a')], set(), False, False)], [], set(), set())
    return 'process improvement requires explicit authorization' in held.get(identifier, [])


class ProcessImprovementDecisionTest(unittest.TestCase):
    def test_schedule_and_readiness_agree(self):
        # queue: PI on a non-PI type used to be held by the schedule but pass readiness's PI check.
        # A non-canonical ID containing -PI- used to be held by the schedule alone.
        for identifier, queue, pi in (('DEM-PI-001', 'process-improvement', True), ('DEM-PI-001', None, True),
                                      ('DEM-T-001', 'PI', True), ('DEM-T-001', 'process-improvement', True),
                                      ('DEM-T-001', 'delivery', False), ('DEM-T-001', None, False),
                                      ('DEM-PI-1', 'delivery', False)):
            with self.subTest(identifier=identifier, queue=queue):
                readiness, _ = readiness_says_pi(identifier, queue)
                self.assertEqual((readiness, schedule_says_pi(identifier, queue)), (pi, pi))

    def test_queue_pi_on_another_type_is_a_disagreement(self):
        _, messages = readiness_says_pi('DEM-T-001', 'PI')
        self.assertIn('PI type and process-improvement queue must agree', messages)
        _, agreed = readiness_says_pi('DEM-PI-001', 'process-improvement')
        self.assertNotIn('PI type and process-improvement queue must agree', agreed)


class PiEvidenceDecisionTest(unittest.TestCase):
    def test_allocation_files_only_evidence_readiness_accepts(self):
        # Allocation used to refuse only '...', so it filed '<observation>' or '[TBD]' that readiness rejects.
        for value in ('The review stalled', '...', '…', '<observation>', '[TBD]'):
            with self.subTest(value=value):
                evidence = dict(EVIDENCE, observation=value)
                try:
                    planning.require_pi_evidence(evidence)
                    allocated = True
                except Failure:
                    allocated = False
                body = planning.fill_pi_evidence(TEMPLATE.split('---\n', 2)[2], evidence)
                self.assertEqual(allocated, not planning.pi_evidence_violations(body))
                self.assertEqual(allocated, value == 'The review stalled')


class PiTypeDecisionTest(unittest.TestCase):
    def test_project_validation_and_bootstrap_accept_only_the_exact_type(self):
        # Project validation used to check only name and level, so it accepted what bootstrap refused.
        project = {'name': 'Demo', 'projectKey': 'DEM', 'nextTicketNumbers': {'E': 1, 'T': 1, 'PI': 1},
                   'nextIntakeNumber': 1}
        for definition, valid in ((TYPES['PI'], True), (dict(TYPES['PI'], color='red'), False),
                                  ({'name': 'Product Idea', 'level': 'ticket'}, False)):
            with self.subTest(definition=definition):
                types = dict(TYPES, PI=definition)
                answers = []
                for call, value in ((planning.validate_project, dict(project, ticketTypes=types)),
                                    (planning.bootstrap_types, types)):
                    try:
                        call(value)
                        answers.append(True)
                    except Failure:
                        answers.append(False)
                self.assertEqual(answers, [valid, valid])
