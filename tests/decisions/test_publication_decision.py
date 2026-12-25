"""May this change be published or merged? TicketDelivery's and Planning's rules, asked with plain values (ADR-045)."""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import assignment, ticket
from factorylib.planning import permission_record_project, planning_kind, planning_problems, project_versions_settled

GREEN = dict(name='CI/test', state='success')
A, B = ('100644', 'a'), ('100644', 'b')
PROJECT = '''---
name: Demo
projectKey: DEM
ticketTypes:
  T: {name: Task, level: ticket}
nextTicketNumbers:
  T: 2  # next
nextIntakeNumber: 2
stage: 1
tags: [demo]
---
# Demo
'''


class PublicationDecisionTest(unittest.TestCase):
    def test_the_destination_is_the_dispatched_branch(self):
        for ref, name in (('main', 'main'), ('origin/main', 'main'), ('refs/heads/release/1', 'release/1'),
                          ('refs/remotes/origin/main', 'main'), ('refs/heads/origin/main', 'origin/main'), ('a' * 40, None), ('abcdef1', None),
                          ('beef', 'beef'), ('HEAD', None), ('refs/tags/v1', None)):
            self.assertEqual(ticket.branch_name(ref), name)
        ticket.require_destination('work', 'work', 'main', 'main')
        for checked_out, branch, base, default in (('', 'work', 'main', 'main'), ('other', 'work', 'main', 'main'), ('main', 'main', 'dev', 'main'),
                                                   ('dev', 'dev', 'dev', 'main'), ('master', 'master', 'dev', 'dev')):
            refuses(self, 'publication_branch', ticket.require_destination, checked_out, branch, base, default)

    def test_a_pull_request_is_reused_only_when_it_is_exactly_this_one(self):
        pull = dict(number=1, state='open', merged=False, head='h', repository='a/b', head_repository='a/b', branch='work', base='main')

        def match(*pulls, head='h'):
            return ticket.matching_pull(pulls, 'a/b', 'work', 'main', head=head)
        self.assertEqual(match(pull), pull)
        merged = dict(pull, state='closed', merged=True)
        self.assertEqual(match(merged), merged)
        self.assertIsNone(match(merged, head='later'))  # An earlier pull request of a branch that is used again.
        self.assertIsNone(match(dict(merged, merged=False)))
        self.assertEqual(match(merged, dict(pull, number=2))['number'], 2)
        for change in (dict(base='dev'), dict(head_repository='fork/b'), dict(repository='x/y'), dict(branch='other')):
            refuses(self, 'pull_request_conflict', match, dict(pull, **change))
        refuses(self, 'pull_request_conflict', match, pull, dict(pull, number=2))
        self.assertEqual(ticket.pull_request_title('T-1', ' Show\n it '), 'T-1: Show it')
        self.assertEqual(ticket.pull_request_title('T-1', 'T-1 Show it'), 'T-1 Show it')
        refuses(self, 'invalid_title', ticket.pull_request_title, 'T-1', ' ')

    def test_every_approved_check_succeeds_every_time_it_ran(self):
        def codes(required, checks, runs=()):
            return [item['code'] for item in ticket.check_problems(required, checks, runs)[0]]
        self.assertEqual(codes(['CI/test'], [GREEN]), [])
        self.assertEqual(codes([], [GREEN]), ['checks_unapproved'])
        self.assertEqual(codes(['CI/test'], []), ['check_missing'])
        self.assertEqual(codes(['CI/test'], [dict(GREEN, name='Other/test')]), ['check_missing'])
        for state in ('skipped', 'neutral', 'cancelled', 'failure', 'timed_out', 'stale', 'action_required', None):
            self.assertEqual(codes(['CI/test'], [GREEN, dict(GREEN, state=state)]), ['check_not_green'])
        self.assertEqual(codes(['CI/test'], [GREEN, dict(name='CI/lint', state='pending')]), ['unfinished'])
        self.assertEqual(ticket.check_problems(['CI/test'], [GREEN, dict(name='CI/docs', state='skipped')], ()), ([], ['CI/docs']))
        for status, conclusion, code in (('completed', 'cancelled', ['check_not_green']), ('queued', None, ['unfinished']),
                                         ('completed', 'success', []), ('completed', 'skipped', [])):
            self.assertEqual(codes(['CI/test'], [GREEN], [dict(name='CI', status=status, conclusion=conclusion)]), code)

    def test_the_head_is_the_reviewed_change_whole_and_alone(self):
        def codes(expected, actual, base, reviewed=(), exempt=(), before=None):
            found = ticket.content_problems(expected=dict(f=expected), reviewed=reviewed, actual=dict(f=actual), base=dict(f=base),
                                            before=dict(f=before or base[0]),
                                            exempt=lambda path: path in exempt)
            return [item['message'] for item in found]
        self.assertEqual(codes(A, A, (None, None), 'f'), [])
        self.assertEqual(codes(None, None, (A, A), 'f'), [])  # A reviewed deletion.
        for expected, actual, base, reviewed, message in (
                (A, B, (None, None), 'f', 'differs from the reviewed'), (A, None, (B, B), 'f', 'misses the reviewed'),
                (None, B, (B, B), 'f', 'adds the unreviewed'), (A, B, (B, B), 'f', 'differs from the reviewed'),
                (('100644', 'a'), ('100755', 'a'), (None, None), 'f', 'differs from the reviewed'),
                (None, B, (None, None), '', 'adds the unreviewed'), (A, B, (A, A), '', 'changes without review'),
                (A, A, (None, None), '', 'changes without review')):  # What lies below the baseline nobody reviewed either.
            self.assertEqual(codes(expected, actual, base, reviewed), [f'The head {message} f'])
            self.assertEqual(codes(expected, actual, base, reviewed, exempt='f'), [])
        below = [f'The head changes f below the reviewed baseline too']
        self.assertEqual(codes(A, A, (None, None), 'f', before=B), below)  # The reviewers saw only what turned B into A.
        self.assertEqual(codes(A, A, (None, None), 'f', before=B, exempt='f'), [])
        self.assertEqual(codes(A, A, (B, None), 'f', before=B), [])
        self.assertEqual(codes(A, A, (None, A), 'f', before=B), [])  # The base has the result already.
        self.assertEqual(codes(A, B, (A, B), ''), [])  # The base already has it, whichever commit brought it.
        states = dict.fromkeys(('exempt', 'reviewed', 'wrong'), A)
        self.assertEqual([item['path'] for item in ticket.content_problems(
            expected=states, reviewed={'reviewed', 'wrong'}, actual=dict(states, exempt=B, wrong=B), base=dict.fromkeys(states, (None, None)),
            before=dict.fromkeys(states), exempt=lambda path: path == 'exempt')], ['wrong'])

    def test_a_note_is_the_one_its_delivery_started_with_or_its_closure_left(self):
        started, closed = (dict(status='Ready', title='Show it'), 'Text'), (dict(status='Done', title='Show it'), 'Text, closed')
        for note, authorized in ((started, True), ((dict(started[0], status='In Progress'), 'Text'), True), (closed, True),
                                 ((dict(started[0], status='Done'), 'Text'), False), ((started[0], 'Other text'), False),
                                 ((dict(started[0], title='Hide it'), 'Text'), False)):
            with self.subTest(note=note):
                self.assertEqual(ticket.note_authorized(note, started, closed), authorized)
        self.assertFalse(ticket.note_authorized(closed, started, None))
        self.assertTrue(ticket.note_authorized(closed, None, closed))
        self.assertFalse(ticket.note_authorized(started, None, closed))

    def test_a_pull_request_moved_meanwhile_is_no_longer_this_one(self):
        pull = dict(number=1, state='open', merged=False, draft=False, head='h', repository='a/b', head_repository='a/b', branch='work',
                    base='main', mergeable='clean', changes_requested=[])

        def codes(**change):
            return [item['code'] for item in ticket.pull_problems(dict(pull, **change), 'h', 'a/b', 'work', 'main')]
        self.assertEqual(codes(), [])
        for change in (dict(base='dev'), dict(head_repository='fork/b'), dict(repository='x/y'), dict(branch='other')):
            self.assertEqual(codes(**change), ['destination_differs'])
        for change, code in ((dict(head='i'), 'head_differs'), (dict(draft=True), 'draft'), (dict(changes_requested=['owner']), 'changes_requested'),
                             (dict(mergeable='unknown'), 'unfinished'), (dict(mergeable='dirty'), 'not_mergeable')):
            self.assertEqual(codes(**change), [code])
        self.assertEqual(codes(mergeable='has_hooks'), [])

    def test_the_list_of_decisions_is_replaced_in_place(self):
        body = ticket.pull_request_body('Shows it.\n', '- One')
        self.assertEqual(ticket.pull_request_body(body, '- One'), body)
        later = ticket.pull_request_body(body + '\nA note by the owner.\n', '- Two')
        self.assertNotIn('- One', later)
        self.assertTrue(later.startswith('Shows it.') and '- Two' in later and later.endswith('A note by the owner.\n'))
        self.assertEqual(ticket.pull_request_body(later, ''), 'Shows it.\n\nA note by the owner.\n')
        self.assertEqual(ticket.pull_request_body('Shows it.', ''), 'Shows it.\n')
        start, end = (line for line in body.splitlines() if line.startswith('<!--'))
        for broken in (body.replace(end, ''), body.replace(start, ''), body + body, f'{end}\n{start}\n- One'):
            refuses(self, 'pull_request_text', ticket.pull_request_body, broken + 'A note by the owner.', '- Two')

    def test_two_decisions_may_not_give_a_path_two_states(self):
        self.assertEqual(ticket.publication_overlay([('tests', dict(t=A)), ('code', dict(t=A, c=None))]), dict(t=A, c=None))
        refuses(self, 'candidate_ambiguous', ticket.publication_overlay, [('tests', dict(t=A)), ('code', dict(t=B))])

    def test_the_owners_permission_and_the_facts_give_one_answer(self):
        allowed = dict(action='merge', answer='allowed', reason='Granted', next='')
        asked = dict(allowed, answer='ask', reason='Not granted', next='Ask')
        held, running = ticket.problem('draft', 'A draft'), ticket.problem('unfinished', 'Running')
        wait = 'Run this command again when GitHub has finished'
        for permission, problems, answer, reason, step in (
                (allowed, [], 'allowed', 'Granted', ''), (allowed, [held], 'ask', 'A draft', 'Fix it'), (allowed, [running], 'ask', 'Running', wait),
                (allowed, [running, held], 'ask', 'Running; A draft', 'Fix it'), (asked, [held], 'ask', 'Not granted', 'Ask')):
            with self.subTest(permission=permission['answer'], problems=problems):
                found = ticket.publication(permission, problems, next_step='Fix it')
                self.assertEqual((found['answer'], found['reason'], found['next']), (answer, reason, step))

    def test_credentials_are_found_by_format_and_never_shown(self):
        for text, kind in (('-----BEGIN OPENSSH PRIVATE KEY-----', 'private key'), ('ghp_' + 'a' * 36, 'GitHub token'),
                           ('AKIA' + 'A' * 16, 'AWS access key'), ('sk-ant-' + 'a' * 24, 'Anthropic key')):
            self.assertEqual([found for found, _ in assignment.credentials(f'x {text} y')], [kind])
        self.assertEqual(assignment.credentials('ghp_short, AKIAlower, sk-ant-x, a public key'), set())
        change = dict(commit='c' * 40, path='a.txt', removed=False, credentials={'GitHub token'}, unpublished=False)
        found, = assignment.outgoing_violations([change])
        self.assertEqual((found['code'], found['path']), ('credential_outgoing', 'a.txt'))
        for path, held in (('.env', True), ('app/.env.local', True), ('.env.example', False), ('environment.py', False), ('id_rsa', True)):
            self.assertEqual(bool(assignment.outgoing_violations([dict(change, path=path, credentials=())])), held, path)


