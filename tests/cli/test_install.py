#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import pty
import runpy
import subprocess
import tempfile
import unittest
import zipfile

from guards.rules.tests import process_policy
from support import ROOT


REPO = ROOT
SKILL = Path('skills/software-development/software-factory-orchestrator/SKILL.md')
REMOVED_SKILL = Path('skills/software-development/development-log-maintenance/SKILL.md')
POLICY = Path('obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md')
# Where the source keeps what installations receive, by installed path. Earlier sources kept the
# installed layout; the installer still reads it.
SOURCES = {'bin/factory-models.json': 'resources/factory-models.json', 'bin': 'src/bin',
           'extensions': 'src/extensions', 'deploy': 'resources/deploy', 'docs': 'resources/docs',
           'obsidian-vault': 'resources/obsidian-vault', 'skills': 'resources/skills'}


def source_path(installed):
    """The source path of a file installed at .software-factory/<installed>, or at the project root for the vault."""
    installed = Path(installed).as_posix()
    for runtime, source in SOURCES.items():
        if installed == runtime or installed.startswith(runtime + '/'):
            return Path(source + installed[len(runtime):])
    return Path(installed)


class FactoryInstallTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='factory test ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source snapshot'
        shutil.copytree(REPO, self.source, ignore=shutil.ignore_patterns(
            '.git', 'node_modules', '__pycache__', '.software-factory'))
        self.target = self.root / 'project with spaces'
        self.target.mkdir()
        self.factory = self.target / '.software-factory'
        self.installer = self.src('bin/install-software-factory')

    def command(self, script, *args, env=None):
        return subprocess.run(
            [str(script), *map(str, args)], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=30, env={**os.environ, 'HOME': str(self.root), **(env or {})},
        )

    def src(self, installed):
        return self.source / source_path(installed)

    def install(self):
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def update(self, *args):
        return self.command(self.factory / 'bin/install-software-factory',
                            'update', *args, '--source', self.source)

    def files(self):
        return {p.relative_to(self.target): p.read_bytes()
                for p in self.target.rglob('*') if p.is_file()}

    def assert_skill_link(self, name):
        link = self.target / '.omp/skills' / name
        self.assertTrue(link.is_symlink(), str(link))
        self.assertFalse(os.path.isabs(os.readlink(link)))
        self.assertEqual(link.resolve(),
                         (self.factory / 'skills/software-development' / name).resolve())

    def omp_skill_list(self):
        omp = shutil.which('omp')
        if not omp:
            self.skipTest('omp executable is unavailable')
        result = subprocess.run(
            [omp, 'skill', 'list', '--json'], cwd=self.target,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=30,
            env={**os.environ, 'HOME': str(self.root),
                 'XDG_CONFIG_HOME': str(self.root / 'config'),
                 'XDG_DATA_HOME': str(self.root / 'data')},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_install_creates_relative_links_for_all_factory_skills(self):
        self.install()
        skills = self.src('skills/software-development')
        names = {p.parent.name for p in skills.glob('*/SKILL.md')}
        self.assertTrue(names)
        for name in names:
            with self.subTest(name=name):
                self.assert_skill_link(name)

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
        git('remote', 'add', 'origin', 'https://github.com/feddericovonwernich/software-development-skills.git')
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
  repos/feddericovonwernich/software-development-skills/commits/main) printf '%s\\n' "$FIXTURE_REVISION" ;;
  repos/feddericovonwernich/software-development-skills/zipball/"$FIXTURE_REVISION") cat "$FIXTURE_ARCHIVE" ;;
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

    def earlier_layout(self, name, *, code_moved):
        """A copy of the source in the layout before #79, which kept everything at the top level, or with only
        the code moved to src/."""
        moves = {'resources/factory-models.json': 'bin/factory-models.json', 'resources/deploy': 'deploy',
                 'resources/docs': 'docs', 'resources/obsidian-vault': 'obsidian-vault', 'resources/skills': 'skills'}
        if code_moved:
            moves['resources/factory-models.json'] = 'src/bin/factory-models.json'
        else:
            moves.update({'src/bin': 'bin', 'src/extensions': 'extensions', 'src/verification': 'verification'})
        moved = self.root / name
        shutil.copytree(self.source, moved)
        # Folders first, so the models file lands in the bin/ that moved.
        for new in sorted(moves, key=lambda path: path.endswith('.json')):
            (moved / moves[new]).parent.mkdir(parents=True, exist_ok=True)
            (moved / new).rename(moved / moves[new])
        return moved

    def installed(self, target):
        manifest = json.loads((target / '.software-factory/.install-manifest.json').read_text())
        return manifest['files']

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

    def test_update_adds_and_removes_skill_links(self):
        self.install()
        removed = REMOVED_SKILL.parent
        added = Path('skills/software-development/new-factory-skill')
        shutil.rmtree(self.src(removed))
        (self.src(added)).mkdir()
        (self.src(added) / 'SKILL.md').write_text(
            '---\nname: new-factory-skill\ndescription: A new skill\n---\n\nNew skill.\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_skill_link(added.name)
        self.assertFalse((self.target / '.omp/skills' / removed.name).is_symlink())
        self.assertFalse((self.target / '.omp/skills' / removed.name).exists())
        self.assert_skill_link(SKILL.parent.name)

    @process_policy.external_tools('omp', reason='checks that a plain OMP session discovers the installed skills')
    def test_plain_omp_discovers_installed_and_updated_skills(self):
        self.install()
        self.assertFalse((self.factory / 'bin/factory-verify').exists())
        self.assertFalse((self.factory / 'skills/factory-maintenance').exists())
        self.assertFalse((self.factory / 'verification').exists())
        def discovered():
            skills = {skill['name']: Path(skill['filePath']).resolve()
                      for skill in self.omp_skill_list()['skills']}
            self.assertNotIn('software-factory-verification', skills)
            expected = list((self.src('skills/software-development')).glob('*/SKILL.md'))
            self.assertEqual(len(expected), 9)
            for path in expected:
                self.assertEqual(skills.get(path.parent.name),
                                 (self.factory / 'skills/software-development' / path.parent.name / 'SKILL.md').resolve())
            return skills

        discovered()
        added = self.src('skills/software-development/new-factory-skill')
        added.mkdir()
        (added / 'SKILL.md').write_text(
            '---\nname: new-factory-skill\ndescription: A new skill\n---\n\nNew skill.\n')
        shutil.rmtree(self.src(REMOVED_SKILL).parent)
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(REMOVED_SKILL.parent.name, discovered())

    def test_install_refuses_existing_skill_directory_or_symlink(self):
        for kind in ('directory', 'symlink'):
            with self.subTest(kind=kind):
                if self.target.exists():
                    shutil.rmtree(self.target)
                self.target.mkdir()
                existing = self.target / '.omp/skills' / SKILL.parent.name
                existing.parent.mkdir(parents=True)
                if kind == 'directory':
                    existing.mkdir()
                    (existing / 'SKILL.md').write_text('user skill\n')
                else:
                    existing.symlink_to(self.root / 'missing-user-skill')
                before = self.files()
                result = self.command(self.installer, 'install', self.target)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                if kind == 'symlink':
                    self.assertTrue(existing.is_symlink())
                    self.assertEqual(os.readlink(existing), str(self.root / 'missing-user-skill'))
                else:
                    self.assertEqual((existing / 'SKILL.md').read_text(), 'user skill\n')

    def test_update_refuses_new_skill_link_collisions_atomically(self):
        self.install()
        added = self.src('skills/software-development/new-factory-skill')
        added.mkdir()
        (added / 'SKILL.md').write_text('new skill\n')
        (self.src(SKILL)).write_text('upstream change\n')
        link = self.target / '.omp/skills/new-factory-skill'
        for kind in ('directory', 'symlink'):
            with self.subTest(kind=kind):
                if kind == 'directory':
                    link.mkdir()
                    (link / 'SKILL.md').write_text('user skill\n')
                else:
                    link.symlink_to(self.root / 'missing-user-skill')
                before = self.files()
                result = self.update()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                if kind == 'directory':
                    self.assertEqual((link / 'SKILL.md').read_text(), 'user skill\n')
                    shutil.rmtree(link)
                else:
                    self.assertTrue(link.is_symlink())
                    self.assertEqual(os.readlink(link), str(self.root / 'missing-user-skill'))
                    link.unlink()

    def test_update_refuses_changed_or_deleted_managed_links_atomically(self):
        for modification in ('redirected', 'deleted', 'directory'):
            with self.subTest(modification=modification):
                if self.target.exists():
                    shutil.rmtree(self.target)
                self.target.mkdir()
                self.install()
                link = self.target / '.omp/skills' / SKILL.parent.name
                link.unlink()
                if modification == 'redirected':
                    link.symlink_to(self.root / 'missing-user-skill')
                elif modification == 'directory':
                    link.mkdir()
                    (link / 'SKILL.md').write_text('user skill\n')
                note = self.target / 'user-note.txt'
                note.write_text('user data\n')
                (self.src(SKILL)).write_text('upstream change\n')
                before = self.files()
                result = self.update()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                if modification == 'redirected':
                    self.assertTrue(link.is_symlink())
                    self.assertEqual(os.readlink(link), str(self.root / 'missing-user-skill'))
                elif modification == 'directory':
                    self.assertEqual((link / 'SKILL.md').read_text(), 'user skill\n')
                else:
                    self.assertFalse(link.is_symlink())
                    self.assertFalse(link.exists())

    def test_update_migrates_old_manifest_without_links(self):
        self.install()
        links = self.target / '.omp/skills'
        for link in links.iterdir():
            if link.is_symlink():
                link.unlink()
        manifest = self.factory / '.install-manifest.json'
        data = json.loads(manifest.read_text())
        manifest.write_text(json.dumps({'version': 1, 'files': {
            name: value for name, value in data['files'].items() if not name.startswith('.omp/skills/')
        }}) + '\n')
        note = self.target / 'user-note.txt'
        note.write_text('user data\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_skill_link(SKILL.parent.name)
        self.assertEqual(note.read_text(), 'user data\n')
        self.assertEqual(json.loads(manifest.read_text())['version'], 1)

    def test_install_copies_required_assets_and_rerun_preserves_changes(self):
        self.install()
        modules = (Path('bin/factorylib') / path.relative_to(self.src('bin/factorylib'))
                   for path in self.src('bin/factorylib').rglob('*.py'))
        for path in (Path('bin/start-software-factory'), Path('bin/factory'),
                     Path('bin/factory-run-layout'), *modules,
                     Path('docs/factory-closure.md'), Path('docs/factory-records.md'),
                     Path('deploy/langfuse/compose.yml'), Path('deploy/omp/telemetry.yml'), Path('deploy/omp/fresh.yml'),
                     Path('extensions/factory-trace/index.ts'), SKILL):
            with self.subTest(path=path):
                self.assertEqual((self.factory / path).read_bytes(),
                                 (self.src(path)).read_bytes())
        for path in (POLICY, Path('obsidian-vault/docs/PROJECT-DOCS-GUIDE.md'),
                     Path('obsidian-vault/tickets-system/templates/ticket-template.md')):
            with self.subTest(path=path):
                self.assertEqual((self.target / path).read_bytes(),
                                 (self.src(path)).read_bytes())
        self.assertTrue((self.factory / '.install-manifest.json').is_file())
        self.assertTrue(os.access(self.factory / 'bin/install-software-factory', os.X_OK))
        owned = self.factory / SKILL
        owned.write_text('local changes\n')
        note = self.target / 'obsidian-vault/my project note.md'
        note.write_text('user data\n')
        before = self.files()
        self.command(self.installer, 'install', self.target)
        self.assertEqual(self.files(), before)

    def test_installed_wrapper_preserves_existing_skill_directories(self):
        self.install()
        state = self.root / 'state'
        config = state / 'software-factory/telemetry.env'
        config.parent.mkdir(parents=True)
        config.write_text(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT='http://localhost:3037/api/public/otel/v1/traces'\n"
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS='Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4'\n"
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL='http/protobuf'\n"
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT='full'\n"
            "OTEL_LOGS_EXPORTER='none'\n"
            "OTEL_METRICS_EXPORTER='none'\n"
        )
        config.chmod(0o600)
        existing = self.root / 'existing skills'
        existing.mkdir()
        stub_bin = self.root / 'stub bin'
        stub_bin.mkdir()
        omp = stub_bin / 'omp'
        omp.write_text(
            '#!/usr/bin/env python3\n'
            'import json, os, sys\n'
            'if sys.argv[1:] == ["config", "get", "skills.customDirectories", "--json"]:\n'
            '    print(json.dumps({"key": "skills.customDirectories", "value": [os.environ["EXISTING_SKILLS"]]}))\n'
            'else:\n'
            '    print(json.dumps(sys.argv[1:]))\n'
        )
        omp.chmod(0o755)
        # The extension checks for the dependency directory before invoking omp.
        (self.factory / 'extensions/factory-trace/node_modules/@opentelemetry/api').mkdir(parents=True)
        result = self.command(
            self.factory / 'bin/software-factory-omp', '--name', 'test invocation',
            env={'PATH': str(stub_bin) + os.pathsep + os.environ['PATH'],
                 'XDG_STATE_HOME': str(state), 'SOFTWARE_FACTORY_RUN_ID': 'a' * 32,
                 'SOFTWARE_FACTORY_TRACEPARENT': '', 'EXISTING_SKILLS': str(existing)},
        )
        self.assertEqual((self.factory / 'bin/factory-models.json').read_bytes(),
                         (self.src('bin/factory-models.json')).read_bytes())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = json.loads(result.stdout)
        self.assertIn('--model=openai-codex/gpt-6.2-sol', args)
        config_args = [arg.partition('=')[2] for arg in args if arg.startswith('--config=')]
        config_args.extend(args[i + 1] for i, arg in enumerate(args[:-1]) if arg == '--config')
        skill_configs = []
        for value in config_args:
            try:
                content = Path(value).read_text() if Path(value).is_file() else value
                skill_configs.append(json.loads(content))
            except (OSError, ValueError):
                continue
        self.assertTrue(
            any(config.get('skills', {}).get('customDirectories') ==
                [str(self.factory / 'skills/software-development'), str(existing)]
                for config in skill_configs if isinstance(config, dict)),
            args,
        )

    def test_update_adds_changes_and_removes_assets_without_touching_notes(self):
        self.install()
        note = self.target / 'obsidian-vault/my project note.md'
        note.write_text('user data\n')
        (self.src(SKILL)).write_text('updated skill\n')
        (self.src(REMOVED_SKILL)).unlink()
        new = SKILL.parent / 'new-reference.txt'
        (self.src(new)).write_text('new reference\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.factory / SKILL).read_text(), 'updated skill\n')
        self.assertFalse((self.factory / REMOVED_SKILL).exists())
        self.assertEqual((self.factory / new).read_text(), 'new reference\n')
        self.assertEqual(note.read_text(), 'user data\n')

    def test_update_refuses_modified_or_deleted_owned_files_atomically(self):
        for modification in ('modified', 'deleted'):
            with self.subTest(modification=modification):
                # Each case starts from a fresh installation and source snapshot.
                if self.factory.exists():
                    shutil.rmtree(self.target)
                    self.target.mkdir()
                (self.src(SKILL)).write_text('original skill\n')
                self.install()
                owned = self.factory / SKILL
                if modification == 'modified':
                    owned.write_text('local edit\n')
                else:
                    owned.unlink()
                (self.src(SKILL)).write_text('upstream edit\n')
                new = SKILL.parent / 'new-reference.txt'
                (self.src(new)).write_text('new reference\n')
                before = self.files()
                result = self.update()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                (self.src(new)).unlink()

    def test_update_refuses_collision_with_unowned_file_atomically(self):
        self.install()
        new = SKILL.parent / 'new-reference.txt'
        (self.factory / new).write_text('local data\n')
        (self.src(new)).write_text('upstream data\n')
        (self.src(SKILL)).write_text('upstream change\n')
        before = self.files()
        result = self.update()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_install_preserves_existing_vault_and_updates_other_assets(self):
        existing = self.target / POLICY
        existing.parent.mkdir(parents=True)
        existing.write_text('project policy\n')
        note = self.target / 'obsidian-vault/my project note.md'
        note.write_text('user data\n')
        self.install()
        self.assertEqual(existing.read_text(), 'project policy\n')
        self.assertTrue((self.target / 'obsidian-vault/tickets-system/templates/ticket-template.md').is_file())
        existing.write_text('edited project policy\n')
        (self.src(POLICY)).write_text('new upstream policy\n')
        (self.src(SKILL)).write_text('updated skill\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(existing.read_text(), 'edited project policy\n')
        self.assertEqual(note.read_text(), 'user data\n')
        self.assertEqual((self.factory / SKILL).read_text(), 'updated skill\n')

    def test_install_preserves_symlinked_existing_vault(self):
        vault = self.root / 'external vault'
        vault.mkdir()
        (vault / 'note.md').write_text('user data\n')
        (self.target / 'obsidian-vault').symlink_to(vault, target_is_directory=True)
        self.install()
        self.assertEqual((vault / 'note.md').read_text(), 'user data\n')
        self.assertEqual(sorted(p.name for p in vault.iterdir()), ['note.md'])
        self.assertTrue((self.factory / SKILL).is_file())

    def test_update_preserves_new_conflicting_vault_template(self):
        self.install()
        template = Path('obsidian-vault/tickets-system/templates/project-specific.md')
        (self.target / template).write_text('project template\n')
        (self.src(template)).write_text('upstream template\n')
        (self.src(SKILL)).write_text('updated skill\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.target / template).read_text(), 'project template\n')
        self.assertEqual((self.factory / SKILL).read_text(), 'updated skill\n')

    def test_install_preserves_unmanaged_factory_directory(self):
        self.factory.mkdir()
        local = self.factory / 'local-note'
        local.write_text('user data\n')
        result = self.command(self.installer, 'install', self.target)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(local.read_text(), 'user data\n')

    def test_reinstall_existing_factory_is_safe_noop(self):
        self.install()
        before = self.files()
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_reinstall_preserves_modified_managed_vault(self):
        self.install()
        existing = self.target / POLICY
        existing.write_text('edited project policy\n')
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Reconcile', result.stderr)
        self.assertEqual(existing.read_text(), 'edited project policy\n')

    def test_check_and_noninteractive_startup_do_not_apply_available_update(self):
        self.install()
        (self.src(SKILL)).write_text('upstream change\n')
        before = self.files()
        result = self.update('--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((result.stdout + result.stderr).strip())
        self.assertEqual(self.files(), before)
        result = self.update('--startup')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_launcher_focuses_factory_workspace(self):
        state = self.root / 'state'
        config_dir = state / 'software-factory'
        config_dir.mkdir(parents=True)
        (config_dir / 'langfuse.env').write_text(
            "LANGFUSE_INIT_PROJECT_PUBLIC_KEY='pub'\n"
            "LANGFUSE_INIT_PROJECT_SECRET_KEY='sec'\n"
        )
        (config_dir / 'telemetry.env').write_text(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT='http://localhost:3037/api/public/otel/v1/traces'\n"
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS='Authorization=Basic%20cHViOnNlYw==,x-langfuse-ingestion-version=4'\n"
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL='http/protobuf'\n"
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT='full'\n"
            "OTEL_LOGS_EXPORTER='none'\n"
            "OTEL_METRICS_EXPORTER='none'\n"
        )
        for path in config_dir.iterdir():
            path.chmod(0o600)
        log = self.root / 'herdr.log'
        stub_bin = self.root / 'stub bin'
        stub_bin.mkdir()
        for name, body in {
            'docker': '#!/bin/sh\nexit 0\n',
            'omp': '#!/bin/sh\nexit 0\n',
            'bun': '#!/bin/sh\nexit 0\n',
            'curl': '#!/bin/sh\nexit 0\n',
            'flock': '#!/bin/sh\nexit 0\n',
            'openssl': '#!/bin/sh\nprintf "%s" 0123456789abcdef0123456789abcdef\n',
            'jq': '#!/bin/sh\ncat >/dev/null\nprintf "%s" test:pane\n',  # reads its input, as jq does: no SIGPIPE race
            'herdr': f'''#!/bin/sh
printf '%s\n' "$*" >> "{log}"
case "$1 $2" in
  "workspace list") exit 0 ;;
  "workspace create") printf '%s\n' '{{"result":{{"root_pane":{{"pane_id":"test:pane"}}}}}}' ;;
esac
exit 0
''',
        }.items():
            script = stub_bin / name
            script.write_text(body)
            script.chmod(0o755)
        result = self.command(
            self.src('bin/start-software-factory'),
            env={'HOME': str(self.root), 'XDG_STATE_HOME': str(state),
                 'PATH': str(stub_bin) + os.pathsep + os.environ['PATH']},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = log.read_text().splitlines()
        self.assertIn('--focus', calls[1])
        self.assertNotIn('--no-focus', calls[1])
        self.assertIn('SOFTWARE_FACTORY_COMPONENT=factory_orchestrator', calls[1])

    def test_launcher_checks_updates_before_starting_factory(self):
        self.install()
        marker = self.root / 'update-checked'
        updater = self.factory / 'bin/install-software-factory'
        updater.write_text('#!/bin/sh\nprintf "%s" "$*" > "$UPDATE_MARKER"\n')
        updater.chmod(0o755)
        stub_bin = self.root / 'stub bin'
        stub_bin.mkdir()
        docker = stub_bin / 'docker'
        docker.write_text('#!/bin/sh\nexit 1\n')
        docker.chmod(0o755)
        result = self.command(
            self.factory / 'bin/start-software-factory',
            env={'PATH': str(stub_bin) + os.pathsep + os.environ['PATH'], 'UPDATE_MARKER': str(marker)},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_text(), 'update --startup')

    def test_interactive_startup_requires_consent_to_update(self):
        self.install()
        (self.src(SKILL)).write_text('updated skill\n')
        installed = self.factory / SKILL
        before = installed.read_text()
        for answer, expected_code, expected_content in (
            ('n\n', 0, before),
            ('y\n', 10, 'updated skill\n'),
        ):
            master, slave = pty.openpty()
            try:
                process = subprocess.Popen(
                    [str(self.factory / 'bin/install-software-factory'), 'update', '--startup',
                     '--source', str(self.source)],
                    stdin=slave, stdout=slave, stderr=slave,
                    env={**os.environ, 'HOME': str(self.root)},
                )
                os.close(slave)
                slave = -1
                os.write(master, answer.encode())
                self.assertEqual(process.wait(timeout=30), expected_code)
                self.assertEqual(installed.read_text(), expected_content)
            finally:
                os.close(master)
                if slave != -1:
                    os.close(slave)

    def test_noninteractive_startup_continues_when_network_is_unavailable(self):
        self.install()
        before = self.files()
        result = self.command(
            self.factory / 'bin/install-software-factory', 'update', '--startup',
            env={'https_proxy': 'http://127.0.0.1:1', 'HTTPS_PROXY': 'http://127.0.0.1:1',
                 'no_proxy': '', 'NO_PROXY': ''},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)


if __name__ == '__main__':
    unittest.main()
