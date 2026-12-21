#!/usr/bin/env python3
"""Install sources: the build identity, remote updates and the source layouts the installer reads."""
import os
from pathlib import Path
import shutil
import runpy
import subprocess
import unittest
import zipfile

from support.install import InstallFixture, SKILL


class InstallSourceTest(InstallFixture):
    def test_build_identity_uses_actual_bundle_and_survives_relocation(self):
        self.install()
        def identity(factory):
            result = self.command(factory / 'bin/install-software-factory', 'build-id')
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout.strip()

        build_a = identity(self.factory)
        self.assertRegex(build_a, r'^sha256:[0-9a-f]{64}$')
        relocated = self.root / 'another project' / '.software-factory'
        shutil.copytree(self.target, relocated.parent, symlinks=True)
        self.assertEqual(identity(relocated), build_a)

        with (self.src(SKILL)).open('a') as note:
            note.write('\nAltered factory instructions.\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stderr)
        build_b = identity(self.factory)
        self.assertNotEqual(build_b, build_a)
        self.assertEqual(identity(relocated), build_a)

        (self.factory / SKILL).write_text('Local variant of the installed skill.\n')
        variant = identity(self.factory)
        self.assertRegex(variant, r'^sha256:[0-9a-f]{64}$')
        self.assertNotIn(variant, (build_a, build_b))
        (self.factory / SKILL).unlink()
        self.assertEqual(identity(self.factory), 'unknown')

    def test_local_tracking_ref_does_not_attest_upstream_source(self):
        def git(*args):
            return subprocess.check_output(['git', '-C', self.source, *args], text=True).strip()

        git('init', '-q')
        git('remote', 'add', 'origin', 'https://github.com/fvw-development-center/software-development-skills.git')
        git('add', 'src', 'resources')
        tree = git('write-tree')
        revision = git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                       'commit-tree', tree, '-m', 'Source fixture')
        git('update-ref', 'HEAD', revision)
        git('update-ref', 'refs/remotes/origin/main', revision)
        self.install()
        updater = self.factory / 'bin/install-software-factory'
        result = self.command(updater, 'build-id', '--with-source')
        self.assertEqual(result.returncode, 0, result.stderr)
        build, source = result.stdout.split()
        self.assertEqual(source, 'unknown')
        self.assertRegex(build, r'^sha256:[0-9a-f]{64}$')

    def test_remote_update_pins_archive_and_binds_source_to_installed_runtime(self):
        self.install()
        updater = self.factory / 'bin/install-software-factory'
        archive = self.root / 'snapshot.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            for path in self.source.rglob('*'):
                if path.is_file():
                    package.write(path, Path('fixture') / path.relative_to(self.source))
        stub_bin = self.root / 'stub-bin'
        stub_bin.mkdir()
        gh = stub_bin / 'gh'
        gh.write_text('''#!/bin/sh
set -eu
[ "$1 $2 $3" = "api --hostname github.com" ]
case "$4" in
  repos/fvw-development-center/software-development-skills/commits/main) printf '%s\\n' "$FIXTURE_REVISION" ;;
  repos/fvw-development-center/software-development-skills/zipball/"$FIXTURE_REVISION") cat "$FIXTURE_ARCHIVE" ;;
  *) exit 1 ;;
esac
''')
        gh.chmod(0o755)
        before = self.command(updater, 'build-id', '--with-source').stdout.split()
        self.assertEqual(before[1], 'unknown')
        for revision in ('1' * 40, '2' * 40):
            result = self.command(updater, 'update', env={
                'PATH': str(stub_bin) + os.pathsep + os.environ['PATH'],
                'FIXTURE_REVISION': revision, 'FIXTURE_ARCHIVE': str(archive),
            })
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(self.command(updater, 'build-id', '--with-source').stdout.split(), [before[0], revision])

        (self.factory / SKILL).write_text('Locally modified installed runtime\n')
        variant, revision = self.command(updater, 'build-id', '--with-source').stdout.split()
        self.assertNotEqual(variant, before[0])
        self.assertEqual(revision, 'unknown')

    def test_source_layouts_install_the_same_runtime(self):
        self.install()
        expected = self.installed(self.target)
        self.assertIn('.software-factory/bin/factory-models.json', expected)
        for name, code_moved, installer in (('installed layout', False, 'bin'), ('code moved', True, 'src/bin')):
            with self.subTest(name):
                source = self.earlier_layout(name, code_moved=code_moved)
                target = self.root / (name + ' project')
                target.mkdir()
                result = self.command(source / installer / 'install-software-factory', 'install', target)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.installed(target), expected)
                result = self.command(self.factory / 'bin/install-software-factory', 'update', '--check', '--source', source)
                self.assertEqual((result.returncode, result.stdout), (0, 'Software factory is up to date.\n'), result.stderr)

    def test_source_holding_both_layouts_is_refused(self):
        source = self.root / 'both layouts'
        shutil.copytree(self.source, source)
        (source / 'skills/software-development/stray').mkdir(parents=True)
        (source / 'skills/software-development/stray/SKILL.md').write_text('Left behind by a move\n')
        target = self.root / 'both project'
        target.mkdir()
        result = self.command(source / 'src/bin/install-software-factory', 'install', target)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Source holds both skills/ and resources/skills/', result.stderr)
        self.assertFalse((target / '.software-factory').exists())
        archive = self.root / 'both.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            for path in source.rglob('*'):
                if path.is_file() and 'node_modules' not in path.parts:
                    package.write(path, Path('fixture') / path.relative_to(source))
        installer = runpy.run_path(str(source / 'src/bin/install-software-factory'))
        with self.assertRaisesRegex(installer['InstallError'], 'both skills/ and resources/skills/'):
            installer['archive_files'](archive.read_bytes())


if __name__ == '__main__':
    unittest.main()
