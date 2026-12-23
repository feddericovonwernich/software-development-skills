#!/usr/bin/env python3
"""The installed launcher: workspace focus, telemetry and update checks at startup."""
import hashlib
import json
import os
import pty
import re
import shlex
import subprocess
import unittest

from support.cli import project
from support.install import InstallFixture, SKILL, start_factory


class InstallLauncherTest(InstallFixture):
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

    def launch(self, *args, cwd=None):
        """Run the launcher against stubbed tools; its result and the Herdr calls it made."""
        return start_factory(self.src('bin/start-software-factory'), self.root, *args, cwd=cwd)

    def test_launcher_focuses_factory_workspace(self):
        result, calls = self.launch()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('--focus', calls[1])
        self.assertNotIn('--no-focus', calls[1])
        self.assertIn('SOFTWARE_FACTORY_COMPONENT=factory_orchestrator', calls[1])

        self.assertIn('SOFTWARE_FACTORY_RUN_ID=0123456789abcdef0123456789abcdef', calls[1])
        self.assertNotIn('never run journal init', ' '.join(shlex.split(calls[2])))
        # A checkout with no project key leaves the coordinator unnamed under the plain label (ADR-044).
        self.assertIn('--label Software Factory --env', calls[1])
        self.assertFalse([call for call in calls if call.startswith('agent')])

    def test_a_factory_in_a_container_uses_the_langfuse_its_container_forwards(self):
        # ADR-042: the host prepares Langfuse, and its database passwords never enter the container.
        launcher = self.src('bin/start-software-factory')
        identity = self.root / 'identity'
        launcher.write_text(launcher.read_text().replace('/run/software-factory/identity', f'"{identity}"'))
        self.launch()
        docker = self.root / 'docker.log'
        self.assertIn('compose', docker.read_text())
        identity.write_text('0000000a/start\n')
        self.logins(models={}, warnings=[])
        step = 'on the host, run factory-sandbox telemetry'
        # A copied volume holds the credentials of the original, and Langfuse accepts them.
        for missing, held, reason in (((), 'factory-0000000a', None), (('langfuse.env',), 'factory-0000000a', None),
                                      (('langfuse.env',), 'factory-0000000b', "another factory's project: " + step),
                                      (('langfuse.env',), 'software-factory', "another factory's project: " + step),
                                      (('langfuse.env', 'telemetry.env'), 'factory-0000000a', step)):
            with self.subTest(missing=missing, held=held):
                docker.unlink(missing_ok=True)
                result, calls = start_factory(launcher, self.root, without=missing, env=dict(LANGFUSE_PROJECT=held))
                self.assertEqual(result.returncode, 1 if reason else 0, result.stdout + result.stderr)
                self.assertIn(reason or '', result.stderr)
                self.assertEqual(any(call.startswith('workspace create') for call in calls), not reason)
                self.assertNotIn('compose', docker.read_text())
        # Bash prints the line it cannot read, which in the second holds the credentials, and in the third all it exports.
        for damaged in (('http/protobuf', 'grpc'), ("version=4'", "version=4')"),
                        ("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL='http/protobuf'", 'export OTEL_EXPORTER_OTLP_TRACES_HEADERS\nexport')):
            with self.subTest(damaged=damaged):
                result, _ = start_factory(launcher, self.root, env=dict(LANGFUSE_PROJECT='factory-0000000a'), damaged=damaged)
                self.assertIn(f'Invalid telemetry configuration: {step} with this container and --replace', result.stderr)
                self.assertFalse('cHViOnNlYw' in result.stdout + result.stderr)  # a failure must not print what Bash did

    def logins(self, **data):
        """The answer of the CLI about the logins of a factory in a container; without data it refuses."""
        cli = self.src('bin/factory')
        real = cli.with_name('factory-real')
        if not real.exists():
            cli.rename(real)
        answer = dict(ok=bool(data), violations=[] if data else [dict(message='use factory-sandbox login')], data=data)
        cli.write_text(f"#!/bin/sh\nif [ \"$2\" = logins ]; then echo '{json.dumps(answer)}'; exit {0 if data else 1}; fi\n"
                       'exec "$(dirname "$0")/factory-real" "$@"\n')
        cli.chmod(0o755)

    def test_a_factory_in_a_container_starts_no_lane_without_its_logins(self):
        launcher = self.src('bin/start-software-factory')
        identity = self.root / 'identity'
        launcher.write_text(launcher.read_text().replace('/run/software-factory/identity', f'"{identity}"'))
        self.logins()
        self.assertEqual(self.launch()[0].returncode, 0)  # Outside a container nothing asks.
        identity.write_text('0000000a/start\n')
        result, calls = start_factory(launcher, self.root, env=dict(LANGFUSE_PROJECT='factory-0000000a'))
        self.assertEqual((result.returncode, calls), (1, []))
        self.assertIn('use factory-sandbox login', result.stderr)
        self.logins(models={}, warnings=['the token is 340 days old'])
        result, calls = start_factory(launcher, self.root, env=dict(LANGFUSE_PROJECT='factory-0000000a'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('software-factory: the token is 340 days old', result.stderr)
        self.assertTrue([call for call in calls if call.startswith('workspace create')])

    def test_herdr_receives_none_of_langfuse_s_settings(self):
        secret = 'inherited-secret'
        result, calls = start_factory(self.src('bin/start-software-factory'), self.root,
                                      env=dict(POSTGRES_PASSWORD=secret, NEXTAUTH_SECRET=secret,
                                               LANGFUSE_INIT_PROJECT_SECRET_KEY=secret, HERDR_STOPPED='1'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'herdr.env').read_text(), '')  # the names of the variables with that value
        # Its server outlives the start, so it must not keep the lock of the next one either.
        self.assertIn('server', calls)
        self.assertNotIn('server holds the launch lock', calls)

    def test_the_coordinator_is_named_after_its_project(self):
        # ADR-044: the workspace label and the coordinator's Herdr name come from the planning checkout's key.
        planning = self.root / 'planning'
        project(planning)
        result, calls = self.launch(cwd=planning)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        create, = [call for call in calls if call.startswith('workspace create')]
        self.assertIn('--label Software Factory - DEM --env', create)
        # Then the launcher attaches to Herdr, with no arguments.
        self.assertEqual(calls[-3:], ['agent get dem-factory', 'agent rename test:pane dem-factory', ''])

    def test_inside_herdr_it_says_where_the_coordinator_is_and_opens_no_second_one(self):
        launcher = self.src('bin/start-software-factory')
        result, calls = start_factory(launcher, self.root, env=dict(HERDR_ENV='1'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('launched in this Herdr, in pane test:pane of the workspace "Software Factory"', result.stdout)
        self.assertTrue(calls[-1].startswith('pane run test:pane'), calls)
        result, calls = start_factory(launcher, self.root)
        self.assertEqual((result.returncode, result.stdout, calls[-1]), (0, '', ''))

    def test_a_fresh_coordinator_resumes_an_existing_run(self):
        # A fresh session reconciles the run whose journal pins its tickets, never another run (ADR-036).
        run = 'f' * 32
        planning = self.root / 'planning'
        journal = planning / '.sdlc/orchestrations' / run / 'factory/factory-run.md'
        journal.parent.mkdir(parents=True)
        refusals = {('--resume-run', run): 'No coordinator journal', ('--resume-run', 'F' * 32): 'hexadecimal',
                    ('--resume-run', '../x'): 'Invalid path component', ('--resume-run',): 'Usage', ('--run', run): 'Usage'}
        for args, reason in refusals.items():
            result, calls = self.launch(*args, cwd=planning)
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn(reason, result.stderr, args)
            self.assertFalse([call for call in calls if call.startswith('workspace create')], args)
        journal.write_text('')  # Not a journal: refused before any workspace exists.
        result, calls = self.launch('--resume-run', run, cwd=planning)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse([call for call in calls if call.startswith('workspace create')])
        journal.write_text(f'---\njournal: factory-v1\nrun: {run}\nfactory_run: {journal}\nattempts: []\n---\n'
                           'Deliver the run summary.\n')
        result, calls = self.launch('--resume-run', run, cwd=planning)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        create, = [call for call in calls if call.startswith('workspace create')]
        self.assertIn(f'SOFTWARE_FACTORY_RUN_ID={run}', create)
        self.assertIn(f'--cwd {planning}', create)
        self.assertIn('never run journal init', ' '.join(shlex.split(next(c for c in calls if c.startswith('pane run')))))

    def test_startup_names_what_an_old_model_map_lacks(self):
        # A customized map from before ADR-034 has no reviewer seats; a mixed map no target for Claude Code.
        self.install()
        stub_bin = self.root / 'stub bin'
        stub_bin.mkdir()
        for name in ('docker', 'herdr', 'bun', 'openssl', 'curl', 'flock', 'jq', 'omp', 'claude'):
            (stub_bin / name).write_text('#!/bin/sh\nexit 0\n')
            (stub_bin / name).chmod(0o755)
        models = self.factory / 'bin/factory-models.json'
        shipped = json.loads(models.read_text())
        old = {seat: 'openai-codex/gpt-6-luna' for seat in ('factoryOrchestrator', 'ticketOrchestrator',
                                                             'architecture', 'worker')}
        mixed = dict(shipped, retryUpgradeModel={'omp': 'openai-codex/gpt-6.2-sol'})
        for name, value, reason in (('old', dict(old, retryUpgradeModel='openai-codex/gpt-6.2-sol'),
                                     'Missing model for architectureReviewerA'),
                                    ('mixed', mixed, 'claude')):
            with self.subTest(name):
                models.write_text(json.dumps(value))
                result = self.command(self.factory / 'bin/start-software-factory',
                                      env={'SOFTWARE_FACTORY_UPDATED': '1',
                                           'PATH': str(stub_bin) + os.pathsep + os.environ['PATH']})
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertNotIn('Traceback', result.stderr)
        # A CLI that fails before answering keeps its own diagnostic, and the map is not blamed.
        factory = self.factory / 'bin/factory'
        factory.write_text('#!/bin/sh\necho "factory: install PyYAML" >&2\nexit 1\n')
        result = self.command(self.factory / 'bin/start-software-factory',
                              env={'SOFTWARE_FACTORY_UPDATED': '1', 'PATH': str(stub_bin) + os.pathsep + os.environ['PATH']})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('factory: install PyYAML', result.stderr)
        self.assertIn('factory runtime harnesses failed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('Invalid bin/factory-models.json', result.stderr)

    def test_launcher_checks_updates_before_starting_factory(self):
        self.install()
        marker = self.root / 'update-checked'
        updater = self.factory / 'bin/install-software-factory'
        updater.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$UPDATE_MARKER"\n')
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
        self.assertEqual(marker.read_text().splitlines(), ['update --startup', 'check-guides'])

    def test_an_older_updater_leaves_guides_for_the_next_update(self):
        # An updater from before the guides were split (#163) knows only two guide names.
        self.install()
        old = ('docs/factory-closure.md', 'docs/factory-records.md')
        updater = self.factory / 'bin/install-software-factory'
        text = re.sub(r'GUIDES = \{.*?\n\}', 'GUIDES = {%s}' % ', '.join(f'"{g}"' for g in old),
                      updater.read_text(), count=1, flags=re.S)
        updater.write_text(text)
        manifest = self.factory / '.install-manifest.json'
        installed = json.loads(manifest.read_text())
        installed['files']['.software-factory/bin/install-software-factory']['sha256'] = \
            hashlib.sha256(text.encode()).hexdigest()
        for guide in list((self.factory / 'docs').rglob('*.md')):
            name = guide.relative_to(self.factory).as_posix()
            if name not in old:
                del installed['files']['.software-factory/' + name]
                guide.unlink()
        manifest.write_text(json.dumps(installed))

        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(updater.read_bytes(), self.src('bin/install-software-factory').read_bytes())
        check = self.command(updater, 'check-guides')
        self.assertEqual(check.returncode, 1)
        self.assertIn('not installed yet; run ' + shlex.quote(str(updater)) + ' update again', check.stderr)
        self.assertIn('docs/README.md', check.stderr)
        start = self.command(self.factory / 'bin/start-software-factory', env={'SOFTWARE_FACTORY_UPDATED': '1'})
        self.assertEqual(start.returncode, 1)
        self.assertIn('lacks guides its skills link to', start.stderr)

        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.command(updater, 'check-guides').returncode, 0)
        for guide in self.src('docs').rglob('*.md'):
            self.assertEqual((self.factory / 'docs' / guide.relative_to(self.src('docs'))).read_bytes(),
                             guide.read_bytes())

    def test_a_deleted_guide_or_a_foreign_file_needs_more_than_an_update(self):
        self.install()
        updater = self.factory / 'bin/install-software-factory'
        self.assertEqual(self.command(updater, 'check-guides').returncode, 0)
        (self.factory / 'docs/worker.md').unlink()
        check = self.command(updater, 'check-guides')
        self.assertEqual(check.returncode, 1)
        self.assertIn('deleted or changed; restore them from the installed release before updating: docs/worker.md',
                      check.stderr)
        self.assertNotEqual(self.update().returncode, 0)

        manifest = self.factory / '.install-manifest.json'
        installed = json.loads(manifest.read_text())
        del installed['files']['.software-factory/docs/worker.md']
        manifest.write_text(json.dumps(installed))
        (self.factory / 'docs/worker.md').write_text('a local note\n')
        check = self.command(updater, 'check-guides')
        self.assertIn('unmanaged files sit where they go; move them aside', check.stderr)
        self.assertNotIn('not installed yet', check.stderr)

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
        # A gh that cannot reach GitHub. The real gh would write its own state under HOME, which is
        # the test's temporary folder, and could race the folder's cleanup.
        stub = self.root / 'offline bin'
        stub.mkdir()
        (stub / 'gh').write_text('#!/bin/sh\necho "error connecting to api.github.com" >&2\nexit 1\n')
        (stub / 'gh').chmod(0o755)
        result = self.command(
            self.factory / 'bin/install-software-factory', 'update', '--startup',
            env={'PATH': f"{stub}{os.pathsep}{os.environ['PATH']}"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('update check unavailable', result.stderr)
        self.assertEqual(self.files(), before)


if __name__ == '__main__':
    unittest.main()
