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


def legacy_project(**overrides):
    """A project from before intakes had their own numbers: one shared counter, and R registered as a type."""
    types = dict(project()['ticketTypes'], R={'name': 'Request Intake', 'level': 'ticket'})
    return {'name': 'Demo', 'projectKey': 'DEM', 'ticketTypes': types, 'nextTicketNumber': 5, **overrides}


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
        self.assertEqual(planning.validate_project(legacy_project()), 'DEM')

    def test_invalid_projects(self):
        legacy = legacy_project()
        for message, metadata in (
                ('name must be a non-empty project name', project(name=' ')),
                ('projectKey must be an uppercase project identifier', project(projectKey='dem')),
                ('projectKey must be an uppercase project identifier', project(projectKey=None)),
                ('Project must use exactly one ticket counter schema', project(nextTicketNumber=1)),
                ('nextIntakeNumber must be a positive integer', project(nextIntakeNumber=0)),
                ('nextTicketNumbers must contain a positive counter', project(nextTicketNumbers={'E': 1})),
                ('nextTicketNumbers must contain a positive counter', project(nextTicketNumbers={'E': 1, 'T': 0})),
                ('nextTicketNumbers must contain a positive counter', project(nextTicketNumbers=['E', 'T'])),
                ('nextTicketNumber must be a positive integer', dict(legacy, nextTicketNumber=0)),
                ('Mixed R ticket and intake numbering', dict(legacy, nextIntakeNumber=1)),
                ('Per-type projects cannot configure the reserved R type',
                 {k: v for k, v in project(ticketTypes=legacy['ticketTypes']).items() if k != 'nextIntakeNumber'}),
                ('Legacy R type must represent Request Intake',
                 legacy_project(ticketTypes={'R': {'name': 'Retro', 'level': 'ticket'}}))):
            with self.subTest(message, metadata=metadata):
                self.assertIn(message, self.assertFails('invalid_project', planning.validate_project, metadata))

    def test_the_development_log_is_the_declared_one_or_the_only_one(self):
        def place(tracked=(), unusable=lambda path: None, **declared):
            return planning.development_log(declared, tracked, unusable)
        log, other = 'docs/DEVELOPMENT-LOG.md', 'DEVELOPMENT-LOG.md'
        for answer, path, source in (
                (place([log, other], developmentLog='docs/LOG.md'), 'docs/LOG.md', 'declared'),
                (place(['docs/NOTES.md', '.hidden/DEVELOPMENT-LOG.md', log]), log, 'existing'),
                (place(), None, 'undecided'), (place([log, other]), None, 'undecided')):
            self.assertEqual((answer['path'], answer['source']), (path, source))
        self.assertEqual(place([log, other])['found'], [log, other])
        for declared in (None, '/LOG.md', 'docs/../LOG.md', '.hidden/LOG.md', 'docs/LOG.txt', 'docs\\LOG.md', 'a\tb.md'):
            self.assertFails('invalid_project', place, developmentLog=declared)
        self.assertIn('is a folder', self.assertFails('unsafe_path', place, [log], lambda path: 'is a folder'))

    def test_lifecycle_is_its_section(self):
        body = '# Demo\n## Application Lifecycle\nPrototype stage.\n## Next\nother\n'
        self.assertEqual(planning.lifecycle(body), 'Prototype stage.')
        self.assertEqual(planning.lifecycle('# Demo\n'), '')

    def test_policies_must_support_per_type_numbering(self):
        self.assertTrue(planning.policies_support_numbering('Per-type nextTicketNumbers', 'nextIntakeNumber: 1'))
        self.assertFalse(planning.policies_support_numbering('Per-type', 'nextIntakeNumber: 1'))
        self.assertFalse(planning.policies_support_numbering('nextTicketNumbers', 'nextIntakeNumber: 1'))
        self.assertFalse(planning.policies_support_numbering('Per-type nextTicketNumbers', ''))


