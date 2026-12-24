"""Pushing a ticket's branch, opening its pull request and merging it, as far as the owner's permissions go (ADR-045)."""
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.github import NAME
from support.handoff import digest
from support.permissions import CHECK
from support.publishing import PublishingFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import publish
from factorylib.core import Failure

ALL = ('push', 'pull-request', 'merge')


class PublishTest(PublishingFixture):
    def test_a_granted_ticket_is_pushed_opened_and_merged_once(self):
        self.deliver()
        self.grant(*ALL, tickets=[self.ticket])
        pull = self.open_pull_request()
        self.assertEqual(self.remote('rev-parse', 'delivery'), self.reviews.head)
        opened, = self.github()['pulls']
        self.assertEqual((opened['title'], opened['base']), ('DEM-T-001: Show run summary', 'main'))
        checked = self.publish('merge', '--check')
        self.assertEqual((checked['answer'], checked['problems']), ('allowed', []))
        self.assertEqual(self.gh_calls('PUT'), [])  # --check only decides.
        merged = self.publish('merge')
        self.assertEqual((merged['state'], merged['pull_request']['number'], merged['method']), ('merged', pull['number'], 'squash'))
        self.assertEqual(self.remote('show', 'main:summary'), 'Show all run counts, including zero')
        self.assertEqual(self.publish('merge')['state'], 'merged')  # A repeat reports it and asks for nothing.
        request, = self.gh_calls('PUT')
        self.assertIn(f'sha={self.reviews.head}', request)

    # Push

    def commit(self, name, text, message='Change'):
        path = self.worktree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git('add', '-f', name, cwd=self.worktree)
        self.git('commit', '-qm', message, cwd=self.worktree)

    def head(self):
        return self.git('rev-parse', 'HEAD', cwd=self.worktree).stdout.decode().strip()

    def reset(self, commit):
        self.git('reset', '-q', '--hard', commit, cwd=self.worktree)

    def test_without_the_permission_nothing_leaves_and_the_answer_says_who_can(self):
        self.begin()
        self.assertEqual(self.publish('push', '--check')['answer'], 'ask')
        with self.as_owner():
            report = self.refused('publish', 'push', str(self.record))
        self.assertEqual(report['violations'][0]['code'], 'permission_required')
        self.assertIn('permission', report['data']['next'])
        self.assertEqual(self.remote('branch', '--list', 'delivery'), '')

    def test_the_ticket_owner_pushes_and_the_coordinator_only_after_it(self):
        self.begin()
        self.grant('push', tickets=[self.ticket])
        with self.as_owner():
            self.assertEqual(self.publish('push')['state'], 'pushed')
            self.assertEqual(self.publish('push')['state'], 'pushed')
        self.withdraw('push', ticket=self.ticket)
        self.commit('summary', 'Another count\n')
        with self.as_owner():
            self.publish('push', status=1, violation='permission_required')
        self.assertNotEqual(self.remote('rev-parse', 'delivery'), self.head())

    def test_no_outgoing_commit_carries_what_must_not_leave(self):
        self.begin()
        self.grant('push', tickets=[self.ticket])
        start, token = self.head(), 'ghp_' + 'a1B2' * 9
        cases = (('.sdlc/orchestrations/run/notes.md', 'x\n', 'run_evidence_outgoing'), ('config.txt', f'key={token}\n', 'credential_outgoing'),
                 ('.env', 'A=1\n', 'credential_outgoing'), ('.github/workflows/ci.yml', 'on: push\n', 'workflow_files'),
                 ('obsidian-vault/tickets-system/demo/standing-permissions.md', '---\npermissions: [merge]\n---\n', 'permission_record_outgoing'))
        for name, text, code in cases:
            with self.subTest(name=name):
                self.commit(name, text)
                # What a later commit removes is still in the history that a push publishes.
                self.git('rm', '-q', name, cwd=self.worktree)
                self.git('commit', '-qm', 'Remove it', cwd=self.worktree)
                report = self.refused('publish', 'push', str(self.record))
                self.assertEqual([item['code'] for item in report['violations']], [code])
                self.assertNotIn(token, str(report))
                self.assertEqual(self.remote('branch', '--list', 'delivery'), '')
                if code == 'workflow_files':
                    self.assertIn(str(self.worktree), report['violations'][0]['message'])
                    self.assertIn('delivery', report['violations'][0]['message'])
                self.reset(start)
        self.commit('.env.example', 'A=\n')
        self.assertEqual(self.publish('push', '--check')['answer'], 'allowed')

    def test_what_the_base_brings_in_is_not_the_branchs_own(self):
        self.begin()
        self.grant('push', tickets=[self.ticket])
        start = self.head()
        self.git('checkout', '-qB', 'upstream', 'origin/main', cwd=self.worktree)
        self.commit('.github/workflows/ci.yml', 'on: push\n')
        self.git('push', '-q', 'origin', 'upstream:main', cwd=self.worktree)
        self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        self.reset(start)
        self.git('merge', '-q', '--no-edit', 'upstream', cwd=self.worktree)
        self.assertEqual(self.problems('push'), [])
        self.assertEqual(self.publish('push', '--check')['answer'], 'allowed')

    def test_a_push_never_overwrites_or_leaves_the_dispatched_branch(self):
        self.begin()
        self.grant('push', tickets=[self.ticket])
        start = self.head()
        self.commit('other', 'someone else\n')
        self.git('push', '-q', 'origin', 'delivery', cwd=self.worktree)
        self.reset(start)
        self.commit('mine', 'x\n')
        self.assertEqual(self.problems('push'), ['not_fast_forward'])
        self.git('checkout', '-qb', 'elsewhere', cwd=self.worktree)
        self.publish('push', '--check', status=1, violation='publication_branch')

    # Merge

    def ready(self):
        self.deliver()
        self.grant(*ALL, tickets=[self.ticket])
        self.open_pull_request()
        self.assertEqual(self.problems(), [])

    def test_github_state_holds_a_merge(self):
        self.ready()
        green = self.github()
        run = dict(name='test')
        for change, codes in (
                (dict(checks={}), ['check_missing']),
                (dict(checks={'*': [dict(run, conclusion='failure')]}), ['check_not_green']),
                (dict(checks={'*': [dict(run, conclusion='skipped')]}), ['check_not_green']),
                (dict(checks={'*': [run, dict(name='lint', conclusion='failure')]}), ['check_not_green']),
                (dict(checks={'*': [run, dict(run, conclusion='failure')]}), ['check_not_green']),
                (dict(statuses=[dict(context='legacy', state='failure')]), ['check_not_green']),
                (dict(runs={'*': [dict(name='CI'), dict(name='Deploy', conclusion='failure')]}), ['check_not_green']),
                (dict(checks={'*': [dict(run, status='in_progress', conclusion=None)]}), ['unfinished']),
                (dict(runs={'*': [dict(name='CI', status='queued', conclusion=None)]}), ['unfinished']),
                (dict(checks={'*': [dict(run, app=dict(slug='other'), check_suite=dict(id=9))]}), ['check_missing'])):
            with self.subTest(change=change):
                self.set_github(**change)
                self.assertEqual(self.problems(), codes)
                if codes == ['unfinished']:
                    self.assertIn('Run this command again', self.publish('merge', '--check')['next'])
                self.save_github(green)
        for change, code in ((dict(draft=True), 'draft'), (dict(mergeable='blocked'), 'not_mergeable'), (dict(mergeable='unstable'), 'not_mergeable'),
                             (dict(mergeable='behind'), 'not_mergeable'), (dict(mergeable='unknown'), 'unfinished'),
                             (dict(reviews=[dict(user=dict(login='sam'), state='CHANGES_REQUESTED')]), 'changes_requested')):
            with self.subTest(change=change):
                self.set_pull(1, **change)
                self.assertEqual(self.problems(), [code])
                report = self.refused('publish', 'merge', str(self.record))
                self.assertEqual(report['violations'][0]['code'], code)
                self.save_github(green)
        self.assertEqual(self.gh_calls('PUT'), [])  # A blocked pull request is never even asked for.
        self.set_github(checks={'*': [run, dict(name='docs', conclusion='skipped')]})
        self.set_pull(1, mergeable='has_hooks', reviews=[dict(user=dict(login='sam'), state=state)
                                                        for state in ('CHANGES_REQUESTED', 'DISMISSED')])
        checked = self.publish('merge', '--check')
        self.assertEqual((checked['answer'], checked['skipped']), ('allowed', ['CI/docs']))
        self.set_github(down=True)
        self.publish('merge', '--check', status=1)

    def test_a_merge_that_github_refuses_or_loses_is_never_called_done(self):
        self.ready()
        for outcome, code in (('refuse', 'merge_refused'), ('lost', 'merge_uncertain'), ('error', 'merge_uncertain')):
            self.set_github(merge=outcome)
            self.publish('merge', status=1, violation=code)
        self.assertFalse(self.github()['pulls'][0].get('merged_at'))
        self.set_github(merge='unanswered')  # The answer was lost, and GitHub shows that it merged.
        self.assertEqual(self.publish('merge')['state'], 'merged')

    def during(self, request, *command):
        """Have a factory command run while GitHub answers this request."""
        self.set_github(during=dict(request=request, run=[str(FACTORY), '--root', str(self.root), *map(str, command)]))

    def test_what_changes_while_a_merge_runs_counts(self):
        self.ready()
        withdraw = ('permission', 'withdraw', 'demo', 'merge', '--ticket', self.ticket, '--reason', 'Not yet')
        self.during('repo view', *withdraw)
        self.publish('merge', status=1, violation='permission_required')
        request = self.request(*ALL, tickets=[self.ticket], checks=[CHECK, 'CI/lint'])
        self.reply(request['form'])
        self.apply(request)
        self.set_github(checks={'*': [dict(name='test'), dict(name='lint')]})
        fewer = self.request(*ALL, tickets=[self.ticket])
        self.reply(fewer['form'])
        self.during('repo view', 'permission', 'apply', 'demo', '--request', fewer['request'])
        self.publish('merge', status=1, violation='permission_stale')
        self.assertEqual(self.gh_calls('PUT'), [])
        self.publish('merge')
        self.assertEqual(len(self.gh_calls('PUT')), 1)

    def test_a_pull_request_moved_while_a_merge_runs_is_not_merged(self):
        self.ready()
        move = 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["pulls"][0][sys.argv[2]]=sys.argv[3];json.dump(s,open(p,"w"))'
        for field, value in (('base', 'staging'), ('head_repository', 'fork/app')):
            self.set_github(during=dict(request='repo view', run=[sys.executable, '-c', move, str(self.hub / 'github.json'), field, value]))
            self.publish('merge', status=1, violation='merge_refused')
            state = self.github()
            state['pulls'][0].update(base='main')
            state['pulls'][0].pop('head_repository', None)
            self.save_github(state)
        self.assertEqual(self.gh_calls('PUT'), [])

    def test_a_withdrawal_stops_a_push_and_a_pull_request_under_way(self):
        self.deliver()
        self.grant(*ALL, tickets=[self.ticket])
        self.during('repos/', 'permission', 'withdraw', 'demo', 'push', '--ticket', self.ticket, '--reason', 'Not yet')
        self.publish('push', status=1, violation='permission_required')
        self.assertEqual(self.remote('branch', '--list', 'delivery'), '')
        self.grant('push', tickets=[self.ticket])
        self.publish('push')
        self.during('pulls?', 'permission', 'withdraw', 'demo', 'pull-request', '--ticket', self.ticket, '--reason', 'Not yet')
        self.publish('pull-request', '--title', 'Show it', '--body', self.body, status=1, violation='permission_required')
        self.assertEqual(self.github()['pulls'], [])

    def test_two_different_checks_never_have_one_name(self):
        def names(workflow, job, **state):
            self.set_github(runs={'*': [dict(name=workflow)]}, checks={'*': [dict(name=job)]}, **state)
            checks, _ = runtime.commit_checks(self.worktree, dict(host='github.com', name='acme/app'), 'a' * 40)
            return [check['name'] for check in checks]
        self.begin()
        self.assertEqual(names('CI', 'test'), ['CI/test'])
        self.assertEqual((names('CI/CD', 'test'), names('CI', 'CD/test')), (['CI%2FCD/test'], ['CI/CD/test']))
        self.assertEqual(names('status:', 'x', statuses=[dict(context='x', state='success')]), ['status%3A/x', 'status:/x'])

    def test_a_merge_needs_this_delivery_accepted_and_not_another_of_the_ticket(self):
        self.ready()
        case = publish._case(self.record)
        self.assertEqual(publish._accepted(case), [])
        case.opened = dict(case.opened, record=str(self.record.parent.parent / 'other/delivery.json'))
        found, = publish._accepted(case)
        self.assertIn('accepted another delivery', found['message'])

    def test_text_added_while_the_list_of_decisions_is_updated_stays(self):
        self.ready()
        stale = '<!-- factory: decisions -->\n- Old\n<!-- /factory: decisions -->\n'
        self.set_pull(1, body=stale)
        write = 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["pulls"][0]["body"]+=sys.argv[2];json.dump(s,open(p,"w"))'
        self.set_github(during=dict(request='check-runs', run=[sys.executable, '-c', write, str(self.hub / 'github.json'), 'The owner adds this.']))
        self.publish('pull-request')
        self.assertEqual(self.github()['pulls'][0]['body'].strip(), 'The owner adds this.')
        change = 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["pulls"][0][sys.argv[2]]=sys.argv[3];json.dump(s,open(p,"w"))'
        for field, value in (('base', 'staging'), ('state', 'closed')):
            self.set_pull(1, body=stale, base='main', state='open')
            self.set_github(during=dict(request='check-runs', run=[sys.executable, '-c', change, str(self.hub / 'github.json'), field, value]))
            self.publish('pull-request', status=1, violation='pull_request_conflict')
            self.assertEqual(self.github()['pulls'][0]['body'], stale)
        self.set_pull(1, body=stale, base='main', state='open')
        remote, other = str(self.hub / f'remotes/{NAME}.git'), self.git('rev-parse', self.reviews.base, cwd=self.worktree).stdout.decode().strip()
        self.set_github(during=dict(request='check-runs', run=['git', '-C', remote, 'update-ref', 'refs/heads/delivery', other]))
        self.publish('pull-request', status=1, violation='pull_request_conflict')
        self.assertEqual(self.github()['pulls'][0]['body'], stale)
        self.remote('update-ref', 'refs/heads/delivery', self.reviews.head)
        self.set_pull(1, body='<!-- factory: decisions -->\n- Old\nThe owner adds this.', base='main', state='open')
        self.assertEqual(self.problems('pull-request'), ['pull_request_text'])
        self.publish('pull-request', status=1, violation='pull_request_text')
        self.assertIn('The owner adds this.', self.github()['pulls'][0]['body'])

    def test_only_the_reviewed_change_and_the_tickets_own_note_are_merged(self):
        self.ready()
        reviewed = self.head()
        note = self.note.relative_to(self.root)

        def held(*codes):
            self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
            self.assertEqual(self.problems(), sorted(codes))
            self.reset(reviewed)
        self.commit('extra', 'nobody saw this\n')
        held('not_reviewed')
        self.commit('summary', 'Another count\n')
        held('not_reviewed')
        self.git('rm', '-q', 'summary', cwd=self.worktree)
        self.git('commit', '-qm', 'Drop it', cwd=self.worktree)
        held('not_reviewed')
        (self.worktree / 'summary').chmod(0o755)
        self.git('commit', '-qam', 'Mode', cwd=self.worktree)
        held('not_reviewed')
        self.commit('.github/workflows/ci.yml', 'on: push\n')
        held('not_reviewed', 'workflow_files')
        # The note as its start or its closure left it, and nothing else of it.
        done = self.note.read_text()
        self.commit(note, done)
        held()
        started = re.sub(r'verificationReportSha256: .*\n', '', done)
        self.commit(note, started.replace('status: Done', 'status: In Progress'))
        held()
        self.commit(note, started.replace('status: Done', 'status: Ready').replace('count is zero', 'count is hidden'))
        held('not_reviewed')
        self.commit(note, '---\nstatus: [\n---\n')
        held('not_reviewed')
        self.commit(note, done + '\nOne more line.\n')
        held('not_reviewed')
        project = 'obsidian-vault/tickets-system/demo/project.md'
        before = (self.worktree / project).read_text()
        self.commit(project, before.replace('nextIntakeNumber: ', 'nextIntakeNumber: 9'))
        held()
        self.commit(project, before + '\nMore authority.\n')
        held('not_reviewed')
        self.commit(self.intake.relative_to(self.root), self.intake.read_text() + '\nMore scope.\n')
        held('not_reviewed', 'owner_content')
        # A Confirmed intake is one in any folder.
        self.commit('obsidian-vault/tickets-system/demo/tickets/more.md', self.intake.read_text())
        held('not_reviewed', 'owner_content')

    def test_what_the_commits_below_the_baseline_did_to_a_reviewed_path_was_not_reviewed(self):
        self.ready()
        self.remote('update-ref', 'refs/heads/main', self.git('rev-parse', self.reviews.base + '~1', cwd=self.worktree).stdout.decode().strip())
        self.assertEqual(self.problems(), ['not_reviewed'])

    def test_a_merge_needs_the_text_the_ticket_was_built_from_to_be_the_one_in_force(self):
        self.ready()
        original = self.intake.read_text()
        self.intake.write_text(original + '\nA later safeguard.\n')
        self.assertEqual(self.problems(), [])  # An edit nobody confirmed changes nothing of what the owner wants.
        self.confirm()
        self.assertEqual(self.problems(), ['intake_changed'])
        self.intake.write_text(original)
        self.confirm()
        self.assertEqual(self.problems(), [])
        self.withdraw_intake()
        found = self.publish('merge', '--check')
        self.assertEqual([item['code'] for item in found['problems']], ['intake_changed'])
        self.assertIn('The owner merges it', found['next'])

    def test_a_confirmation_taken_back_while_a_merge_runs_counts(self):
        self.ready()
        fence = publish._fence

        def meanwhile(*args):
            self.withdraw_intake()
            return fence(*args)
        with patch.object(publish, '_fence', meanwhile), self.assertRaises(Failure) as caught:
            publish.merge(SimpleNamespace(root=self.root, target=str(self.record), check=False))
        self.assertEqual(caught.exception.code, 'intake_changed')
        self.assertEqual(self.gh_calls('PUT'), [])

    def test_a_branch_may_carry_the_intake_it_is_built_from_and_no_other_text(self):
        self.ready()
        reviewed, note = self.head(), self.intake.relative_to(self.root)
        original = self.intake.read_text()

        def held(*codes):
            self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
            self.assertEqual(self.problems(), sorted(codes))
        self.commit(note, original.replace('planning chat 17', 'planning chat 18'))
        held()
        start = self.remote('rev-parse', 'main')
        self.git('checkout', '-qb', 'edit', 'origin/main', cwd=self.worktree)
        self.commit(note, original.replace('Sam and Jo', 'Sam'))
        self.git('push', '-q', 'origin', 'edit:main', cwd=self.worktree)  # The base changed the note too, so GitHub would join both.
        self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        held('not_reviewed', 'owner_content')
        self.remote('update-ref', 'refs/heads/main', start)
        held()
        self.reset(reviewed)
        self.commit(note, original.replace('Local summary', 'Local summary and receipts'))
        held('not_reviewed', 'owner_content')

    def test_a_carried_intake_replaces_its_own_earlier_text_and_never_another_intake(self):
        self.ready()
        reviewed, note = self.head(), self.intake.relative_to(self.root)
        original, start = self.intake.read_text(), self.remote('rev-parse', 'main')
        for identifier, codes in (('DEM-R-001', []), ('DEM-R-009', ['owner_content'])):
            with self.subTest(identifier=identifier):
                self.git('checkout', '-q', '-B', 'edit', start, cwd=self.worktree)
                self.commit(note, original.replace('DEM-R-001', identifier).replace('Local summary', 'An earlier scope'))
                self.git('push', '-qf', 'origin', 'edit:main', cwd=self.worktree)
                self.git('checkout', '-q', 'delivery', cwd=self.worktree)
                self.git('merge', '-q', '--no-edit', '-X', 'theirs', 'edit', cwd=self.worktree)
                self.commit(note, original)
                self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
                self.assertEqual([code for code in self.problems() if code == 'owner_content'], codes)
                self.reset(reviewed)

    def test_a_base_that_moves_under_a_carried_intake_stops_the_merge(self):
        self.ready()
        self.commit(self.intake.relative_to(self.root), self.intake.read_text().replace('planning chat 17', 'planning chat 18'))
        self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
        remote = str(self.hub / f'remotes/{NAME}.git')
        other = self.remote('-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit-tree', 'main^{tree}', '-p', 'main', '-m', 'Other')
        self.set_github(during=dict(request='repo view', run=['git', '-C', remote, 'update-ref', 'refs/heads/main', other]))
        self.publish('merge', status=1, violation='base_moved')
        self.assertEqual(self.gh_calls('PUT'), [])

    def test_a_base_that_already_holds_the_carried_text_may_not_move_either(self):
        self.ready()
        note, original = self.intake.relative_to(self.root), self.intake.read_text()
        carried = original.replace('planning chat 17', 'planning chat 18')
        self.commit(note, carried)
        self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
        self.git('checkout', '-qb', 'edit', 'origin/main', cwd=self.worktree)
        self.commit(note, carried)  # The same change, so the two tips agree for now.
        self.git('push', '-q', 'origin', 'edit:main', cwd=self.worktree)
        self.commit(note, original.replace('Private local sandbox', 'Production'))
        later = self.head()
        self.git('push', '-q', 'origin', 'edit', cwd=self.worktree)
        self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        self.assertEqual(self.problems(), [])
        remote = str(self.hub / f'remotes/{NAME}.git')
        self.set_github(during=dict(request='repo view', run=['git', '-C', remote, 'update-ref', 'refs/heads/main', later]))
        self.publish('merge', status=1, violation='base_moved')
        self.assertEqual(self.gh_calls('PUT'), [])

    def test_a_delivery_from_before_the_pins_is_judged_by_the_text_its_dispatch_names(self):
        self.ready()
        case, original = publish._case(self.record), self.intake.read_text()
        case.dispatches[0][2]['intake'] = dict(id='DEM-R-001', sha256=digest(self.intake))
        ledger = self.root / '.git/software-factory/v1/intakes/demo'

        def codes():
            with patch.object(publish, 'read_brief', return_value=({}, '')):
                return [item['code'] for item in publish._intake(case)]
        self.assertEqual(codes(), [])  # The owner confirmed this text.
        self.intake.write_text(original.replace('Sam and Jo', 'Sam'))
        self.git('commit', '-qam', 'A link')
        self.assertEqual(codes(), [])  # The version it started from is in Git, and says the same.
        self.withdraw_intake()
        self.assertEqual(codes(), ['intake_changed'])
        for event in ledger.glob('event-*'):
            event.unlink()
        self.assertEqual(codes(), [])  # Nobody asked here: the planning base holds that text.
        self.git('checkout', '-qb', 'edit', 'origin/main', cwd=self.worktree)
        self.commit(self.intake.relative_to(self.root), original + '\nThe owner changed it.\n')
        self.git('push', '-q', 'origin', 'edit:main', cwd=self.worktree)
        self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        self.assertEqual(codes(), ['intake_not_on_base'])
        for named in (dict(id='DEM-R-001', sha256='0' * 64), dict(id='DEM-R-002', sha256='0' * 64), None):
            case.dispatches[0][2]['intake'] = named
            self.assertEqual(codes(), ['intake_unknown'])
        with patch.object(publish, 'read_brief', return_value=(dict(intake=dict(id='DEM-R-001', state='pending')), '')):
            self.assertEqual([item['code'] for item in publish._intake(case)], ['intake_pending'])

    def test_a_merge_needs_an_accepted_delivery_and_its_pull_request(self):
        self.begin()
        self.grant(*ALL, tickets=[self.ticket])
        found = self.problems()
        self.assertIn('no_pull_request', found)
        self.assertIn('journal_conflict', found)  # Nothing is accepted, so there is nothing reviewed to compare.

    def test_dependencies_are_merged_with_what_was_reviewed(self):
        self.ready()
        case = publish._case(self.record)
        where = publish._destination(case)

        def held(ticket=self.ticket):
            return [item['code'] for item in publish._dependency(case, where, ticket)]
        self.assertEqual(held(), ['dependency_unmerged'])
        self.publish('merge')
        self.assertEqual(held(), [])
        self.withdraw_intake()
        self.assertEqual(held(), [])  # What was merged stays what was reviewed.
        self.commit('summary', 'Not what was reviewed\n')
        self.set_pull(1, merged_head=self.head())
        self.assertEqual(held(), ['dependency_differs'])
        case.dispatches[0][2]['dependencies'] = ['DEM-T-404']
        problem, = publish._dependencies(case, where)
        self.assertIn('The dependency DEM-T-404 is not proven merged', problem['message'])
        del case.dispatches[0][2]['dependencies']
        self.assertEqual([item['code'] for item in publish._dependencies(case, where)], ['dependencies_unknown'])


