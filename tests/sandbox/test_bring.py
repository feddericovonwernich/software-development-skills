"""Bringing a local project into a factory without changing it here (src/sandbox/sandboxlib/project.py, ADR-047)."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from support import ROOT
from support.sandbox_docker import SandboxFixture
from support.unfinished import RUNS, Project, git

sys.path.insert(0, str(ROOT / 'src/sandbox'))
from sandboxlib import project as bringing
from sandboxlib.host import Refused

INSTALLER = ROOT / 'src/bin/install-software-factory'


def bytes_of(*folders):
    """Every file and link below these folders, with what tells whether somebody wrote to it."""
    return {path: (path.lstat().st_mode, path.lstat().st_mtime_ns, os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None)
            for folder in folders for path in [folder, *folder.rglob('*')]}


class BringTest(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.factories(one=dict(agents=[]))
        self.project = Project(self.base / 'local/shop')
        self.root = self.project.root
        self.place = self.inside('one', 'work/shop')

    def install(self):
        subprocess.run([sys.executable, INSTALLER, 'install', self.root, '--source', ROOT], check=True, capture_output=True)

    def bring(self, *options, **kwargs):
        """Bring it, and check that every byte of this side is as it was."""
        before = bytes_of(self.root.parent)
        said = self.sandbox('bring', 'one', self.root, *options, **kwargs)
        self.assertEqual(bytes_of(self.root.parent), before)
        self.assertEqual([path.name for path in self.inside('one', 'work').glob('.bring-*')], [])
        return said

    def test_everything_committed_travels_and_the_rest_is_named(self):
        self.project.write('.gitignore', '/.sdlc/\nnode_modules/\n.env\n')
        self.project.commit('Ignore')
        tree = self.project.worktree('side', 'feature/side')
        side = self.project.commit('Side', self.project.write('side.txt', 'x', tree).parent)
        git(self.root, 'tag', '-m', 'One', 'v1')
        git(self.root, 'notes', 'add', '-m', 'A note')
        self.project.write('packages/api/.env', 'SECRET=never-shown')
        self.project.write('.env', '', tree)
        self.project.write('.env', 'SECRET=never-shown')
        self.project.write('node_modules/x/index.js', '')
        self.project.write('draft.txt', 'uncommitted-text')
        self.project.write('other.txt', '', tree)
        git(self.root, 'config', 'filter.trace.clean', f'touch {self.base}/ran; cat')
        git(self.root, 'config', 'core.fsmonitor', f'touch {self.base}/ran')
        (self.root / '.gitattributes').write_text('* filter=trace\n')
        said = self.bring()
        self.assertFalse((self.base / 'ran').exists())
        for named in (f'in {self.root}: .env, packages/api/.env, node_modules/', f'ignored files and folders in {tree}: .env', 'refs/notes/commits', 'draft.txt', 'other.txt', 'feature/side (', 'private records', 'local configuration of Git'):
            self.assertIn(named, said)
        for hidden in ('never-shown', 'uncommitted-text'):
            self.assertNotIn(hidden, said)
        self.assertEqual(git(self.place, 'rev-parse', 'feature/side'), side)
        self.assertEqual((git(self.place, 'cat-file', '-t', 'v1'), git(self.place, 'symbolic-ref', '--short', 'HEAD')), ('tag', 'main'))
        self.assertEqual(sorted(path.name for path in self.place.iterdir() if path.name in ('.env', 'node_modules', 'draft.txt', '.software-factory')),
                         ['.software-factory'])  # This checkout's installer ran there.
        self.assertIn('has no origin', said)
        self.sandbox('bring', 'one', self.root, fails='already exists')

    def test_the_installed_factory_travels_as_it_is(self):
        self.install()
        with (self.root / '.git/info/exclude').open('a') as output:
            output.write('.software-factory/\n.omp/\n.claude/\n')
        git(self.root, 'add', 'obsidian-vault')
        self.project.commit('Vault')
        changed = self.root / '.software-factory/docs/worker.md'
        changed.write_text(changed.read_text() + 'local change\n')
        self.project.write('.claude/settings.local.json', '{}')
        said = self.bring()
        self.assertIn('travel changed: .software-factory/docs/worker.md', said)
        self.assertIn('.claude/settings.local.json', said)
        self.assertEqual((self.place / '.software-factory/docs/worker.md').read_text(), changed.read_text())
        self.assertFalse((self.place / '.claude/settings.local.json').exists())
        link = '.claude/skills/software-factory-orchestrator'
        self.assertEqual(os.readlink(self.place / link), os.readlink(self.root / link))
        self.assertTrue(os.access(self.place / '.software-factory/bin/factory', os.X_OK))
        self.empty('one')
        changed.unlink()
        self.bring(fails='is damaged')
        self.assertFalse(self.place.exists())

    def verified(self):
        """The brought installation, checked by the installer as it does before an update."""
        installer = runpy.run_path(str(INSTALLER))
        files = installer['load_manifest'](self.place)['files']
        installer['verify'](self.place, files)
        return files

    def test_a_brought_factory_can_be_updated(self):
        self.install()
        manifest, name = self.root / '.software-factory/.install-manifest.json', '.software-factory/docs/worker.md'
        (self.root / name).chmod(0o664)
        data = json.loads(manifest.read_text())
        data['files'][name]['mode'] = 0o664
        manifest.write_text(json.dumps(data))
        self.bring()
        self.assertEqual(self.verified()[name]['mode'], 0o664)
        self.empty('one')
        self.project.commit('The factory is in Git, which keeps no such mode')
        self.bring()
        self.verified()
        self.assertEqual(git(self.place, 'status', '--porcelain'), '')

    def test_what_travels_of_the_factory_is_judged_by_the_commit_and_not_by_the_index(self):
        self.install()
        with (self.root / '.git/info/exclude').open('a') as output:
            output.write('.software-factory/\n.omp/\n.claude/\n')
        git(self.root, 'add', '-f', '.software-factory/bin/factory')
        self.project.commit('One of them')
        git(self.root, 'rm', '-q', '--cached', '.software-factory/bin/factory')
        git(self.root, 'add', '-f', '.software-factory/docs/worker.md')
        self.bring()
        self.verified()

    def test_only_what_git_tracks_here_is_sent_to_install_a_factory(self):
        source = Project(self.base / 'source', **{'src/bin/program': 'x', 'resources/note.md': 'x', 'other/file': 'x'})
        source.write('resources/.env', 'SECRET')
        source.write('src/bin/draft', 'x')
        with patch.object(bringing, 'SOURCE', source.root / 'src'):
            self.assertEqual([name for name, *_ in bringing._factory_source()], ['resources/note.md', 'src/bin/program'])

    def test_the_run_folder_is_ignored_even_if_only_this_checkout_did(self):
        self.project.write('.gitignore', '')
        self.project.commit('Not ignored')
        for end in ('\n', ''):
            with self.subTest(end=end):
                (self.root / '.git/info/exclude').write_text(f'private-notes{end}')
                self.bring()
                kept = (self.place / '.git/info/exclude').read_text().split()
                self.assertEqual(kept[-2:], ['private-notes', '/.sdlc/'])
                self.empty('one')
        self.project.write('.gitignore', '!/.sdlc/\n')
        self.project.commit('Kept in Git')
        self.bring(fails='keeps .sdlc/ in Git')

    def test_unfinished_work_is_refused_and_left_behind_only_when_the_owner_says_so(self):
        self.install()
        self.project.commit('Factory')
        tree = self.project.worktree('delivery', 'feature/one')
        self.project.delivery(tree)
        self.project.write(f'{RUNS}/run1/factory/owner.lock/owner.json', '{}')
        said = self.bring(fails='--leave-runs')
        self.assertIn('DEM-T-001', said)
        self.assertIn('run run1', said)
        self.assertFalse(self.place.exists())
        self.assertIn('DEM-T-001 was left behind', self.bring('--leave-runs'))
        mark, = (self.place / '.git/software-factory/v1/restarts/DEM-T-001').iterdir()
        event = json.loads(mark.read_text())
        self.assertEqual((event['kind'], event['branches']), ('left', [['feature/one', git(tree, 'rev-parse', 'HEAD')]]))
        self.assertNotIn(b'.bring-', mark.read_bytes())
        # The mark holds and travels again: the brought project shows the same work.
        self.factories(one=dict(agents=[]), two=dict(agents=[]))
        self.assertIn('it was left behind before', self.sandbox('bring', 'two', self.place, fails='--leave-runs'))
        self.sandbox('bring', 'two', self.place, '--leave-runs')
        again, = self.inside('two', 'work/shop/.git/software-factory/v1/restarts/DEM-T-001').iterdir()
        self.assertEqual(json.loads(again.read_text())['branches'], event['branches'])

    def test_a_ticket_that_travels_finished_is_not_unfinished_work(self):
        self.project.delivery(self.root)
        self.project.note('DEM-T-001', 'Done')
        self.bring(fails='--leave-runs')  # Done here, and not in the commit that travels.
        self.project.commit('Done')
        self.bring()

    def test_what_nobody_may_leave_is_refused_also_then(self):
        event = self.project.event('recovery', 'DEM-T-001', state='held')
        self.bring('--leave-runs', fails='recovery of DEM-T-001 is not finished')
        event.unlink()
        event.parent.rmdir()
        self.project.write(f'{RUNS}/old/layout.json', '{')
        self.bring('--leave-runs', fails='It is not known whether work is under way')

    def test_a_factory_too_old_to_hold_a_ticket_is_refused(self):
        self.install()
        manifest = self.root / '.software-factory/.install-manifest.json'
        data = json.loads(manifest.read_text())
        del data['files'][bringing.RECOVERY]
        manifest.write_text(json.dumps(data))
        self.project.delivery(self.root)
        self.bring('--leave-runs', fails='Update it first')

    def test_what_cannot_be_copied_whole_is_refused_before_anything(self):
        for change, undo, reason in (
                (('config', 'extensions.partialClone', 'origin'), ('config', '--unset', 'extensions.partialClone'), 'partial clone'),
                (('checkout', '-q', '--detach'), ('checkout', '-q', 'main'), 'no branch with a commit')):
            git(self.root, *change)
            with self.subTest(reason=reason):
                self.bring(fails=reason)
            git(self.root, *undo)
        self.project.commit('Two', self.project.write('two', '').parent)
        shallow = self.base / 'shallow'
        subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{self.root}', shallow], check=True, capture_output=True)
        self.sandbox('bring', 'one', shallow, fails='shallow')
        subprocess.run(['git', 'clone', '-q', '--bare', self.root, self.base / 'bare'], check=True, capture_output=True)
        for path, reason in ((self.base / 'bare', 'not the checkout'), (self.base, 'not the checkout'), (self.root / 'obsidian-vault', "project's own folder")):
            self.sandbox('bring', 'one', path, fails=reason)
        self.sandbox('bring', 'none', self.root, fails='docker container failed')
        self.assertEqual(list(self.inside('one', 'work').iterdir()), [])

    def test_a_change_while_it_is_copied_publishes_nothing(self):
        # Somebody works in the project between the reading of it and its publication.
        self.script('inside/tar', f'#!/bin/sh\ngit -C {self.root} branch late 2>/dev/null\nexec {shutil.which("tar")} "$@"\n')
        self.sandbox('bring', 'one', self.root, fails='changed while it was brought')
        self.assertEqual(list(self.inside('one', 'work').iterdir()), [])
        self.sandbox('bring', 'one', self.root)
        self.assertEqual(git(self.place, 'rev-parse', 'late'), git(self.root, 'rev-parse', 'late'))

    def test_a_folder_that_appears_meanwhile_is_never_replaced(self):
        self.script('inside/sync', f'#!/bin/sh\nmkdir {self.place}; echo mine > {self.place}/file\n')
        self.bring(fails='docker exec')
        self.assertEqual([path.name for path in self.place.iterdir()], ['file'])

    def test_an_interruption_leaves_nothing_and_a_repeat_starts_clean(self):
        self.interrupt('tar')
        self.bring(fails='interrupted')
        self.assertEqual(list(self.inside('one', 'work').iterdir()), [])
        (self.base / 'inside/tar').unlink()
        self.bring()

    def interrupt(self, step):
        """End the command on this side while the factory runs a step, which goes on there."""
        self.script(f'inside/{step}', f'#!/bin/sh\npkill -TERM -f "factory-sandbox bring one {self.root}"\nexec {shutil.which(step)} "$@"\n')

    def test_a_second_command_waits_for_nobody_and_disturbs_nothing(self):
        said = self.base / 'second'
        self.script('inside/tar', f'#!/bin/sh\n{sys.executable} {ROOT}/src/sandbox/factory-sandbox bring one {self.root} 2> {said}\n'
                                  f'exec {shutil.which("tar")} "$@"\n')
        self.bring()
        self.assertIn('another project is being brought', said.read_text())
        self.verified()

    def test_the_publication_happens_whole_or_not_at_all(self):
        self.interrupt('sync')
        self.bring()
        self.assertTrue((self.place / '.software-factory/bin/factory').exists())

    def test_the_remote_is_asked_from_the_factory(self):
        remote = self.base / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', remote], check=True)
        git(self.root, 'push', '-q', remote, 'main')
        git(self.root, 'branch', 'private')
        git(self.root, 'checkout', '-q', 'private')
        git(self.root, 'tag', 'private')  # The same short name as the branch.
        self.project.commit('Private', self.project.write('private.txt', '').parent)
        git(self.root, 'remote', 'add', 'origin', 'https://name:secret@example.test/acme/shop.git?token=secret')
        (self.inside('one', 'home') / '.gitconfig').write_text(f'[url "file://{remote}"]\n\tinsteadOf = https://example.test/acme/shop.git\n')
        said = self.bring()
        self.assertNotIn('secret', said)
        self.assertIn('origin is https://example.test/acme/shop.git, whose default branch is main', said)
        self.assertIn('origin lacks 1 commits of private', said)
        self.assertEqual(git(self.place, 'config', 'remote.origin.url'), 'https://example.test/acme/shop.git')
        self.assertEqual(git(self.place, 'symbolic-ref', 'refs/remotes/origin/HEAD'), 'refs/remotes/origin/main')
        self.empty('one')
        remote.rename(self.base / 'gone')
        self.assertIn('could not read it', self.bring())
        self.assertTrue((self.place / 'private.txt').exists())

    def test_an_origin_never_keeps_what_may_be_a_secret(self):
        for address, kept in (('https://github.com/a/b.git', 'https://github.com/a/b.git'), ('https://x:y@github.com/a/b?t=1#z', 'https://github.com/a/b'),
                              ('git@github.com:a/b.git', 'https://github.com/a/b.git'), ('ssh://git@github.com/a/b.git', 'https://github.com/a/b.git'),
                              ('ssh://git@github.com:22/a/b', 'https://github.com/a/b'), ('git@gitlab.com:a/b.git', None), ('/srv/git/b', None),
                              ('http://github.com/a/b', None), ('ssh://git@github.com.example/a/b', None), ('https://host.test:8443/b', 'https://host.test:8443/b')):
            with self.subTest(address=address):
                self.assertEqual(bringing._origin(address), kept)

    # Its dependencies

    def package(self, **files):
        self.script('inside/node', '#!/bin/sh\necho v24.14.1\n')
        self.project.write('package.json', json.dumps(dict(packageManager='pnpm@10.4.1')))
        for name, content in {'.nvmrc': '24', 'pnpm-lock.yaml': '', **files}.items():
            self.project.write(name, content)
        self.project.commit('Package')

    def test_its_dependencies_are_installed_at_the_final_place(self):
        self.package()
        self.script('inside/pnpm', '#!/bin/sh\nif [ "$1" = --version ]; then echo 10.4.1; else pwd > installed; echo "$@" >> installed; fi\n')
        self.assertIn('Its dependencies are installed', self.bring())
        self.assertEqual((self.place / 'installed').read_text(), f'{self.place}\ninstall --frozen-lockfile\n')

    def test_a_failed_installation_keeps_the_project_and_says_how_to_repeat_it(self):
        self.package()
        self.script('inside/pnpm', '#!/bin/sh\nif [ "$1" = --version ]; then echo 10.4.1; else exit 1; fi\n')
        said = self.bring(fails='without its dependencies')
        self.assertIn('factory-sandbox attach one -- ', said)
        self.assertTrue((self.place / 'package.json').exists())

    def test_an_image_without_the_declared_manager_is_said(self):
        self.package()
        self.script('inside/pnpm', '#!/bin/sh\necho 9.0.0\n')
        self.assertIn('it uses pnpm 10.4.1, and this factory has 9.0.0', self.bring())
        self.empty('one')
        self.script('inside/node', '#!/bin/sh\necho v26.1.0\n')
        self.assertIn('it uses node 24, and this factory has 26.1.0', self.bring())
        self.empty('one')
        (self.root / 'pnpm-lock.yaml').unlink()
        self.project.commit('No lock')
        self.assertIn('it has no lock file', self.bring())

    def test_the_owner_is_told_before_a_factory_is_made(self):
        self.project.delivery(self.root)
        self.sandbox('create', 'two', '--project', self.root, fails='--leave-runs')
        git(self.root, 'checkout', '-q', '--detach')
        self.sandbox('create', 'two', '--project', self.root, fails='no branch with a commit')
        git(self.root, 'checkout', '-q', 'main')
        self.install()
        (self.root / '.software-factory/docs/worker.md').unlink()
        self.sandbox('create', 'two', '--project', self.root, '--leave-runs', fails='is damaged')
        self.assertFalse((self.base / 'calls').exists())

    def test_a_factory_is_made_for_the_project_as_it_was_seen(self):
        program = runpy.run_path(str(ROOT / 'src/sandbox/factory-sandbox'))
        made = []

        def create(*args):
            made.append(args)
            if len(made) == 2:
                self.project.commit('Meanwhile', self.project.write('late', '').parent)
            if len(made) == 3:
                git(self.root, 'checkout', '-q', 'other')
            return 'one runs'
        program['create_for'].__globals__['create'] = create
        with patch.dict(os.environ, self.environment), contextlib.redirect_stdout(io.StringIO()) as said:
            program['create_for']('one', str(self.root), False, 'image', '8g', '4')
            self.assertTrue((self.place / '.software-factory/bin/factory').exists())
            self.empty('one')
            git(self.root, 'branch', 'other')
            for _ in ('a commit', 'another branch'):
                with self.assertRaisesRegex(program['Refused'], 'changed while it was brought.*one runs.*factory-sandbox bring one'):
                    program['create_for']('one', str(self.root), False, 'image', '8g', '4')
        self.assertIn('one runs', said.getvalue())
        self.assertEqual(made[0], ('one', 'image', '8g', '4'))
        self.assertFalse(self.place.exists())


if __name__ == '__main__':
    unittest.main()
