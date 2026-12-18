#!/usr/bin/env python3
"""Skill links: installs and updates link every factory skill, and refuse to clobber what they do not own."""
import json
import os
from pathlib import Path
import shutil
import unittest

from guards.rules.tests import process_policy
from support.install import InstallFixture, REMOVED_SKILL, SKILL


class InstallSkillTest(InstallFixture):
    def test_install_creates_relative_links_for_all_factory_skills(self):
        self.install()
        skills = self.src('skills/software-development')
        names = {p.parent.name for p in skills.glob('*/SKILL.md')}
        self.assertTrue(names)
        for name in names:
            with self.subTest(name=name):
                self.assert_skill_link(name)

    def test_install_links_every_factory_skill_for_claude_code_lanes_too(self):
        # ADR-030: a Claude Code lane discovers the project's skills in .claude/skills, as OMP does in .omp/skills.
        self.install()
        names = {p.parent.name for p in self.src('skills/software-development').glob('*/SKILL.md')}
        self.assertEqual({p.name for p in (self.target / '.claude/skills').iterdir()}, names)
        for name in names:
            with self.subTest(name=name):
                self.assert_skill_link(name, '.claude')
        manifest = json.loads((self.factory / '.install-manifest.json').read_text())['files']
        for name in names:
            self.assertEqual(manifest[f'.claude/skills/{name}'], {'target': f'../../.software-factory/skills/software-development/{name}'})
        removed = REMOVED_SKILL.parent
        shutil.rmtree(self.src(removed))
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.lexists(self.target / '.claude/skills' / removed.name))
        # A user's own .claude/skills entry of a factory skill's name is never replaced.
        shutil.rmtree(self.target)
        self.target.mkdir()
        (self.target / '.claude/skills' / SKILL.parent.name).mkdir(parents=True)
        result = self.command(self.installer, 'install', self.target)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.lexists(self.target / '.omp'))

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
        orchestrator = json.loads(self.src('bin/factory-models.json').read_text())['factoryOrchestrator']
        self.assertIn('--model=' + orchestrator, args)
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


if __name__ == '__main__':
    unittest.main()