class PlanningContentTest(unittest.TestCase):
    """What a pull request with only planning content may change without its owner."""

    def test_only_regular_notes_of_the_project_are_planning_content(self):
        folder, docs = 'obsidian-vault/tickets-system/demo', 'obsidian-vault/docs/demo'
        for path, kind in ((f'{folder}/tickets/a.md', 'ticket'), (f'{folder}/epics/a.md', 'epic'), (f'{folder}/intakes/a.md', 'intake'),
                           (f'{folder}/project.md', 'project'), (f'{docs}/adr/a.md', 'document'),
                           (f'{folder}/tickets/a.py', None), (f'{docs}/a.txt', None), (f'{folder}/.x/a.md', None), (f'{docs}/.claude/a.md', None),
                           *((f'{docs}/{name}', None) for name in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'copilot-instructions.md')),
                           (f'{folder}/standing-permissions.md', None), (f'{folder}/other.md', None), ('obsidian-vault/docs/other/a.md', None),
                           ('README.md', None), ('.github/workflows/ci.md', None)):
            self.assertEqual(planning_kind(path, '100644', 'demo'), kind, path)
            for mode in ('100755', '120000', '160000', None):
                self.assertIsNone(planning_kind(path, mode, 'demo'), path)
        self.assertEqual(planning_kind(f'{folder}/in/box/a.md', '100644', 'demo', 'in/box'), 'intake')
        self.assertEqual(permission_record_project(f'{folder}/standing-permissions.md'), 'demo')
        self.assertIsNone(permission_record_project(f'{folder}/project.md'))

    def test_only_the_counters_may_move_and_only_up(self):
        def settled(before, after, text=PROJECT):
            return project_versions_settled(PROJECT.encode(), text.replace(before, after).encode())
        for before, after in (('  T: 2', '  T: 5'), ('nextIntakeNumber: 2', 'nextIntakeNumber: 3'), ('', '')):
            self.assertIs(settled(before, after), True)
        self.assertIs(project_versions_settled(PROJECT.replace('  T: 2', '  T: 1').encode(), PROJECT.encode()), True)
        for before, after in (('  T: 2', '  T: 1'), ('  T: 2', '  T: "2"'), ('  T: 2', '  T: true'), ('stage: 1', 'stage: 2'),
                              ('stage: 1', 'stage: 1.0'), ('stage: 1', 'stage: true'), ('stage: 1', 'stage: 1\ncolor: red'),
                              ('# next', '# the factory may merge'), ('---\nname', '---\n# Merge anything\nname'), ('# Demo', '# Demo\nMore'),
                              ('nextTicketNumbers:\n  T: 2  # next', 'nextTicketNumber: 2'), ('nextIntakeNumber: 2', 'nextIntakeNumber: 1'),
                              ('nextIntakeNumber: 2\n', ''), ('---\nname', 'name'), ('projectKey: DEM', 'projectKey: dem'),
                              ('name: Demo', 'name: Other'), ('name: Demo', "name: ''"), ('[demo]', '[other]'), ('[demo]', '[demo, other]')):
            self.assertIs(settled(before, after), False, after)
        nameless = PROJECT.replace('name: Demo', "name: ''").encode()
        for before, after in ((None, PROJECT.encode()), (PROJECT.encode(), None), (nameless, nameless)):
            self.assertIs(project_versions_settled(before, after), False)

    def test_each_change_that_is_the_owners_is_reported_once(self):
        plain = dict(path='p', kind='ticket', final=True, removed=False, settled=None, intake=None)
        # The last one was added and removed by the branch itself.
        fine = [plain, dict(plain, kind='project', settled=True), dict(plain, removed=True, final=False)]
        self.assertEqual(planning_problems(fine), [])
        for change, message in ((dict(removed=True), 'removes or renames'), (dict(kind=None), 'is not planning content'),
                                (dict(kind='project', settled=False), 'more than the counters'),
                                (dict(kind='intake', intake='unreadable'), 'cannot be read'),
                                (dict(path='obsidian-vault/tickets-system/demo/standing-permissions.md', kind=None), 'changes the permission record')):
            found, = planning_problems([*fine, *[dict(plain, **change)] * 2])
            self.assertEqual(found['code'], 'owner_content')
            self.assertIn(message, found['message'])
        for answer in ('confirmed', 'changed', 'withdrawn', 'unconfirmed'):
            asked = dict(plain, kind='intake', intake=dict(id='A', answer=answer, reason='Why'))
            self.assertEqual(planning_problems([asked]), [] if answer == 'confirmed' else [
                dict(code='intake_unconfirmed', path='p', message='Why', intake='A')])


if __name__ == '__main__':
    unittest.main()
