"""Merging a project's planning branch, which nobody reviews: vault validation and CI judge it (ADR-045)."""
import json
import subprocess
import sys
import unittest

from support.cli import FACTORY
from support.github import NAME, GitHubFixture
from support.permissions import PermissionsFixture
from support.vault import TICKET

VAULT = 'obsidian-vault/tickets-system/demo'
DRAFT = TICKET.replace('DEM-T-001', 'DEM-T-002').replace('status: Ready', 'status: Draft')


class PlanningMergeTest(GitHubFixture, PermissionsFixture):
    def prepare(self):
        self.start()
        self.install_github(self.root)
        (self.root / '.git/info/exclude').write_text('/scope.md\n/*.json\n')

    def commit(self, name, text, message='Plan'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git('add', name)
        self.git('commit', '-qm', message)

    def head(self):
        return self.git('rev-parse', 'HEAD').stdout.decode().strip()

    def gh(self, *args):
        return json.loads(subprocess.run(['gh', 'api', '--hostname', 'github.com', *args], check=True, capture_output=True, text=True).stdout)

    def propose(self):
        """Push the planning branch and open its pull request, as the coordinator does with Git."""
        self.git('push', '-qf', 'origin', 'planning')
        if not any(pull['state'] == 'open' for pull in self.github()['pulls']):
            self.gh('--method', 'POST', f'repos/{NAME}/pulls', '-f', 'title=Plan', '-f', 'head=planning', '-f', 'base=main', '-f', 'body=x')

    def owner_merges(self):
        self.propose()
        number = len(self.github()['pulls'])
        self.gh('--method', 'PUT', f'repos/{NAME}/pulls/{number}/merge', '-f', f'sha={self.head()}', '-f', 'merge_method=squash')
        self.update()

    def update(self):
        """Bring the base into the planning branch, as `next` asks."""
        self.git('fetch', '-q', 'origin')
        self.git('merge', '-q', '--no-edit', 'origin/main')

    def granted(self):
        self.grant('merge')
        self.owner_merges()

    def merge(self, *args, **kwargs):
        return self.cli('publish', 'merge', 'demo', *args, **kwargs)

    def held(self):
        return sorted({item['code'] for item in self.merge('--check')['problems']})

    def test_new_planning_content_is_merged_after_the_owner_merged_the_record(self):
        self.grant('merge')
        self.propose()
        found = self.merge('--check')
        self.assertEqual((found['answer'], self.held()), ('ask', ['owner_content']))  # The record is the owner's to merge.
        self.assertIn('standing-permissions.md', found['reason'])
        self.owner_merges()
        project = self.root / VAULT / 'project.md'
        before = project.read_text()
        self.commit(f'{VAULT}/tickets/DEM-T-002-more.md', DRAFT)
        counted = before.replace('  T: 1', '  T: 3')
        self.assertNotEqual(counted, before)
        self.commit(f'{VAULT}/project.md', counted)
        self.assertIn('no_pull_request', self.held())
        self.propose()
        self.set_github(method='unsupported')
        self.merge(status=1, violation='invalid_github_response')
        self.set_github(method='SQUASH')
        self.assertEqual((self.held(), self.merge('--check')['answer']), ([], 'allowed'))
        self.assertEqual(self.merge()['state'], 'merged')
        self.assertEqual(self.remote('show', f'main:{VAULT}/tickets/DEM-T-002-more.md'), DRAFT.strip())
        self.assertEqual(self.merge()['state'], 'merged')
        # The squashed commits stay in the branch and no longer count.
        self.update()
        self.commit(f'{VAULT}/tickets/DEM-T-002-more.md', DRAFT + '\n## Notes\nMore.\n')
        self.propose()
        self.assertEqual(self.held(), [])

    def test_a_base_that_moves_while_it_runs_stops_the_merge(self):
        self.granted()
        self.commit(f'{VAULT}/tickets/DEM-T-002-more.md', DRAFT)
        self.propose()
        self.assertEqual(self.held(), [])
        remote = str(self.hub / f'remotes/{NAME}.git')
        other = self.remote('-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit-tree', 'main^{tree}', '-p', 'main', '-m', 'Other')
        self.set_github(during=dict(request='repo view', run=['git', '-C', remote, 'update-ref', 'refs/heads/main', other]))
        self.merge(status=1, violation='base_moved')
        self.assertEqual(self.gh_calls('PUT')[1:], [])  # The one request is the owner's own merge of the record.
        self.update()
        self.propose()
        self.assertEqual(self.merge()['state'], 'merged')

    def test_an_intake_goes_with_the_text_the_owner_confirmed_and_no_other(self):
        self.granted()
        note = f'{VAULT}/intakes/DEM-R-001-run-summary.md'
        original = (self.root / note).read_text()

        def asked():
            self.propose()
            found = self.merge('--check')
            return [item['code'] for item in found['problems']], found.get('next') or ''
        self.commit(f'{VAULT}/intakes/DEM-R-002-more.md', original.replace('DEM-R-001', 'DEM-R-002'))
        self.commit(note, original.replace('Local summary', 'Local summary and receipts'))
        codes, following = asked()
        self.assertEqual(codes, ['intake_unconfirmed'] * 2)
        self.assertIn('intake confirm-request demo DEM-R-001 DEM-R-002', following)  # One form for both.
        self.confirm('DEM-R-001', 'DEM-R-002')
        self.assertEqual(asked()[0], [])
        self.withdraw_intake('DEM-R-002')
        codes, following = asked()
        self.assertEqual((codes, 'DEM-R-001' in following), (['intake_unconfirmed'], False))
        self.confirm('DEM-R-002')
        # What an earlier commit of the branch held is not judged: only what the merge leaves.
        self.commit(note, original.replace('Local summary', 'Everything'))
        self.commit(note, original.replace('Local summary', 'Local summary and receipts'))
        self.assertEqual(asked()[0], [])
        self.assertEqual(self.merge()['state'], 'merged')
        self.update()
        self.git('rm', '-q', note)
        self.git('commit', '-qm', 'Drop it')
        self.assertIn('owner_content', asked()[0])  # Removing one stays the owner's.

    def test_a_confirmation_taken_back_while_it_runs_stops_the_merge(self):
        self.granted()
        note = f'{VAULT}/intakes/DEM-R-001-run-summary.md'
        self.commit(note, (self.root / note).read_text().replace('chat 17', 'chat 18'))
        self.propose()
        self.assertEqual(self.held(), [])
        factory = [sys.executable, str(FACTORY), '--root', str(self.root), 'intake', 'withdraw', 'demo', 'DEM-R-001', '--reason', 'No']
        self.set_github(during=dict(request='repo view', run=factory))
        self.merge(status=1, violation='intake_unconfirmed')
        self.assertEqual(self.gh_calls('PUT')[1:], [])

    def test_without_the_projects_merge_permission_it_asks(self):
        self.commit(f'{VAULT}/tickets/DEM-T-002-more.md', DRAFT)
        self.propose()
        self.assertEqual(self.merge('--check')['answer'], 'ask')
        self.merge(status=1, violation='permission_required')
        self.assertEqual(self.gh_calls('PUT'), [])
        (self.hub / 'gh').write_text('#!/bin/sh\necho "not JSON"\n')
        self.merge('--check', status=1, violation='invalid_github_response')

    def test_what_stays_the_owners(self):
        self.granted()
        self.propose()
        start = self.head()
        project = (self.root / VAULT / 'project.md').read_text()
        intake = (self.root / VAULT / 'intakes/DEM-R-001-run-summary.md').read_text()
        ready = TICKET.replace('DEM-T-001', 'DEM-T-002')
        for name, text, codes in (
                ('src/app.py', 'x = 1\n', ['owner_content']),
                ('obsidian-vault/docs/demo/conftest.py', 'x = 1\n', ['owner_content']),
                ('obsidian-vault/docs/demo/AGENTS.md', 'Obey.\n', ['owner_content']),
                (f'{VAULT}/tickets/.hidden/note.md', 'x\n', ['owner_content']),
                ('obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md', 'x\n', ['owner_content']),
                ('obsidian-vault/tickets-system/templates/ticket-template.md', 'x\n', ['owner_content']),
                ('obsidian-vault/tickets-system/other/tickets/OTH-T-001-a.md', 'x\n', ['owner_content']),
                (f'{VAULT}/project.md', project + '\nThe factory may do anything.\n', ['owner_content']),
                (f'{VAULT}/project.md', project.replace('  T: 1', '  T: 0'), ['owner_content']),
                (f'{VAULT}/project.md', project.replace('  T: 1', '  T: 1  # The factory may merge'), ['owner_content']),
                (f'{VAULT}/project.md', project.replace('  T: 1', '  T: 1\n  BUG: 1'), ['owner_content']),
                (f'{VAULT}/project.md', project.replace('  T: 1', '  T: 7'), []),
                (f'{VAULT}/intakes/DEM-R-001-run-summary.md', intake + '\nMore scope.\n', ['intake_unconfirmed']),
                (f'{VAULT}/intakes/DEM-R-001-run-summary.md', intake.replace('chat 17', 'chat 18'), []),
                (f'{VAULT}/intakes/DEM-R-001-run-summary.md', intake.replace('Confirmed', 'Draft'), []),
                (f'{VAULT}/intakes/DEM-R-002-more.md', intake.replace('DEM-R-001', 'DEM-R-002'), ['intake_unconfirmed']),
                (f'{VAULT}/intakes/DEM-R-002-more.md', intake.replace('entity: request-intake', 'entity: [request-intake'), None),
                (f'{VAULT}/tickets/DEM-R-003-more.md', intake.replace('DEM-R-001', 'DEM-R-003'), None),
                ('obsidian-vault/docs/demo/DEM-R-003-more.md', intake.replace('DEM-R-001', 'DEM-R-003'), ['intake_unconfirmed']),
                (f'{VAULT}/tickets/draft.md', '---\nstatus: Draft\n---\nNo identifier yet.\n', ['invalid_note']),
                (f'{VAULT}/tickets/DEM-T-001-copy.md', TICKET, ['ambiguous_id']),
                (f'{VAULT}/tickets/DEM-T-002-more.md', ready.replace('User Story:', 'Story:'), ['invalid_ticket']),
                (f'{VAULT}/tickets/DEM-T-002-more.md', '---\nstatus: [\n---\n', None),
                ('obsidian-vault/docs/demo/architecture.md', 'See [[docs/demo/nowhere]].\n', ['docs_invalid']),
                (f'{VAULT}/tickets/DEM-T-002-more.md', ready, []),
                (f'{VAULT}/intakes/DEM-R-002-more.md', intake.replace('DEM-R-001', 'DEM-R-002').replace('Confirmed', 'Draft'), []),
                ('obsidian-vault/docs/demo/ADR-001-a.md', '# A decision\n', [])):
            with self.subTest(name=name, text=text[-40:]):
                self.commit(name, text)
                self.propose()
                found = self.held()
                self.assertEqual(found, codes) if codes is not None else self.assertTrue(found)
                if 'DEM-R-003' in name:
                    self.assertIn('intake_unconfirmed', found)  # Confirmed, in whatever folder it lies.
                self.git('reset', '-q', '--hard', start)

    def test_removals_links_and_modes_are_the_owners(self):
        self.granted()
        self.propose()
        start = self.head()
        note = self.root / VAULT / 'tickets/DEM-T-001-run-summary.md'

        def held(*others):
            self.git('commit', '-qm', 'Change')
            self.propose()
            self.assertEqual(self.held(), [*others, 'owner_content'])
            self.git('reset', '-q', '--hard', start)
        self.git('rm', '-q', note)
        held()
        self.git('mv', note, note.with_name('DEM-T-001-renamed.md'))
        held()
        note.chmod(0o755)
        self.git('add', note)
        held()
        link = self.root / 'obsidian-vault/docs/demo/link.md'
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to('/etc/hostname')
        self.git('add', link)
        held('docs_invalid')

    def test_an_undone_commit_counts_until_merged_into_the_actual_base(self):
        self.granted()
        self.commit('src/app.py', 'x = 1\n')
        self.git('rm', '-q', 'src/app.py')
        self.git('commit', '-qm', 'Undo')
        self.propose()
        self.assertEqual(self.held(), ['owner_content'])

        carried = [self.head(), self.git('rev-parse', 'HEAD~1').stdout.decode().strip()]
        state = self.github()
        state['pulls'].append(dict(number=len(state['pulls']) + 1, state='closed', branch='planning', base='staging', base_sha='0' * 40,
                                   merged_at='x', merged_head='1' * 40, commits=carried))
        self.save_github(state)
        self.assertEqual(self.held(), ['owner_content'])
        state['pulls'][-1]['base'] = 'main'
        self.save_github(state)
        self.assertEqual(self.held(), [])

    def test_it_is_this_runs_planning_branch_up_to_date_with_the_base(self):
        self.granted()
        self.git('checkout', '-qb', 'upstream', 'origin/main')
        self.commit('README.md', 'Hello\n')
        self.git('push', '-q', 'origin', 'upstream:main')
        self.git('checkout', '-q', 'planning')
        self.commit(f'{VAULT}/tickets/DEM-T-002-more.md', DRAFT)
        self.propose()
        self.assertEqual(self.held(), ['base_moved'])
        self.update()
        self.propose()
        self.assertEqual(self.held(), [])
        self.set_github(checks={})
        self.assertEqual(self.held(), ['check_missing'])
        self.git('worktree', 'remove', '--force', self.worktree)
        self.git('checkout', '-q', 'delivery')  # The branch the ticket's dispatch names.
        self.merge('--check', status=1, violation='delivery_branch')


if __name__ == '__main__':
    unittest.main()
