#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import pty
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SKILL = Path('skills/software-development/software-factory-orchestrator/SKILL.md')
REMOVED_SKILL = Path('skills/software-development/development-log-maintenance/SKILL.md')
POLICY = Path('obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md')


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
        self.installer = self.source / 'bin/install-software-factory'

    def command(self, script, *args, env=None):
        return subprocess.run(
            [str(script), *map(str, args)], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=30, env={**os.environ, 'HOME': str(self.root), **(env or {})},
        )

    def install(self):
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def update(self, *args):
        return self.command(self.factory / 'bin/install-software-factory',
                            'update', *args, '--source', self.source)

    def files(self):
        return {p.relative_to(self.target): p.read_bytes()
                for p in self.target.rglob('*') if p.is_file()}

    def test_install_copies_required_assets_and_rerun_preserves_changes(self):
        self.install()
        for path in (Path('bin/start-software-factory'),
                     Path('deploy/langfuse/compose.yml'),
                     Path('extensions/factory-trace/index.ts'), SKILL):
            with self.subTest(path=path):
                self.assertEqual((self.factory / path).read_bytes(),
                                 (self.source / path).read_bytes())
        for path in (POLICY, Path('obsidian-vault/docs/PROJECT-DOCS-GUIDE.md'),
                     Path('obsidian-vault/tickets-system/templates/ticket-template.md')):
            with self.subTest(path=path):
                self.assertEqual((self.target / path).read_bytes(),
                                 (self.source / path).read_bytes())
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
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = json.loads(result.stdout)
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
        (self.source / SKILL).write_text('updated skill\n')
        (self.source / REMOVED_SKILL).unlink()
        new = SKILL.parent / 'new-reference.txt'
        (self.source / new).write_text('new reference\n')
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
                (self.source / SKILL).write_text('original skill\n')
                self.install()
                owned = self.factory / SKILL
                if modification == 'modified':
                    owned.write_text('local edit\n')
                else:
                    owned.unlink()
                (self.source / SKILL).write_text('upstream edit\n')
                new = SKILL.parent / 'new-reference.txt'
                (self.source / new).write_text('new reference\n')
                before = self.files()
                result = self.update()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                (self.source / new).unlink()

    def test_update_refuses_collision_with_unowned_file_atomically(self):
        self.install()
        new = SKILL.parent / 'new-reference.txt'
        (self.factory / new).write_text('local data\n')
        (self.source / new).write_text('upstream data\n')
        (self.source / SKILL).write_text('upstream change\n')
        before = self.files()
        result = self.update()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_install_refuses_collision_with_existing_policy_atomically(self):
        existing = self.target / POLICY
        existing.parent.mkdir(parents=True)
        existing.write_text('project policy\n')
        before = self.files()
        result = self.command(self.installer, 'install', self.target)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_check_and_noninteractive_startup_do_not_apply_available_update(self):
        self.install()
        (self.source / SKILL).write_text('upstream change\n')
        before = self.files()
        result = self.update('--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((result.stdout + result.stderr).strip())
        self.assertEqual(self.files(), before)
        result = self.update('--startup')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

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
        (self.source / SKILL).write_text('updated skill\n')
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