class CommitBaseTest(PublishingFixture):
    base_ref = 'HEAD'

    def test_a_dispatch_whose_base_names_no_branch_can_be_pushed_only(self):
        self.begin()
        self.publish('push', status=1, violation='permission_required')
        self.grant(*ALL, tickets=[self.ticket])
        self.assertEqual(self.publish('push')['state'], 'pushed')
        self.assertEqual(self.remote('rev-parse', 'delivery'), self.reviews.head)
        for action in ('pull-request', 'merge'):
            self.publish(action, '--check', status=1, violation='publication_base')


class ReviewedIntakeTest(PublishingFixture):
    def test_the_final_review_binds_the_confirmed_text_the_ticket_is_pinned_to(self):
        self.begin()
        f, original = self.reviews, self.intake.read_text()
        f.retain_inputs()
        text = f.final[0]['requirements'].pop()
        self.assertIn('Local summary', (f.delivery / text['path']).read_text())
        f.review('final', mode='light', number=2, violation='intake_not_reviewed')
        f.final[0]['requirements'].append(f.retain('intake.md', original))
        f.review('final', mode='light', number=3, violation='intake_not_reviewed')
        f.final[0]['requirements'].append(text)
        self.assertTrue(f.review('final', mode='light', number=4))


if __name__ == '__main__':
    unittest.main()
