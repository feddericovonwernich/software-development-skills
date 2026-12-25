"""Pushing a ticket's branch, opening its pull request and merging it, as far as the owner's permissions go (ADR-045)."""
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch

from support.cli import FACTORY
from support.github import NAME
from support.handoff import digest
from support.permissions import CHECK
from support.publishing import PublishingFixture
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import publish
from factorylib.core import Failure

ALL = ('push', 'pull-request', 'merge')


class PublishTest(PublishingFixture):
    def test_an_accepted_and_granted_ticket_is_pushed_opened_and_merged_once(self):
        self.begin()
        self.grant(*ALL, tickets=[self.ticket])
        found = self.problems()
        self.assertIn('no_pull_request', found)
        self.assertIn('journal_conflict', found)  # Nothing is accepted, so there is nothing reviewed to compare.
        self.close()
        pull = self.open_pull_request()
        self.assertEqual(self.remote('rev-parse', 'delivery'), self.reviews.head)
        opened, = self.github()['pulls']
        self.assertEqual((opened['title'], opened['base']), ('DEM-T-001: Show run summary', 'main'))
        repeated = self.publish('pull-request')
        self.assertEqual(repeated['checks'], {'CI/test': 'success'})
        self.assertEqual(repeated['pull_request'], pull)
        self.assertEqual(self.gh_calls('PATCH'), [])
        case = publish._case(self.record)
        self.assertEqual(publish._accepted(case), [])
        case.opened = dict(case.opened, record=str(self.record.parent.parent / 'other/delivery.json'))
        other, = publish._accepted(case)
        self.assertIn('accepted another delivery', other['message'])
        checked = self.publish('merge', '--check')
        self.assertEqual((checked['answer'], checked['problems']), ('allowed', []))
        self.assertEqual(self.gh_calls('PUT'), [])  # --check only decides.
        merged = self.publish('merge')
        self.assertEqual((merged['state'], merged['pull_request']['number'], merged['method']), ('merged', pull['number'], 'squash'))
        self.assertEqual(self.remote('show', 'main:summary'), 'Show all run counts, including zero')
        self.assertEqual(self.publish('merge')['state'], 'merged')  # A repeat reports it and asks for nothing.
        self.assertTrue(self.publish('pull-request')['pull_request']['merged'])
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

    def test_the_ticket_owner_pushes_with_the_permission_and_the_coordinator_only_after_it(self):
        self.begin()
        self.assertEqual(self.publish('push', '--check')['answer'], 'ask')
        with self.as_owner():
            report = self.refused('publish', 'push', str(self.record))
        self.assertEqual(report['violations'][0]['code'], 'permission_required')
        self.assertIn('permission', report['data']['next'])
        self.assertEqual(self.remote('branch', '--list', 'delivery'), '')
        self.grant('push', tickets=[self.ticket])
        with self.as_owner():
            checkpoint = self.cli('git', 'checkpoint-check', '--milestone', 'implementation')
            self.assertEqual(checkpoint['permission']['answer'], 'ask')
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
        # What the base brings in is not the branch's own.
        self.reset(start)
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

    def test_github_state_holds_a_merge_and_only_its_proof_makes_it_done(self):
        self.ready()
        green, run = self.github(), dict(name='test')
        # Every kind of fact that GitHub keeps, at once. Which state of each holds a merge is the publication decision's own test.
        self.set_github(checks={'*': [run, dict(name='lint', conclusion='failure')]}, statuses=[dict(context='legacy', state='failure')],
                        runs={'*': [dict(name='CI'), dict(name='Deploy', conclusion='failure')]})
        self.set_pull(1, draft=True, mergeable='blocked', reviews=[dict(user=dict(login='sam'), state='CHANGES_REQUESTED')])
        held = self.refused('publish', 'merge', str(self.record))['violations']
        self.assertEqual([item['code'] for item in held], ['draft', 'changes_requested', 'not_mergeable', *['check_not_green'] * 3])
        for item, name in zip(held[1:], ('sam', 'blocked', 'CI/lint', 'status:/legacy', 'Deploy')):
            self.assertIn(name, item['message'])
        self.save_github(green)
        self.set_github(checks={'*': [dict(run, app=dict(slug='other'), check_suite=dict(id=9))]})
        self.assertEqual(self.problems(), ['check_missing'])
        self.set_github(checks={'*': [dict(run, status='in_progress', conclusion=None)]},
                        runs={'*': [dict(name='CI', status='queued', conclusion=None)]})
        self.set_pull(1, mergeable='unknown')
        found = self.publish('merge', '--check')
        self.assertEqual([item['code'] for item in found['problems']], ['unfinished'] * 3)
        self.assertIn('Run this command again', found['next'])
        self.save_github(green)
        self.set_github(checks={'*': [run, dict(name='docs', conclusion='skipped')]})
        self.set_pull(1, mergeable='has_hooks', reviews=[dict(user=dict(login='sam'), state=state)
                                                        for state in ('CHANGES_REQUESTED', 'DISMISSED')])
        checked = self.publish('merge', '--check')
        self.assertEqual((checked['answer'], checked['skipped']), ('allowed', ['CI/docs']))
        self.set_github(down=True)
        self.publish('merge', '--check', status=1)
        self.assertEqual(self.gh_calls('PUT'), [])  # A blocked pull request is never even asked for.
        self.save_github(green)
        for outcome, code in (('refuse', 'merge_refused'), ('lost', 'merge_uncertain'), ('error', 'merge_uncertain')):
            self.set_github(merge=outcome)
            self.publish('merge', status=1, violation=code)
        self.assertFalse(self.github()['pulls'][0].get('merged_at'))
        before = self.github()
        # Another head was merged between the final check and GitHub refusing our request.
        move = ('import json,sys; p=sys.argv[1]; s=json.load(open(p)); '
                's["pulls"][0].update(merged_at="2026-12-23T00:00:00Z", state="closed", merged_head=sys.argv[2]); '
                'json.dump(s,open(p,"w"))')
        self.set_github(merge='refuse', during=dict(request='PUT', run=[
            sys.executable, '-c', move, str(self.hub / 'github.json'), self.reviews.base]))
        self.publish('merge', status=1, violation='merge_differs')
        self.save_github(before)
        self.set_github(merge='unanswered')  # The answer was lost, and GitHub shows that it merged.
        self.assertEqual(self.publish('merge')['state'], 'merged')

    def during(self, request, *command):
        """Have a factory command run while GitHub answers this request."""
        self.meanwhile(request, str(FACTORY), '--root', str(self.root), *map(str, command))

    def meanwhile(self, request, *run):
        """Have a program run while GitHub answers this request."""
        self.set_github(during=dict(request=request, run=list(run)))

    def pull_changes(self, request, field, value):
        """Have somebody change the pull request while GitHub answers this request."""
        change = 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["pulls"][0][sys.argv[2]]=sys.argv[3];json.dump(s,open(p,"w"))'
        self.meanwhile(request, sys.executable, '-c', change, str(self.hub / 'github.json'), field, value)

    def moved(self, branch, commit):
        """A program that moves a branch on GitHub."""
        return 'git', '-C', str(self.hub / f'remotes/{NAME}.git'), 'update-ref', f'refs/heads/{branch}', commit

    def test_what_changes_while_a_merge_runs_counts(self):
        self.ready()
        opened = self.github()
        for field, value in (('base', 'staging'), ('head_repository', 'fork/app')):
            self.pull_changes('repo view', field, value)
            self.publish('merge', status=1, violation='merge_refused')
            self.save_github(opened)
        self.during('repo view', 'intake', 'withdraw', 'demo', 'DEM-R-001', '--reason', 'Not yet')
        self.publish('merge', status=1, violation='intake_changed')
        self.confirm()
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

    def test_two_different_checks_never_have_one_name(self):
        def names(workflow, job, **state):
            self.set_github(runs={'*': [dict(name=workflow)]}, checks={'*': [dict(name=job)]}, **state)
            checks, _ = runtime.commit_checks(self.worktree, dict(host='github.com', name='acme/app'), 'a' * 40)
            return [check['name'] for check in checks]
        self.begin()
        self.assertEqual(names('CI', 'test'), ['CI/test'])
        self.assertEqual((names('CI/CD', 'test'), names('CI', 'CD/test')), (['CI%2FCD/test'], ['CI/CD/test']))
        self.assertEqual(names('status:', 'x', statuses=[dict(context='x', state='success')]), ['status%3A/x', 'status:/x'])

    def test_what_changes_while_a_branch_or_its_pull_request_is_published_counts(self):
        self.deliver()
        self.grant(*ALL, tickets=[self.ticket])
        self.during('repos/', 'permission', 'withdraw', 'demo', 'push', '--ticket', self.ticket, '--reason', 'Not yet')
        self.publish('push', status=1, violation='permission_required')
        self.assertEqual(self.remote('branch', '--list', 'delivery'), '')
        self.grant('push', tickets=[self.ticket])
        request = SimpleNamespace(record=self.record, check=False, title='Show it', body=self.body)
        with patch.object(runtime, 'remote_tip', return_value=None):
            refuses(self, 'push_unconfirmed', publish.push, request)
        self.assertEqual(self.publish('push')['state'], 'pushed')
        self.during('pulls?', 'permission', 'withdraw', 'demo', 'pull-request', '--ticket', self.ticket, '--reason', 'Not yet')
        self.publish('pull-request', '--title', 'Show it', '--body', self.body, status=1, violation='permission_required')
        self.assertEqual(self.github()['pulls'], [])
        # The list of decisions in an open one is updated, and what others wrote around it stays.
        self.grant('pull-request', tickets=[self.ticket])
        self.publish('pull-request', status=2, violation='usage')
        blank = self.base / 'blank.md'
        blank.write_text(' \n')
        self.publish('pull-request', '--title', 'Show it', '--body', blank, status=1, violation='invalid_source')
        self.assertEqual(self.github()['pulls'], [])
        with patch.object(runtime, 'pulls_of', return_value=[]):
            refuses(self, 'pull_request_unconfirmed', publish.pull_request, request)
        self.open_pull_request()
        stale = '<!-- factory: decisions -->\n- Old\n<!-- /factory: decisions -->\n'
        self.set_pull(1, body=stale)
        self.pull_changes('check-runs', 'body', stale + 'The owner adds this.')
        self.publish('pull-request')
        self.assertEqual(self.github()['pulls'][0]['body'].strip(), 'The owner adds this.')
        for field, value in (('base', 'staging'), ('state', 'closed')):
            self.set_pull(1, body=stale, base='main', state='open')
            self.pull_changes('check-runs', field, value)
            self.publish('pull-request', status=1, violation='pull_request_conflict')
            self.assertEqual(self.github()['pulls'][0]['body'], stale)
        self.set_pull(1, body=stale, base='main', state='open')
        self.meanwhile('check-runs', *self.moved('delivery', self.reviews.base))
        self.publish('pull-request', status=1, violation='pull_request_conflict')
        self.assertEqual(self.github()['pulls'][0]['body'], stale)
        self.remote('update-ref', 'refs/heads/delivery', self.reviews.head)
        self.set_pull(1, body='<!-- factory: decisions -->\n- Old\nThe owner adds this.')
        self.assertEqual(self.problems('pull-request'), ['pull_request_text'])
        self.publish('pull-request', status=1, violation='pull_request_text')
        self.assertIn('The owner adds this.', self.github()['pulls'][0]['body'])

    def test_only_the_reviewed_change_and_the_tickets_own_note_are_merged(self):
        self.ready()
        reviewed, demo = self.head(), 'obsidian-vault/tickets-system/demo'
        manifest, = self.reviews.delivery.glob('closure-*.json')
        approved = manifest.read_bytes()
        manifest.write_bytes(approved + b' ')
        self.assertIn('candidate_unknown', self.problems())
        manifest.write_bytes(approved)
        note, project = str(self.note.relative_to(self.root)), f'{demo}/project.md'
        done, counted = self.note.read_text(), (self.worktree / project).read_text()
        started = re.sub(r'verificationReportSha256: .*\n', '', done)

        def held(*paths, others=()):
            """Exactly these paths of the branch were not reviewed; then the branch is as reviewed again."""
            self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
            found = self.publish('merge', '--check')['problems']
            self.assertEqual({item['path'] for item in found if item['code'] == 'not_reviewed'}, set(paths))
            self.assertEqual({item['code'] for item in found} - {'not_reviewed'}, set(others))
            self.reset(reviewed)
        # The note as its closure or its start left it, and the project's counters.
        self.commit(note, done)
        self.commit(project, counted.replace('nextIntakeNumber: ', 'nextIntakeNumber: 9'))
        held()
        self.commit('extra', 'nobody saw this\n')
        self.commit('summary', 'Another count\n')
        self.commit(note, started.replace('status: Done', 'status: In Progress'))
        held('extra', 'summary')
        permission = f'{demo}/standing-permissions.md'
        self.commit(permission, 'New permission\n')
        held(permission, others=['owner_content', 'permission_record_outgoing'])
        self.git('rm', '-q', 'summary', cwd=self.worktree)
        self.commit('.github/workflows/ci.yml', 'on: push\n')
        (self.worktree / note).chmod(0o755)
        self.commit(note, done)
        held('summary', '.github/workflows/ci.yml', note, others=['workflow_files'])
        (self.worktree / 'summary').chmod(0o755)
        self.git('commit', '-qam', 'Mode', cwd=self.worktree)
        self.commit(note, started.replace('status: Done', 'status: Ready').replace('count is zero', 'count is hidden'))
        self.commit(project, counted + '\nMore authority.\n')
        held('summary', note, project)
        intake = self.intake.relative_to(self.root).as_posix()
        self.commit(note, '---\nstatus: [\n---\n')
        self.commit(intake, self.intake.read_text() + '\nMore scope.\n')
        held(note, intake, others=['owner_content'])
        self.commit(note, done + '\nOne more line.\n')
        self.commit(f'{demo}/tickets/more.md', self.intake.read_text())  # A Confirmed intake is one in any folder.
        held(note, f'{demo}/tickets/more.md', others=['owner_content'])
        # What the commits below the baseline did to a reviewed path was not reviewed either.
        self.remote('update-ref', 'refs/heads/main', self.git('rev-parse', self.reviews.base + '~1', cwd=self.worktree).stdout.decode().strip())
        held('summary')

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
        # A delivery from before the pins is judged by the text its dispatch names.
        case = publish._case(self.record)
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
        found = self.publish('merge', '--check')
        self.assertEqual([item['code'] for item in found['problems']], ['intake_changed'])
        self.assertIn('The owner merges it', found['next'])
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

    def test_a_branch_may_carry_the_intake_it_is_built_from_and_no_other_text(self):
        self.ready()
        reviewed, note, start = self.head(), self.intake.relative_to(self.root), self.remote('rev-parse', 'main')
        original = self.intake.read_text()
        carried = original.replace('planning chat 17', 'planning chat 18')

        def held(*codes):
            self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
            self.assertEqual(self.problems(), sorted(codes))

        def base(text):
            """The base changed the note too."""
            self.git('checkout', '-q', '-B', 'edit', start, cwd=self.worktree)
            self.commit(note, text)
            self.git('push', '-qf', 'origin', 'edit:main', cwd=self.worktree)
            self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        self.commit(note, original.replace('Local summary', 'Local summary and receipts'))
        held('not_reviewed', 'owner_content')
        self.reset(reviewed)
        # It replaces an earlier text of its own intake, and never another intake.
        for identifier, codes in (('DEM-R-001', []), ('DEM-R-009', ['owner_content'])):
            base(original.replace('DEM-R-001', identifier).replace('Local summary', 'An earlier scope'))
            self.git('merge', '-q', '--no-edit', '-X', 'theirs', 'edit', cwd=self.worktree)
            self.commit(note, original)
            self.git('push', '-qf', 'origin', 'delivery', cwd=self.worktree)
            self.assertEqual([code for code in self.problems() if code == 'owner_content'], codes)
            self.reset(reviewed)
        self.commit(note, carried)
        base(original.replace('Sam and Jo', 'Sam'))  # GitHub would join both.
        held('not_reviewed', 'owner_content')
        self.remote('update-ref', 'refs/heads/main', start)
        held()
        # The base's own version was judged at its tip, also where it already holds the same text, so the tip may not move.
        other = self.remote('-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit-tree', 'main^{tree}', '-p', 'main', '-m', 'Other')
        self.meanwhile('repo view', *self.moved('main', other))
        self.publish('merge', status=1, violation='base_moved')
        base(carried)
        held()
        self.git('checkout', '-q', 'edit', cwd=self.worktree)
        self.commit(note, original.replace('Private local sandbox', 'Production'))
        self.git('push', '-q', 'origin', 'edit', cwd=self.worktree)
        self.git('checkout', '-q', 'delivery', cwd=self.worktree)
        self.meanwhile('repo view', *self.moved('main', self.remote('rev-parse', 'edit')))
        self.publish('merge', status=1, violation='base_moved')
        self.assertEqual(self.gh_calls('PUT'), [])

    def test_dependencies_are_merged_with_what_was_reviewed(self):
        self.ready()
        case = publish._case(self.record)
        where = publish._destination(case)

        def held(ticket=self.ticket):
            return [item['code'] for item in publish._dependency(case, where, ticket)]
        self.assertEqual(held(), ['dependency_unmerged'])
        case.base = 'staging'
        self.assertEqual(held(), ['dependency_elsewhere'])
        case.base = 'main'
        self.publish('merge')
        self.assertEqual(held(), [])
        self.withdraw_intake()
        self.assertEqual(held(), [])  # What was merged stays what was reviewed.
        self.commit('summary', 'Not what was reviewed\n')
        self.set_pull(1, merged_head=self.head())
        self.assertEqual(held(), ['dependency_differs'])
        retained, = self.reviews.delivery.glob('closure-*.json')
        retained.unlink()
        retained.symlink_to(self.worktree / 'closure.json')
        with self.assertRaises(Failure) as missing:
            held()
        self.assertEqual(missing.exception.code, 'candidate_unknown')
        case.dispatches[0][2]['dependencies'] = ['DEM-T-404']
        problem, = publish._dependencies(case, where)
        self.assertIn('The dependency DEM-T-404 is not proven merged', problem['message'])
        del case.dispatches[0][2]['dependencies']
        self.assertEqual([item['code'] for item in publish._dependencies(case, where)], ['dependencies_unknown'])