class TicketReadinessTest(PlanningModelTest):
    def test_registered_types_and_replay_ownership(self):
        metadata = project()
        self.assertTrue(planning.registered_type(metadata, 'T', 'ticket'))
        self.assertFalse(planning.registered_type(metadata, 'E', 'ticket'))
        self.assertFalse(planning.registered_type(metadata, 'X', 'ticket'))
        self.assertFalse(planning.registered_type({'ticketTypes': {'R': {'level': 'ticket'}}}, 'R', 'ticket'))
        owner = 'DEM-T-001 via [[tickets-system/demo/tickets/DEM-T-001-x|DEM-T-002]]'
        stems = {link: link.rsplit('/', 1)[-1] for link in planning.wiki_links(owner)}
        self.assertTrue(planning.replay_required(owner, stems, metadata, 'DEM-T-001'))
        linked, notes = '[[tickets-system/demo/tickets/DEM-T-001-x]]', '[[tickets-system/demo/notes]]'
        stems.update({link: link.rsplit('/', 1)[-1] for link in planning.wiki_links(linked + notes)})
        self.assertTrue(planning.replay_required(linked + notes, stems, metadata, 'DEM-T-001'))
        self.assertTrue(planning.replay_required('DEM-T-001, not OTH-T-001', {}, metadata, 'DEM-T-001'))
        self.assertFalse(planning.replay_required('DEM-T-001 and DEM-T-002', {}, metadata, 'DEM-T-001'))
        self.assertFalse(planning.replay_required('DEM-E-001', {}, metadata, 'DEM-E-001'))

    def test_planning_ticket_and_pin(self):
        self.assertTrue(planning.names_ticket('DEM-T-001-demo', 'DEM-T-001'))
        self.assertTrue(planning.names_ticket('DEM-T-001', 'DEM-T-001'))
        self.assertFalse(planning.names_ticket('DEM-T-0010', 'DEM-T-001'))
        self.assertIsNone(planning.planning_ticket([]))
        self.assertEqual(planning.planning_ticket(['a']), 'a')
        self.assertFails('ambiguous_id', planning.planning_ticket, ['a', 'b'])
        pinned = {'path': '/t.md', 'role': 'Delivery', 'replay_required': True}
        route = {'checklist': False, 'replay_required': True}
        planning.admit_planning(pinned, {'planning': pinned, 'routes': [route]}, '/t.md')
        planning.admit_planning(None, {'planning': None, 'routes': []})
        planning.admit_planning(pinned, {'planning': pinned, 'routes': []})
        free = dict(pinned, replay_required=False)
        planning.admit_planning(free, {'planning': free, 'routes': [dict(route, replay_required=False)]})
        for found, brief, path in ((pinned, {'planning': None, 'routes': []}, None),
                                   (pinned, {'planning': pinned, 'routes': []}, '/u.md'),
                                   (None, {'planning': None, 'routes': []}, '/t.md'),
                                   (pinned, {'planning': pinned, 'routes': [dict(route, replay_required=False)]}, None),
                                   (pinned, {'planning': pinned, 'routes': [dict(route, checklist=True)]}, None)):
            self.assertFails('invalid_route', planning.admit_planning, found, brief, path)
        # Before its intake is confirmed only the ticket itself is pinned, as its scope can still be corrected (ADR-046).
        for found, waiting, holds in ((free, False, False), (free, True, True), (dict(pinned, path='/u.md'), True, False),
                                      (None, True, False)):
            self.assertIs(planning.planning_holds(found, {'planning': pinned}, waiting=waiting), holds)

    def test_identity_violations(self):
        def messages(identifier='DEM-T-001', stem=None, in_tickets=True, resumed=False, **meta):
            return self.codes(planning.ticket_identity_violations(
                identifier, stem or f'{identifier}-x', in_tickets, {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready', **meta},
                project(), resumed=resumed, allow_pi=False))
        self.assertEqual(messages(), [])
        self.assertEqual(messages(status='Blocked', resumed=planning.resumes('Blocked', True)), [])
        self.assertFalse(planning.resumes('Blocked', False))
        self.assertFalse(planning.resumes('Ready', True))
        for found, message in (
                (messages('OTH-T-001'), 'Ticket ID must be a padded positive ID belonging to this project'),
                (messages('DEM-E-001'), 'Ticket type must be registered at ticket level'),
                (messages(stem='DEM-T-0010'), 'Ticket filename ID must match in the tickets folder'),
                (messages(in_tickets=False), 'Ticket filename ID must match in the tickets folder'),
                (messages(projectKey='OTH'), 'Ticket projectKey must match project'),
                (messages(entity='epic'), 'Expected ticket entity'),
                (messages(status='Draft'), 'Ticket is not ready for delivery')):
            self.assertEqual(found, [message])

    def test_content_violations(self):
        body = ('Title: Demo\nOwner: Ada\nProject Note: [[tickets-system/demo/project]]\n'
                '## User Story\nAs a user, I want a thing, so that it works.\n'
                '## Constraints/Assumptions\nNone beyond the defaults.\n'
                '## Scope and ownership\n- Role: Delivery\n- Outcome and implementation ownership: all\n'
                '- Excludes / other owners: none\n- Dependencies: none\n- Verification: tests\n'
                'Traceability Mode: Standalone\nStandalone Rationale: small\nStandalone Local Success Criterion: works\n')
        self.assertEqual(planning.ticket_content_violations(body, {}, 'demo'), [])
        linked = body.replace('Standalone', 'Epic-Linked', 1) + 'Contribution to Epic Outcome: progress\n'
        self.assertEqual(planning.ticket_content_violations(linked, {'epic': 'DEM-E-001'}, 'demo'), [])
        for text, epic, message in (
                (body.replace('Demo', ''), None, 'Title is required'),
                (body.replace('demo/project', 'other/project'), None, 'Project Note must identify this project'),
                (body.replace('so that', 'and'), None, 'User story must identify actor, behavior and outcome'),
                (body.replace('None beyond the defaults.', '...'), None, 'Explicit constraints or assumptions are required'),
                (body.replace('Role: Delivery', 'Role: Both'), None, 'Role must be Delivery or Integration checklist'),
                (body.replace('Verification: tests', ''), None, 'Scope and ownership: Verification is required'),
                (body.replace('Mode: Standalone', 'Mode: Any'), None, 'Traceability mode must be Standalone or Epic-Linked'),
                (body.replace('Rationale: small', 'Rationale:'), None, 'Standalone Rationale is required'),
                (body, 'DEM-E-001', 'Standalone ticket must not have an epic'),
                (linked, None, 'Epic ID is required'), (linked, 5, 'Epic ID is required'), (linked, '...', 'Epic ID is required'),
                (linked.replace('progress', ''), 'DEM-E-001', 'Epic contribution is required')):
            with self.subTest(message, epic=epic):
                self.assertEqual(self.codes(planning.ticket_content_violations(text, {'epic': epic}, 'demo')), [message])
        self.assertEqual(planning.parent_epic(linked, {'epic': 'DEM-E-001'}), 'DEM-E-001')
        for text, epic in ((body, 'DEM-E-001'), (linked, ''), (linked, ['DEM-E-001'])):
            self.assertIsNone(planning.parent_epic(text, {'epic': epic}))

    def test_epic_parent(self):
        self.assertEqual(planning.epic_parent_violations('DEM-E-001', project()), [])
        for epic in ('DEM-T-001', 'DEM-E-000', 'OTH-E-001', 'epic'):
            self.assertEqual(len(planning.epic_parent_violations(epic, project())), 1, epic)
        self.assertEqual(planning.canonical_epic_violations(True, 'DEM-E-001', 'DEM-E-001-launch',
                                                            {'entity': 'epic', 'projectKey': 'DEM'}, 'DEM'), [])
        for linked, stem, meta in ((False, 'DEM-E-001-launch', {'entity': 'epic', 'projectKey': 'DEM'}),
                                   (True, 'DEM-E-001', {'entity': 'epic', 'projectKey': 'DEM'}),
                                   (True, 'DEM-E-001-launch', {'entity': 'ticket', 'projectKey': 'DEM'}),
                                   (True, 'DEM-E-001-launch', {'entity': 'epic', 'projectKey': 'OTH'})):
            self.assertEqual(len(planning.canonical_epic_violations(linked, 'DEM-E-001', stem, meta, 'DEM')), 1)

    def test_scenarios_evidence_and_checklist(self):
        scenarios = ('## Acceptance Criteria (Gherkin)\nScenario: happy\nGiven a\nWhen b\nThen c\n'
                     'Scenario: edge\nGiven a\nWhen b\nThen\n')
        self.assertEqual(self.codes(planning.scenario_violations(scenarios)),
                         ['Each Then requires substantive text on the same line'])
        self.assertEqual(self.codes(planning.scenario_violations('')),
                         ['Happy path and edge/failure/constraint scenarios are required'])
        self.assertEqual(self.codes(planning.scenario_violations(scenarios.replace('When b\nThen\n', 'Then c\n'))),
                         ['Each scenario requires Given, When and Then'])
        evidence = '## Sanitized Evidence\n- Feedback entry IDs: a:1\n- Actor/role: worker\n'
        self.assertEqual(planning.pi_feedback_entries(evidence), 'a:1')
        self.assertEqual(len(planning.pi_evidence_violations(evidence)), 4)
        self.assertEqual(planning.readiness_template(True), 'process-improvement-template.md')
        self.assertEqual(planning.readiness_template(False), 'ticket-template.md')
        template = '## Definition of Ready Checklist\n- [ ] Scoped\n- [ ] Tested\n'
        done = '## Definition of Ready Checklist\n- [x] Scoped\n- [X] Tested\n'
        self.assertEqual(planning.checklist_violations(done, template), [])
        for body, required, message in (
                (done.replace('[X]', '[ ]'), template, 'Definition of Ready checklist must be complete'),
                (done + '- [x] ...\n', template, 'Definition of Ready checklist must be complete'),
                (done.replace('- [X] Tested\n', ''), template, 'Missing required readiness items'),
                (done, '', 'Missing required readiness items')):
            self.assertEqual(self.codes(planning.checklist_violations(body, required)), [message])


class TicketTransitionTest(PlanningModelTest):
    def test_authorization_and_recovery(self):
        planning.require_authorization(True, 'why')
        for authorize, reason in ((False, 'why'), (True, None), (True, '  ')):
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

    def test_a_ticket_starts_over_from_its_newest_ready_version(self):
        for status, left in (('In Progress', False), ('Blocked', False), ('Ready', True)):
            planning.require_restartable(status, left=left)
        for status, left in (('Ready', False), ('Done', True)):
            self.assertFails('invalid_transition', planning.require_restartable, status, left=left)
        versions = [('c4', 'b4', ({'status': 'In Progress'}, 'Ticket ID: DEM-T-001\n')),
                    ('c3', 'b3', ({'status': 'Ready'}, 'Ticket ID: DEM-T-002\n')),
                    ('c2', 'b2', ({'status': 'Ready'}, 'Ticket ID: DEM-T-001\n')),
                    ('c1', 'b1', ({'status': 'Ready'}, 'Ticket ID: DEM-T-001\n'))]
        self.assertEqual(planning.ready_version('DEM-T-001', versions), ('c2', 'b2'))
        self.assertFails('no_ready_version', planning.ready_version, 'DEM-T-001', versions[:2])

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
        for opened in ({'ticket': 'T', 'planning_root': '/q'}, {'ticket': 'U', 'planning_root': '/p'}):
            self.assertFails('dispatch_identity', planning.require_pin_identity, opened, 'T', '/p')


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
        for claimed in ((2, 'a', 'w'), (1, 'b', 'w'), (1, 'a', 'x')):
            self.assertFails('dispatch_identity', planning.require_active_asker, active, *claimed)

    def test_sequences_and_originals(self):
        planning.require_body('text')
        self.assertFails('invalid_body', planning.require_body, ' \n')
        self.assertEqual(planning.sequence_file('answer-03.md'), ('answer', '03'))
        self.assertIsNone(planning.sequence_file('notes.md'))
        self.assertEqual((planning.canonical_sequence('01'), planning.canonical_sequence('12')), (1, 12))
        for digits in ('3', '00', '003'):
            self.assertFails('question_corrupt', planning.canonical_sequence, digits)
        planning.require_answered_questions({1, 2}, {1})
        planning.require_answered_questions({1}, {1})
        self.assertFails('question_corrupt', planning.require_answered_questions, {1}, {2})
        self.assertEqual(planning.next_sequence(set()), 1)
        self.assertEqual(planning.next_sequence({1, 4}), 5)
        fields = {'attempt': 1, 'sequence': 1, 'run': 'r', 'question_sha256': planning.digest('body\n')}
        planning.check_original('question', fields, 'body\n', {'run': 'r'})
        for change, body, run in (({}, 'other\n', 'r'), ({}, 'body\n', 's'), ({'attempt': '1'}, 'body\n', 'r'),
                                  ({'sequence': True}, 'body\n', 'r'), ({'question_sha256': planning.digest(' \n')}, ' \n', 'r')):
            self.assertFails('question_mismatch', planning.check_original, 'question', {**fields, **change}, body, {'run': run})
        self.assertFails('answer_mismatch', planning.check_original, 'answer', fields, 'body\n', {})

    def test_answer_binding(self):
        planning.require_earlier_attempt({'attempt': 2}, 1)
        for fields, attempt in (({'attempt': 2}, 2), ({}, 1), ({'attempt': 2}, 0)):
            self.assertFails('answer_mismatch', planning.require_earlier_attempt, fields, attempt)
        opened = {'run': 'r', 'ticket': 't', 'factory_run': 'f', 'record': 'd'}
        prior = {**opened, 'attempt': 1, 'outcome': 'o', 'writer': 'w'}
        question = {'assignment': 'a1'}
        self.assertFalse(planning.answer_source_conflicts(prior, 1, opened, 'o', 's', question, 'a1'))
        for change in ({'attempt': 2}, {'attempt': True}, {'run': 'x'}, {'outcome': 'x'}, {'dispatch': 'x'}):
            self.assertTrue(planning.answer_source_conflicts({**prior, **change}, 1, opened, 'o', 's', question, 'a1'), change)
        self.assertTrue(planning.answer_source_conflicts(prior, 1, opened, 'o', 's', question, 'a2'))
        self.assertFalse(planning.replacement_conflicts({'assignment': 'a2', 'writer': 'w'}, prior, 'a1'))
        self.assertTrue(planning.replacement_conflicts({'assignment': 'a1', 'writer': 'w'}, prior, 'a1'))
        self.assertTrue(planning.replacement_conflicts({'assignment': 'a2', 'writer': 'x'}, prior, 'a1'))
        self.assertEqual(planning.binding_sequence({'sequence': 1}), 1)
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
        self.assertIsNone(planning.missing_sections(['adr'], body))
        self.assertEqual(planning.implementation_references(body), ['src/a.py', 'api:<path>'])
        self.assertEqual(planning.implementation_references('# Plain\n'), [])
        self.assertEqual(planning.doc_links('See [[docs/demo/flow#Main|flow]] and [[ docs/x ]] [[other]]'), ['docs/demo/flow'])
        self.assertTrue(planning.placeholder('api:<path>'))
        self.assertFalse(planning.placeholder('src/a.py'))
        self.assertIn('Implementation References', planning.DOC_SECTIONS['module'])

    def test_a_decision_taken_names_its_status_reason_alternative_and_cost(self):
        taken = ('## Status\nAccepted\n## Context\nIt fails.\n## Decision\nRetry it.\n## Alternatives\n### Give up\n'
                 'Why not chosen: too early\n## Consequences\n- Costs: a second call\n')
        self.assertEqual(planning.adr_gaps(taken), [])
        self.assertEqual(planning.adr_gaps(''), [
            'the status Accepted', 'a Context of its own', 'a Decision of its own', 'a named "Alternative:"',
            'its "Why not chosen:"', 'a consequence under "Negative/tradeoff:"'])


class AllocationTest(PlanningModelTest):
    def test_slug_and_type(self):
        self.assertEqual(planning.note_slug('Add Login!'), 'add-login')
        for name in ('!!!', 'two\nlines', 'two\rlines'):
            self.assertFails('allocation_failed', planning.note_slug, name)
        types = legacy_project()['ticketTypes']
        self.assertTrue(planning.allocation_type('ticket', 'E', types))
        self.assertFalse(planning.allocation_type('ticket', 'T', types))
        self.assertFalse(planning.allocation_type('ticket', 'PI', types))
        self.assertFalse(planning.allocation_type('intake', 'R', project()['ticketTypes']))
        self.assertFails('allocation_failed', planning.allocation_type, 'ticket', 'R', types)
        self.assertFails('allocation_failed', planning.allocation_type, 'ticket', 'X', types)

    def test_existing_intake_location_and_template(self):
        planning.require_unnumbered_intake({'entity': 'request-intake', 'projectKey': 'DEM'},
                                           'Request Intake ID: unallocated\n', 'idea', 'DEM')
        for meta, body, stem in (({'entity': 'ticket', 'projectKey': 'DEM'}, '', 'idea'),
                                 ({'entity': 'request-intake', 'projectKey': 'OTH'}, '', 'idea'),
                                 ({'entity': 'request-intake', 'projectKey': 'DEM'}, 'Request Intake ID:\n' * 2, 'idea'),
                                 ({'entity': 'request-intake', 'projectKey': 'DEM'}, 'Request Intake ID: DEM-R-001\n', 'idea'),
                                 ({'entity': 'request-intake', 'projectKey': 'DEM'}, '', 'DEM-R-001-idea')):
            self.assertFails('allocation_failed', planning.require_unnumbered_intake, meta, body, stem, 'DEM')
        self.assertEqual(planning.filing_location('intake', False, {}, 'demo'), 'intakes')
        self.assertEqual(planning.filing_location('intake', False, {'intakeFilingLocation': 'tickets-system/demo/in'}, 'demo'), 'in')
        self.assertEqual(planning.filing_location('ticket', True, {}, 'demo'), 'epics')
        for location in ('', 5):
            self.assertFails('allocation_failed', planning.filing_location, 'intake', False, {'intakeFilingLocation': location}, 'demo')
        self.assertEqual(planning.note_template('intake', 'R', False), ('request-intake-template.md', 'Request Intake ID'))
        self.assertEqual(planning.note_template('ticket', 'PI', False), ('process-improvement-template.md', 'Ticket ID'))
        self.assertEqual(planning.note_template('ticket', 'E', True), ('epic-template.md', 'Epic ID'))
        planning.require_single_label('Ticket ID: x\n', 'Ticket ID')
        self.assertFails('allocation_failed', planning.require_single_label, 'Ticket ID:\nTicket ID:\n', 'Ticket ID')

    def test_numbers_and_counters(self):
        metadata = project(nextTicketNumbers={'E': 1, 'T': 4})
        number, migrated, shared = planning.allocate_number('ticket', 'T', metadata, {('T', 7): 'p'})
        self.assertEqual((number, shared), (8, False))
        self.assertEqual(metadata['nextTicketNumbers']['T'], 4, 'the input metadata is left untouched')
        self.assertEqual(planning.advance_counter(migrated, 'ticket', 'T', shared, number)['nextTicketNumbers']['T'], 9)
        number, migrated, _ = planning.allocate_number('ticket', 'PI', metadata, {})
        self.assertEqual((number, migrated['ticketTypes']['PI'], migrated['nextTicketNumbers']['PI']),
                         (1, {'name': 'Process Improvement', 'level': 'ticket'}, 1))
        migrated['nextTicketNumbers']['PI'] = 5
        self.assertEqual(planning.allocate_number('ticket', 'PI', migrated, {})[0], 5, 'a registered type keeps its counter')
        shared_only = legacy_project(ticketTypes=project()['ticketTypes'])
        number, migrated, shared = planning.allocate_number('ticket', 'T', shared_only, {('E', 2): 'p'})
        self.assertEqual((number, shared, migrated['nextTicketNumbers']), (1, False, {'E': 3, 'T': 1}))
        legacy = legacy_project()
        self.assertEqual(planning.allocate_number('intake', 'R', legacy, {})[0], 1)
        self.assertEqual(planning.allocate_number('ticket', 'T', dict(legacy, nextTicketNumber=1), {})[0], 1)
        number, migrated, shared = planning.allocate_number('ticket', 'T', legacy, {('R', 6): 'p'})
        self.assertEqual((number, shared), (7, True))
        self.assertEqual(planning.advance_counter(migrated, 'ticket', 'T', shared, number)['nextTicketNumber'], 8)
        number, migrated, _ = planning.allocate_number('intake', 'R', legacy, {('R', 6): 'p'})
        self.assertEqual((number, migrated['nextIntakeNumber'], 'R' in migrated['ticketTypes']), (7, 7, False))
        self.assertEqual(planning.advance_counter(migrated, 'intake', 'R', True, 7)['nextIntakeNumber'], 8)
        self.assertEqual(planning.issued_id('DEM', 'T', 7), 'DEM-T-007')

    def test_note_text(self):
        self.assertEqual(planning.number_intake('---\na: 1\n---\nRequest Intake ID:\nRequest Intake ID: old\n', 'DEM-R-001'),
                         '---\na: 1\n---\nRequest Intake ID: DEM-R-001\nRequest Intake ID: old\n')
        self.assertEqual(planning.number_intake('---\na: 1\n---\nBody\n', 'DEM-R-001'),
                         '---\na: 1\n---\nRequest Intake ID: DEM-R-001\nBody\n')
        # Only the first of each is filled in.
        example = '\nTicket ID: an example\nTitle: an example\nProject Note: an example\nSource intake: an example\n'
        body = 'Ticket ID:\nTitle:\nProject Note:\n- Source intake: [[old]]\n' + example
        self.assertEqual(planning.new_note_body(body, 'Ticket ID', 'DEM-T-001', 'Login', 'demo'),
                         'Ticket ID: DEM-T-001\nTitle: Login\nProject Note: [[tickets-system/demo/project]]\n'
                         '- Source intake:\n' + example)


class BootstrapTest(PlanningModelTest):
    def test_types(self):
        types = planning.bootstrap_types(planning.default_types())
        self.assertEqual(set(types), {'E', 'T', 'PI'})
        self.assertIsNot(planning.default_types(), planning.default_types())
        self.assertFails('bootstrap_invalid', planning.bootstrap_types, {'T': {'name': 'Task', 'level': 'ticket'}})

    def test_identity_and_workspace(self):
        planning.require_project_identity('demo-app', 'Demo', 'DEM')
        for slug, name, key in (('Demo', 'Demo', 'DEM'), ('demo', ' ', 'DEM'), ('demo', 'Demo', 'dem'),
                                (None, 'Demo', 'DEM'), ('demo', None, 'DEM'), ('demo', 'Demo', None)):
            self.assertFails('bootstrap_invalid', planning.require_project_identity, slug, name, key)
        planning.require_reuse_root_alone(None, None)
        for other in (('ws', None), (None, 'ws')):
            self.assertFails('bootstrap_invalid', planning.require_reuse_root_alone, *other)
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
        self.assertEqual((metadata['nextTicketNumbers'], metadata['nextIntakeNumber']), ({'E': 1, 'T': 1, 'PI': 1}, 1))
        self.assertEqual(planning.validate_project(metadata), 'DEM')
        planning.require_scaffold(dict(metadata), metadata)
        self.assertFails('bootstrap_verification', planning.require_scaffold, dict(metadata, name='Other'), metadata)
        self.assertFails('invalid_project', planning.require_scaffold, {}, metadata)


if __name__ == '__main__':
    unittest.main()
