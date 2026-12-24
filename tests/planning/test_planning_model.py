"""Planning's decisions, asked with plain values: no vault, no files."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure


def project(**overrides):
    metadata = {'name': 'Demo', 'projectKey': 'DEM',
                'ticketTypes': {'E': {'name': 'Epic', 'level': 'epic'}, 'T': {'name': 'Task', 'level': 'ticket'}},
                'nextTicketNumbers': {'E': 1, 'T': 1}, 'nextIntakeNumber': 1}
    metadata.update(overrides)
    return metadata


class PlanningModelTest(unittest.TestCase):
    def assertFails(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as raised:
            call(*args, **kwargs)
        self.assertEqual(raised.exception.code, code)
        return str(raised.exception)

    def codes(self, violations):
        return [violation['message'] for violation in violations]


class NoteBodyTest(PlanningModelTest):
    def test_fields_sections_and_placeholders(self):
        body = 'Title: Demo\n- Owner: Ada\n## Scope\nRole: Delivery\nNext:\nx\n'
        self.assertEqual(planning.field(body, 'Owner'), 'Ada')
        self.assertEqual(planning.field(body + 'Title: again\n', 'Title'), '')
        self.assertEqual(planning.section(body, 'Scope'), 'Role: Delivery\n')
        self.assertEqual(planning.section(body, 'Missing'), '')
        self.assertTrue(planning.meaningful('A real value'))
        for placeholder in ('', None, '...', '<owner>', '[TBD]', 'a … b'):
            self.assertFalse(planning.meaningful(placeholder), placeholder)


class ProjectTest(PlanningModelTest):
    def test_valid_project_answers_its_key(self):
        self.assertEqual(planning.validate_project(project()), 'DEM')
        shared = {k: v for k, v in project().items() if k != 'nextTicketNumbers'}
        self.assertEqual(planning.validate_project(dict(shared, nextTicketNumber=3)), 'DEM')

    def test_invalid_projects(self):
        cases = {
            'name must be a non-empty project name': project(name=' '),
            'projectKey must be an uppercase project identifier': project(projectKey='dem'),
            'ticketTypes must be a non-empty mapping': project(ticketTypes={}),
            'Invalid ticket type definition: T': project(ticketTypes={'T': {'name': 'Task', 'level': 'story'}}),
            'PI is reserved for Process Improvement tickets': project(ticketTypes={'PI': {'name': 'Other', 'level': 'ticket'}}),
            'Project must use exactly one ticket counter schema': project(nextTicketNumber=1),
            'nextIntakeNumber must be a positive integer': project(nextIntakeNumber=0),
            'nextTicketNumbers must contain a positive counter for each configured non-R type': project(nextTicketNumbers={'E': 1}),
        }
        for message, metadata in cases.items():
            with self.subTest(message):
                self.assertIn(message, self.assertFails('invalid_project', planning.validate_project, metadata))

    def test_lifecycle_is_its_section(self):
        body = '# Demo\n## Application Lifecycle\nPrototype stage.\n## Next\nother\n'
        self.assertEqual(planning.lifecycle(body), 'Prototype stage.')
        self.assertEqual(planning.lifecycle('# Demo\n'), '')

    def test_policies_must_support_per_type_numbering(self):
        self.assertTrue(planning.policies_support_numbering('Per-type nextTicketNumbers', 'nextIntakeNumber: 1'))
        self.assertFalse(planning.policies_support_numbering('Per-type', 'nextIntakeNumber: 1'))
        self.assertFalse(planning.policies_support_numbering('Per-type nextTicketNumbers', ''))


class NoteIdentityTest(PlanningModelTest):
    def test_filename_and_body_ids(self):
        self.assertEqual(planning.filename_id('DEM-T-001-demo'), 'DEM-T-001')
        self.assertEqual(planning.filename_id('notes'), '')
        self.assertTrue(planning.note_matches('DEM-T-001', 'DEM-T-001', 'DEM-T-001', 'Ticket ID', 'p'))
        self.assertFalse(planning.note_matches('DEM-T-001', 'DEM-T-002', 'DEM-T-002', 'Ticket ID', 'p'))
        self.assertFails('conflicting_id', planning.note_matches, 'DEM-T-001', 'DEM-T-001', '', 'Ticket ID', 'p')
        # An intake numbered by filename alone still answers to its ID.
        self.assertTrue(planning.note_matches('DEM-R-001', 'DEM-R-001', '', 'Request Intake ID', 'p'))

    def test_only_one_note_answers(self):
        self.assertEqual(planning.only_note(['a'], 'X'), 'a')
        self.assertFails('not_found', planning.only_note, [], 'X')
        self.assertFails('ambiguous_id', planning.only_note, ['a', 'b'], 'X')

    def test_link_targets_stay_in_the_project(self):
        self.assertEqual(planning.link_target('[[tickets-system/demo/epics/DEM-E-001-x]]', 'demo', 'Parent', 'epics'),
                         'DEM-E-001-x.md')
        self.assertEqual(planning.link_target('[[tickets-system/demo/intake.md|Intake]]', 'demo', 'Source', ''), 'intake.md')
        for value in ('', '[[tickets-system/other/x]]', '[[tickets-system/demo/epics/../x]]'):
            self.assertFails('invalid_link', planning.link_target, value, 'demo', 'Parent', 'epics')

    def test_source_intake_id_prefers_the_body(self):
        self.assertEqual(planning.source_intake_id('Request Intake ID: DEM-R-002\n', 'DEM-R-001-x'), 'DEM-R-002')
        self.assertEqual(planning.source_intake_id('', 'DEM-R-001-x'), 'DEM-R-001')
        self.assertEqual(planning.source_intake_id('', 'notes'), '')


class IntakeTest(PlanningModelTest):
    def test_unconfirmed_intake_violations(self):
        messages = self.codes(planning.intake_violations('DEM-R-001', {}, '', {'projectKey': 'DEM'}, 'demo'))
        self.assertEqual(messages[0], 'Intake projectKey must match project')
        self.assertIn('Explicit confirmation evidence is required', messages)
        self.assertIn(f'Demo contract: {planning.model.REPLAY_OWNER} is required', messages)
        lenient = planning.intake_violations('DEM-R-001', {}, '', {'projectKey': 'DEM'}, 'demo', require_demo=False)
        self.assertFalse(any(m.startswith('Demo contract') for m in self.codes(lenient)))
        foreign = self.codes(planning.intake_violations('OTH-R-001', {}, '', {'projectKey': 'DEM'}, 'demo'))
        self.assertEqual(foreign[0], 'Intake ID must belong to this project')
        self.assertEqual({v['code'] for v in planning.intake_violations('X', {}, '', {}, 'demo')}, {'invalid_intake'})


class TicketReadinessTest(PlanningModelTest):
    def test_registered_types_and_replay_ownership(self):
        metadata = project()
        self.assertTrue(planning.registered_type(metadata, 'T', 'ticket'))
        self.assertFalse(planning.registered_type(metadata, 'E', 'ticket'))
        self.assertFalse(planning.registered_type({'ticketTypes': {'R': {'level': 'ticket'}}}, 'R', 'ticket'))
        owner = 'DEM-T-001 via [[tickets-system/demo/tickets/DEM-T-001-x|DEM-T-002]]'
        stems = {link: link.rsplit('/', 1)[-1] for link in planning.wiki_links(owner)}
        self.assertTrue(planning.replay_required(owner, stems, metadata, 'DEM-T-001'))
        self.assertFalse(planning.replay_required('DEM-T-001 and DEM-T-002', {}, metadata, 'DEM-T-001'))
        self.assertFalse(planning.replay_required('DEM-E-001', {}, metadata, 'DEM-E-001'))

    def test_planning_ticket_and_pin(self):
        self.assertTrue(planning.names_ticket('DEM-T-001-demo', 'DEM-T-001'))
        self.assertFalse(planning.names_ticket('DEM-T-0010', 'DEM-T-001'))
        self.assertIsNone(planning.planning_ticket([]))
        self.assertEqual(planning.planning_ticket(['a']), 'a')
        self.assertFails('ambiguous_id', planning.planning_ticket, ['a', 'b'])
        pinned = {'path': '/t.md', 'role': 'Delivery', 'replay_required': True}
        route = {'checklist': False, 'replay_required': True}
        planning.admit_planning(pinned, {'planning': pinned, 'routes': [route]}, '/t.md')
        planning.admit_planning(None, {'planning': None, 'routes': []})
        self.assertFails('invalid_route', planning.admit_planning, pinned, {'planning': None, 'routes': []})
        self.assertFails('invalid_route', planning.admit_planning, pinned, {'planning': pinned, 'routes': []}, '/u.md')
        self.assertFails('invalid_route', planning.admit_planning, pinned,
                         {'planning': pinned, 'routes': [dict(route, replay_required=False)]})

    def test_identity_violations(self):
        meta = {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready'}
        ok = planning.ticket_identity_violations('DEM-T-001', 'DEM-T-001-x', True, meta, project(),
                                                 resumed=False, allow_pi=False)
        self.assertEqual(ok, [])
        blocked = planning.ticket_identity_violations('DEM-T-001', 'DEM-T-001-x', True, dict(meta, status='Blocked'),
                                                      project(), resumed=planning.resumes('Blocked', True), allow_pi=False)
        self.assertEqual(blocked, [])
        self.assertFalse(planning.resumes('Blocked', False))
        self.assertFalse(planning.resumes('Ready', True))
        pi = self.codes(planning.ticket_identity_violations('DEM-PI-001', 'DEM-PI-001-x', False, meta, project(),
                                                            resumed=False, allow_pi=False))
        self.assertEqual(pi, ['Ticket type must be registered at ticket level',
                              'Ticket filename ID must match in the tickets folder',
                              'PI type and process-improvement queue must agree',
                              'Process improvement requires an explicit request'])
        self.assertTrue(planning.is_process_improvement('PI', None))
        self.assertTrue(planning.is_process_improvement('T', 'PI'))
        self.assertTrue(planning.is_process_improvement(None, 'process-improvement'))
        self.assertFalse(planning.is_process_improvement('T', 'delivery'))

    def test_content_violations(self):
        body = ('Title: Demo\nOwner: Ada\nProject Note: [[tickets-system/demo/project]]\n'
                '## User Story\nAs a user, I want a thing, so that it works.\n'
                '## Constraints/Assumptions\nNone beyond the defaults.\n'
                '## Scope and ownership\n- Role: Delivery\n- Outcome and implementation ownership: all\n'
                '- Excludes / other owners: none\n- Dependencies: none\n- Verification: tests\n'
                'Traceability Mode: Standalone\nStandalone Rationale: small\nStandalone Local Success Criterion: works\n')
        self.assertEqual(planning.ticket_content_violations(body, {}, 'demo'), [])
        self.assertEqual(self.codes(planning.ticket_content_violations(body, {'epic': 'DEM-E-001'}, 'demo')),
                         ['Standalone ticket must not have an epic'])
        linked = body.replace('Standalone', 'Epic-Linked', 1)
        self.assertEqual(planning.parent_epic(linked, {'epic': 'DEM-E-001'}), 'DEM-E-001')
        self.assertIsNone(planning.parent_epic(body, {'epic': 'DEM-E-001'}))
        self.assertIn('Epic contribution is required',
                      self.codes(planning.ticket_content_violations(linked, {'epic': 'DEM-E-001'}, 'demo')))

    def test_epic_parent(self):
        self.assertEqual(planning.epic_parent_violations('DEM-E-001', project()), [])
        for epic in ('DEM-T-001', 'DEM-E-000', 'OTH-E-001', 'epic'):
            self.assertEqual(len(planning.epic_parent_violations(epic, project())), 1, epic)
        self.assertEqual(planning.canonical_epic_violations(True, 'DEM-E-001', 'DEM-E-001-launch',
                                                            {'entity': 'epic', 'projectKey': 'DEM'}, 'DEM'), [])
        for linked, stem, meta in ((False, 'DEM-E-001-launch', {'entity': 'epic', 'projectKey': 'DEM'}),
                                   (True, 'DEM-E-001', {'entity': 'epic', 'projectKey': 'DEM'}),
                                   (True, 'DEM-E-001-launch', {'entity': 'ticket', 'projectKey': 'DEM'})):
            self.assertEqual(len(planning.canonical_epic_violations(linked, 'DEM-E-001', stem, meta, 'DEM')), 1)

    def test_scenarios_evidence_and_checklist(self):
        scenarios = ('## Acceptance Criteria (Gherkin)\nScenario: happy\nGiven a\nWhen b\nThen c\n'
                     'Scenario: edge\nGiven a\nWhen b\nThen\n')
        self.assertEqual(self.codes(planning.scenario_violations(scenarios)),
                         ['Each Then requires substantive text on the same line'])
        self.assertEqual(self.codes(planning.scenario_violations('')),
                         ['Happy path and edge/failure/constraint scenarios are required'])
        evidence = '## Sanitized Evidence\n- Feedback entry IDs: a:1\n- Actor/role: worker\n'
        self.assertEqual(planning.pi_feedback_entries(evidence), 'a:1')
        self.assertEqual(len(planning.pi_evidence_violations(evidence)), 4)
        self.assertEqual(planning.readiness_template(True), 'process-improvement-template.md')
        self.assertEqual(planning.readiness_template(False), 'ticket-template.md')
        template = '## Definition of Ready Checklist\n- [ ] Scoped\n- [ ] Tested\n'
        done = '## Definition of Ready Checklist\n- [x] Scoped\n- [X] Tested\n'
        self.assertEqual(planning.checklist_violations(done, template), [])
        self.assertEqual(self.codes(planning.checklist_violations(done.replace('[X]', '[ ]'), template)),
                         ['Definition of Ready checklist must be complete'])
        self.assertEqual(self.codes(planning.checklist_violations('## Definition of Ready Checklist\n- [x] Scoped\n', template)),
                         ['Missing required readiness items'])


class TicketTransitionTest(PlanningModelTest):
    def test_authorization_and_recovery(self):
        planning.require_authorization(True, 'why')
        for authorize, reason in ((False, 'why'), (True, ''), (True, '  ')):
            self.assertFails('authorization_required', planning.require_authorization, authorize, reason)
        planning.require_recovery_branch({'planning': {'branch': 'b'}}, 'b')
        self.assertFails('invalid_recovery', planning.require_recovery_branch, {'planning': {}}, 'b')

    def test_transitions(self):
        planning.admit_transition('Ready', 'In Progress', 'go', '')
        planning.admit_transition('In Progress', 'Blocked', 'stuck', 'We are stuck on it')
        self.assertFails('invalid_ticket', planning.admit_transition, 'Open', 'In Progress', 'go', '')
        self.assertFails('invalid_ticket', planning.admit_transition, None, 'In Progress', 'go', '')
        self.assertFails('invalid_transition', planning.admit_transition, 'Draft', 'In Progress', 'go', '')
        self.assertFails('invalid_transition', planning.admit_transition, 'Done', 'In Progress', 'go', '')
        self.assertFails('blocker_missing', planning.admit_transition, 'In Progress', 'Blocked', 'stuck', 'body')
        planning.require_preflight('Done', False)
        self.assertFails('preflight_required', planning.require_preflight, 'In Progress', False)
        planning.require_closure('Blocked', None)
        self.assertFails('closure_required', planning.require_closure, 'Done', None)
        planning.require_brief_pin({'record': 'r'}, {'record': 'r'})
        self.assertFails('dispatch_identity', planning.require_brief_pin, {}, {'record': 'r'})

    def test_planning_pins(self):
        history = [{'record': 'old'}, {'record': 'r', 'handoff': {'outcome_status': 'COMPLETE'}}]
        self.assertTrue(planning.journal_pin(history, 'r'))
        self.assertFalse(planning.journal_pin([{'record': 'r'}], 'r'))
        self.assertFails('dispatch_identity', planning.journal_pin, None, 'r')
        self.assertFails('dispatch_identity', planning.journal_pin, history, 'old')
        self.assertEqual(planning.single_pin(None, 'r'), 'r')
        self.assertFails('dispatch_identity', planning.single_pin, 'r', 's')
        self.assertEqual(planning.blocking_record('r', None), 'r')
        self.assertEqual(planning.blocking_record(None, 'a'), 'a')
        self.assertEqual(planning.blocking_record('r', 'r'), 'r')
        self.assertIsNone(planning.blocking_record(None, None))
        self.assertFails('dispatch_identity', planning.blocking_record, 'r', 'a')
        planning.require_pin_identity({'ticket': 'T', 'planning_root': '/p'}, 'T', '/p')
        self.assertFails('dispatch_identity', planning.require_pin_identity,
                         {'ticket': 'T', 'planning_root': '/q'}, 'T', '/p')


class QuestionTest(PlanningModelTest):
    entries = [(1, 'p1', {'writer': 'w1'}, 'a1', 'o1'), (2, 'p2', {'writer': 'w2'}, 'a2', 'o2')]

    def test_question_entry(self):
        self.assertEqual(planning.question_entry(self.entries, 'a2', 'o2')[0], 2)
        self.assertEqual(planning.question_entry(self.entries, 'a1', 'w1', answering=True)[0], 1)
        self.assertFails('assignment_missing', planning.question_entry, self.entries, 'a3', 'o3')
        self.assertFails('assignment_ambiguous', planning.question_entry, self.entries * 2, 'a1', 'o1')
        self.assertFails('writer_mismatch', planning.question_entry, self.entries, 'a1', 'w1')

    def test_active_asker(self):
        planning.require_active_asker({}, 2, 'a', 'w')
        active = {'SOFTWARE_FACTORY_COMPONENT': 'ticket_orchestrator', 'SOFTWARE_FACTORY_ASSIGNMENT_ID': 'a',
                  'SOFTWARE_FACTORY_WORKER_NAME': 'w'}
        planning.require_active_asker(active, 1, 'a', 'w')
        self.assertFails('dispatch_identity', planning.require_active_asker, active, 2, 'a', 'w')
        self.assertFails('dispatch_identity', planning.require_active_asker, active, 1, 'a', 'x')

    def test_sequences_and_originals(self):
        planning.require_body('text')
        self.assertFails('invalid_body', planning.require_body, ' \n')
        self.assertEqual(planning.sequence_file('answer-03.md'), ('answer', '03'))
        self.assertIsNone(planning.sequence_file('notes.md'))
        self.assertEqual(planning.canonical_sequence('12'), 12)
        for digits in ('3', '00', '003'):
            self.assertFails('question_corrupt', planning.canonical_sequence, digits)
        planning.require_answered_questions({1, 2}, {1})
        self.assertFails('question_corrupt', planning.require_answered_questions, {1}, {2})
        self.assertEqual(planning.next_sequence(set()), 1)
        self.assertEqual(planning.next_sequence({1, 4}), 5)
        fields = {'attempt': 1, 'sequence': 1, 'run': 'r', 'question_sha256': planning.digest('body\n')}
        planning.check_original('question', fields, 'body\n', {'run': 'r'})
        self.assertFails('question_mismatch', planning.check_original, 'question', fields, 'other\n', {'run': 'r'})
        self.assertFails('question_mismatch', planning.check_original, 'question', fields, 'body\n', {'run': 's'})
        self.assertFails('answer_mismatch', planning.check_original, 'answer', fields, 'body\n', {})

    def test_answer_binding(self):
        planning.require_earlier_attempt({'attempt': 3}, 2)
        for fields, attempt in (({'attempt': 2}, 2), ({}, 1), ({'attempt': 2}, 0)):
            self.assertFails('answer_mismatch', planning.require_earlier_attempt, fields, attempt)
        opened = {'run': 'r', 'ticket': 't', 'factory_run': 'f', 'record': 'd'}
        prior = {**opened, 'attempt': 1, 'outcome': 'o', 'writer': 'w'}
        question = {'assignment': 'a1'}
        self.assertFalse(planning.answer_source_conflicts(prior, 1, opened, 'o', 's', question, 'a1'))
        self.assertTrue(planning.answer_source_conflicts(prior, 2, opened, 'o', 's', question, 'a1'))
        self.assertTrue(planning.answer_source_conflicts(dict(prior, dispatch='x'), 1, opened, 'o', 's', question, 'a1'))
        self.assertTrue(planning.answer_source_conflicts(prior, 1, opened, 'o', 's', question, 'a2'))
        self.assertFalse(planning.replacement_conflicts({'assignment': 'a2', 'writer': 'w'}, prior, 'a1'))
        self.assertTrue(planning.replacement_conflicts({'assignment': 'a1', 'writer': 'w'}, prior, 'a1'))
        self.assertTrue(planning.replacement_conflicts({'assignment': 'a2', 'writer': 'x'}, prior, 'a1'))
        self.assertEqual(planning.binding_sequence({'sequence': 2}), 2)
        for binding in (None, {}, {'sequence': 0}, {'sequence': '1'}, {'sequence': True}):
            self.assertIsNone(planning.binding_sequence(binding))

    def test_replacement_draft(self):
        planning.require_plain_draft({'attempt': 2}, 'Do it')
        self.assertFails('invalid_draft', planning.require_plain_draft, {}, ' ')
        self.assertFails('invalid_draft', planning.require_plain_draft, {'answer_sha256': 'x'}, 'Do it')
        attempts = [(1, 'p', {}, 'a1', 'o1'), (2, 'p', {}, 'a2', 'o2')]
        draft = {'attempt': 3, 'orchestrator': 'o3', 'assignment': 'a3'}
        self.assertEqual(planning.latest_attempt(attempts, draft)[0], 2)
        for change in ({'attempt': 2}, {'orchestrator': 'o2'}, {'assignment': 'a1'}):
            self.assertFails('dispatch_identity', planning.latest_attempt, attempts, {**draft, **change})
        self.assertFails('dispatch_identity', planning.latest_attempt, [], draft)
        opened = {'record': 'd', 'run': 'r', 'ticket': 't'}
        planning.require_current_owner(dict(opened), opened, {}, 2)
        planning.require_current_owner(dict(opened), opened, {'attempt': 2}, 2)
        self.assertFails('dispatch_identity', planning.require_current_owner, dict(opened), opened, {'attempt': 1}, 2)
        self.assertFails('dispatch_identity', planning.require_current_owner, {}, opened, {}, 2)


class DocsTest(PlanningModelTest):
    def test_sections_links_and_references(self):
        body = '# ADR\n## Status\n## Context\n## Decision\n## Implementation References\n`src/a.py` `api:<path>`\n'
        self.assertEqual(planning.missing_sections('adr', body), ['Consequences'])
        self.assertIsNone(planning.missing_sections('essay', body))
        self.assertIsNone(planning.missing_sections(None, body))
        self.assertEqual(planning.implementation_references(body), ['src/a.py', 'api:<path>'])
        self.assertEqual(planning.implementation_references('# Plain\n'), [])
        self.assertEqual(planning.doc_links('See [[docs/demo/flow#Main|flow]] and [[ docs/x ]] [[other]]'), ['docs/demo/flow'])
        self.assertTrue(planning.placeholder('api:<path>'))
        self.assertFalse(planning.placeholder('src/a.py'))
        self.assertIn('Implementation References', planning.DOC_SECTIONS['module'])


class AllocationTest(PlanningModelTest):
    def test_slug_and_type(self):
        self.assertEqual(planning.note_slug('Add Login!'), 'add-login')
        self.assertFails('allocation_failed', planning.note_slug, '!!!')
        self.assertFails('allocation_failed', planning.note_slug, 'two\nlines')
        types = project()['ticketTypes']
        self.assertTrue(planning.allocation_type('ticket', 'E', types))
        self.assertFalse(planning.allocation_type('ticket', 'PI', types))
        self.assertFalse(planning.allocation_type('intake', 'R', types))
        self.assertFails('allocation_failed', planning.allocation_type, 'ticket', 'R', types)
        self.assertFails('allocation_failed', planning.allocation_type, 'ticket', 'X', types)

    def test_issued_ids(self):
        ids = planning.IssuedIds('DEM', shared=True, managed_r=False)
        ids.add('DEM-T-001', 'a')
        ids.add('DEM-R-001', 'b')
        ids.add('DEM-T-001', 'external', external=True)
        self.assertEqual(ids.found, {('T', 1): 'external', ('R', 1): 'b'})
        for identifier in ('DEM-T-001', 'DEM-E-001', 'DEM-T-000', 'OTH-T-002'):
            self.assertFails('allocation_failed', ids.add, identifier, 'c')
        per_type = planning.IssuedIds('DEM', shared=False, managed_r=False)
        per_type.add('DEM-T-001', 'a')
        per_type.add('DEM-E-001', 'b')

    def test_inventoried_notes(self):
        types = project()['ticketTypes']
        self.assertEqual(planning.inventory_filename_id('DEM', 'DEM-T-001-x', 'p'), 'DEM-T-001')
        self.assertEqual(planning.inventory_filename_id('DEM', 'notes', 'p'), '')
        self.assertFails('allocation_failed', planning.inventory_filename_id, 'DEM', 'DEM-T-01-x', 'p')
        self.assertEqual(planning.inventory_note_id('DEM', 'DEM-T-001', 'Ticket ID: DEM-T-001\n', types, 'p'), ('DEM-T-001', 'T'))
        self.assertEqual(planning.inventory_note_id('DEM', '', 'Ticket ID: unallocated\n', types, 'p'), ('', None))
        self.assertEqual(planning.inventory_note_id('DEM', '', 'Ticket ID: DEM-PI-002\n', types, 'p'), ('DEM-PI-002', 'PI'))
        for file_id, text in (('', 'Ticket ID: a\nEpic ID: b\n'), ('', 'Ticket ID: DEM-R-001\n'),
                              ('DEM-T-001', 'Ticket ID: DEM-T-002\n'), ('', 'Ticket ID: DEM-X-001\n'),
                              ('', 'Ticket ID: DEM-E-001\n')):
            self.assertFails('allocation_failed', planning.inventory_note_id, 'DEM', file_id, text, types, 'p')
        self.assertEqual(planning.filed_feedback('- Feedback entry IDs: a:1, b:2\n'), ['a:1, b:2'])

    def test_existing_intake_location_and_template(self):
        planning.require_unnumbered_intake({'entity': 'request-intake', 'projectKey': 'DEM'},
                                           'Request Intake ID: unallocated\n', 'idea', 'DEM')
        for meta, body, stem in (({'entity': 'ticket', 'projectKey': 'DEM'}, '', 'idea'),
                                 ({'entity': 'request-intake', 'projectKey': 'DEM'}, 'Request Intake ID: DEM-R-001\n', 'idea'),
                                 ({'entity': 'request-intake', 'projectKey': 'DEM'}, '', 'DEM-R-001-idea')):
            self.assertFails('allocation_failed', planning.require_unnumbered_intake, meta, body, stem, 'DEM')
        self.assertEqual(planning.filing_location('intake', False, {}, 'demo'), 'intakes')
        self.assertEqual(planning.filing_location('intake', False, {'intakeFilingLocation': 'tickets-system/demo/in'}, 'demo'), 'in')
        self.assertEqual(planning.filing_location('ticket', True, {}, 'demo'), 'epics')
        self.assertFails('allocation_failed', planning.filing_location, 'intake', False, {'intakeFilingLocation': ''}, 'demo')
        self.assertEqual(planning.note_template('intake', 'R', False), ('request-intake-template.md', 'Request Intake ID'))
        self.assertEqual(planning.note_template('ticket', 'PI', False), ('process-improvement-template.md', 'Ticket ID'))
        self.assertEqual(planning.note_template('ticket', 'E', True), ('epic-template.md', 'Epic ID'))
        planning.require_single_label('Ticket ID: x\n', 'Ticket ID')
        self.assertFails('allocation_failed', planning.require_single_label, 'Ticket ID:\nTicket ID:\n', 'Ticket ID')

    def test_pi_evidence(self):
        evidence = {
            'feedback_entry_ids': 'a:1', 'actor_role': 'worker', 'run_ticket': 'r/t', 'observation': 'slow',
            'impact': 'time', 'affected_tool': 'factory'}
        planning.require_pi_evidence(evidence)
        for bad in (None, dict(evidence, impact=''), dict(evidence, impact='a\nb'), dict(evidence, impact='...')):
            self.assertFails('allocation_failed', planning.require_pi_evidence, bad)
        planning.require_unfiled({'a:1'}, {'b:1'})
        self.assertIn('a:1', self.assertFails('allocation_failed', planning.require_unfiled, {'a:1'}, {'a:1'}))
        template = ''.join(f'- {label}:\n' for label in ('Feedback entry IDs', 'Actor/role', 'Run and ticket',
                                                          'Observation', 'Impact', 'Affected instruction or tool'))
        filled = planning.fill_pi_evidence(template, evidence)
        self.assertIn('- Impact: time\n', filled)
        self.assertFails('allocation_failed', planning.fill_pi_evidence, template + '- Impact:\n', evidence)

    def test_numbers_and_counters(self):
        metadata = project(nextTicketNumbers={'E': 1, 'T': 4})
        number, migrated, shared = planning.allocate_number('ticket', 'T', metadata, {('T', 7): 'p'})
        self.assertEqual((number, shared), (8, False))
        self.assertEqual(metadata['nextTicketNumbers']['T'], 4, 'the input metadata is left untouched')
        self.assertEqual(planning.advance_counter(migrated, 'ticket', 'T', shared, number)['nextTicketNumbers']['T'], 9)
        number, migrated, _ = planning.allocate_number('ticket', 'PI', metadata, {})
        self.assertEqual((number, migrated['ticketTypes']['PI'], migrated['nextTicketNumbers']['PI']),
                         (1, {'name': 'Process Improvement', 'level': 'ticket'}, 1))
        legacy = {k: v for k, v in project().items() if k not in ('nextTicketNumbers', 'nextIntakeNumber')}
        legacy['nextTicketNumber'] = 5
        number, migrated, shared = planning.allocate_number('ticket', 'T', legacy, {('E', 2): 'p'})
        self.assertEqual((number, shared, migrated['nextTicketNumbers']), (1, False, {'E': 3, 'T': 1}))
        legacy['ticketTypes'] = dict(legacy['ticketTypes'], R={'name': 'Request Intake', 'level': 'ticket'})
        number, migrated, shared = planning.allocate_number('ticket', 'T', legacy, {('R', 6): 'p'})
        self.assertEqual((number, shared), (7, True))
        self.assertEqual(planning.advance_counter(migrated, 'ticket', 'T', shared, number)['nextTicketNumber'], 8)
        number, migrated, _ = planning.allocate_number('intake', 'R', legacy, {('R', 6): 'p'})
        self.assertEqual((number, migrated['nextIntakeNumber'], 'R' in migrated['ticketTypes']), (7, 7, False))
        self.assertEqual(planning.advance_counter(migrated, 'intake', 'R', True, 7)['nextIntakeNumber'], 8)
        self.assertEqual(planning.issued_id('DEM', 'T', 7), 'DEM-T-007')

    def test_note_text(self):
        self.assertEqual(planning.number_intake('---\na: 1\n---\nRequest Intake ID:\n', 'DEM-R-001'),
                         '---\na: 1\n---\nRequest Intake ID: DEM-R-001\n')
        self.assertEqual(planning.number_intake('---\na: 1\n---\nBody\n', 'DEM-R-001'),
                         '---\na: 1\n---\nRequest Intake ID: DEM-R-001\nBody\n')
        body = 'Ticket ID:\nTitle:\nProject Note:\n- Source intake: [[old]]\n'
        self.assertEqual(planning.new_note_body(body, 'Ticket ID', 'DEM-T-001', 'Login', 'demo'),
                         'Ticket ID: DEM-T-001\nTitle: Login\nProject Note: [[tickets-system/demo/project]]\n'
                         '- Source intake:\n')


class BootstrapTest(PlanningModelTest):
    def test_types(self):
        types = planning.bootstrap_types(planning.default_types())
        self.assertEqual(set(types), {'E', 'T', 'PI'})
        self.assertIsNot(planning.default_types(), planning.default_types())
        for value in (None, {}, {'R': {}}, {'PI': {'name': 'Other', 'level': 'ticket'}},
                      {'e': {'name': 'Epic', 'level': 'epic'}}, {'T': {'name': 'Task', 'level': 'ticket'}}):
            self.assertFails('bootstrap_invalid', planning.bootstrap_types, value)

    def test_identity_and_workspace(self):
        planning.require_project_identity('demo-app', 'Demo', 'DEM')
        for slug, name, key in (('Demo', 'Demo', 'DEM'), ('demo', ' ', 'DEM'), ('demo', 'Demo', 'dem')):
            self.assertFails('bootstrap_invalid', planning.require_project_identity, slug, name, key)
        planning.require_reuse_root_alone(None, None)
        self.assertFails('bootstrap_invalid', planning.require_reuse_root_alone, 'ws', None)
        planning.require_workspace_slug('ws-1')
        self.assertFails('bootstrap_invalid', planning.require_workspace_slug, 'WS')

    def test_containment(self):
        from pathlib import PurePosixPath as P
        self.assertTrue(planning.strictly_inside(P('/a/b'), P('/a')))
        self.assertFalse(planning.strictly_inside(P('/a'), P('/a')))
        self.assertFalse(planning.strictly_inside(P('/b'), P('/a')))

    def test_new_project_and_scaffold(self):
        types = planning.bootstrap_types(planning.default_types())
        metadata = planning.new_project(' Demo ', 'DEM', types)
        self.assertEqual(metadata['name'], 'Demo')
        self.assertEqual(metadata['nextTicketNumbers'], {'E': 1, 'T': 1, 'PI': 1})
        self.assertEqual(planning.validate_project(metadata), 'DEM')
        planning.require_scaffold(dict(metadata), metadata)
        self.assertFails('bootstrap_verification', planning.require_scaffold, dict(metadata, name='Other'), metadata)
        self.assertFails('invalid_project', planning.require_scaffold, {}, metadata)


if __name__ == '__main__':
    unittest.main()
