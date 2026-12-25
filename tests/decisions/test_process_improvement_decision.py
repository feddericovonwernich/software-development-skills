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
from support.ticket import refuses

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
    _, _, _, held, _ = eligibility(2, [(item, [Path('a')], set(), False, False)], [], set(), {})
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
        # A PI queue on another type, or a PI type on another queue, is a disagreement.
        for identifier, queue in (('DEM-T-001', 'PI'), ('DEM-T-001', 'process-improvement'), ('DEM-PI-001', None)):
            self.assertIn('PI type and process-improvement queue must agree', readiness_says_pi(identifier, queue)[1])
        _, agreed = readiness_says_pi('DEM-PI-001', 'process-improvement')
        self.assertNotIn('PI type and process-improvement queue must agree', agreed)


class PiEvidenceDecisionTest(unittest.TestCase):
    def test_allocation_files_only_evidence_readiness_accepts(self):
        # Allocation used to refuse only '...', so it filed '<observation>' or '[TBD]' that readiness rejects.
        for value in ('The review stalled', '...', '…', '<observation>', '[TBD]', '', ' '):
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
        for bad in (None, dict(EVIDENCE, impact=5), dict(EVIDENCE, impact='a\nb'), dict(EVIDENCE, impact='a\rb')):
            refuses(self, 'allocation_failed', planning.require_pi_evidence, bad)

    def test_an_observation_is_filed_once(self):
        self.assertEqual(planning.filed_feedback('- Feedback entry IDs: a:1, b:2\n'), ['a:1, b:2'])
        planning.require_unfiled({'a:1'}, {'b:1'})
        self.assertIn('a:1', str(refuses(self, 'allocation_failed', planning.require_unfiled, {'a:1'}, {'a:1'})))
        body = TEMPLATE.split('---\n', 2)[2]
        self.assertIn('- Impact: An hour lost\n', planning.fill_pi_evidence(body, EVIDENCE))
        refuses(self, 'allocation_failed', planning.fill_pi_evidence, body + '- Impact:\n', EVIDENCE)


class PiTypeDecisionTest(unittest.TestCase):
    def test_project_validation_and_bootstrap_accept_the_same_types(self):
        # Project validation used to check only a PI type's name and level, so it accepted what bootstrap refused.
        for types, valid in ((TYPES, True), ({}, False), (['T'], False),
                             (dict(TYPES, PI=dict(TYPES['PI'], color='red')), False),
                             (dict(TYPES, PI={'name': 'Product Idea', 'level': 'ticket'}), False),
                             (dict(TYPES, R={'name': 'Request Intake', 'level': 'ticket'}), False),
                             ({**TYPES, 'b': {'name': 'Bug', 'level': 'ticket'}}, False),
                             ({**TYPES, 1: {'name': 'Bug', 'level': 'ticket'}}, False), (dict(TYPES, B='Bug'), False),
                             (dict(TYPES, B={'name': ' ', 'level': 'ticket'}), False),
                             (dict(TYPES, B={'name': 5, 'level': 'ticket'}), False),
                             (dict(TYPES, B={'name': 'Bug', 'level': 'story'}), False)):
            with self.subTest(types=types):
                project = {'name': 'Demo', 'projectKey': 'DEM', 'ticketTypes': types, 'nextIntakeNumber': 1,
                           'nextTicketNumbers': {code: 1 for code in types if code != 'R'}}
                answers = []
                for call, value in ((planning.validate_project, project),
                                    (planning.bootstrap_types, types)):
                    try:
                        call(value)
                        answers.append(True)
                    except Failure:
                        answers.append(False)
                self.assertEqual(answers, [valid, valid])
