"""The lane launchers (ADR-030): software-factory-lane execs the launcher of the harness the CLI resolves, and
software-factory-claude starts Claude Code with the lane's pins, files, tools and isolation, on fresh launch and
on resume. Each test runs a copy of the checkout whose model map it chooses, with `claude` stubbed on PATH."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from support import ROOT
from support.claude import REFUSED_TOKENS, TOKEN

SESSION = '11111111-2222-4333-8444-555555555555'
CLAUDE_MAP = {'factoryOrchestrator': {'harness': 'claude', 'model': 'claude-opus-5-5'},
              'ticketOrchestrator': {'harness': 'claude', 'model': 'claude-sonnet-5-5'},
              'architecture': 'openai-codex/gpt-6.1-terra',
              'architectureReviewerA': {'harness': 'claude', 'model': 'claude-opus-5-5'},
              'architectureReviewerB': 'openai-codex/gpt-6.2-sol',
              'worker': {'harness': 'claude', 'model': 'claude-haiku-5-5'},
              'reviewerA': 'openai-codex/gpt-6.1-terra',
              'reviewerB': {'harness': 'claude', 'model': 'claude-haiku-5-5'},
              'retryUpgradeModel': 'openai-codex/gpt-6.2-sol'}
# What the stubs print: their arguments and the lane environment they were given.
# The factory's telemetry configuration as `factory telemetry` setup writes it (the credentials are a placeholder).
TELEMETRY = ('export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://localhost:3037/api/public/otel/v1/traces\n'
             'export OTEL_EXPORTER_OTLP_TRACES_HEADERS=Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4\n'
             'export OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf\n'
             'export OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=full\n'
             'export OTEL_LOGS_EXPORTER=none\nexport OTEL_METRICS_EXPORTER=none\n')
ECHO = ('#!/usr/bin/env python3\nimport json, os, sys\n'
        'print(json.dumps([{name!r}, sys.argv[1:], {{k: v for k, v in os.environ.items() '
        "if k.startswith(('SOFTWARE_FACTORY_', 'OTEL_', 'ENABLE_TOOL_SEARCH', 'CLAUDE_CODE_', 'ANTHROPIC_', 'TRACE'))}}]))\n")


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # A checkout of the programs and the extension, without dependencies, beside its own resources.
        self.src = self.tmp / 'checkout/src'
        shutil.copytree(ROOT / 'src/bin', self.src / 'bin', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'src/extensions/factory-trace', self.src / 'extensions/factory-trace',
                        ignore=shutil.ignore_patterns('node_modules', '*.test.ts'))
        (self.src / 'extensions/factory-trace/node_modules/@opentelemetry/api').mkdir(parents=True)
        (self.tmp / 'checkout/resources').mkdir()
        self.models(CLAUDE_MAP)
        stubs = self.tmp / 'stubs'
        stubs.mkdir()
        self.stub(stubs / 'claude', 'claude')
        # The lane's socket lives here; a Unix socket path is short.
        self.runtime = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp', prefix='sfl-')))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('SOFTWARE_FACTORY_', 'OTEL_', 'CLAUDE_'))}
        self.env.update(HOME=str(self.tmp), XDG_STATE_HOME=str(self.tmp / 'state'), XDG_RUNTIME_DIR=str(self.runtime),
                        PATH=f"{stubs}:{os.environ['PATH']}", SOFTWARE_FACTORY_RUN_ID='a' * 32,
                        OTEL_EXPORTER_OTLP_ENDPOINT='inherited-must-not-leak', TRACEPARENT='inherited-must-not-leak')
        self.telemetry = self.tmp / 'state/software-factory/telemetry.env'
        self.telemetry.parent.mkdir(parents=True)
        self.telemetry.write_text(TELEMETRY)
        self.telemetry.chmod(0o600)

    def models(self, models):
        (self.tmp / 'checkout/resources/factory-models.json').write_text(json.dumps(models))

    def stub(self, path, name):
        path.write_text(ECHO.format(name=name))
        path.chmod(0o755)

    def launch(self, program, *args, **env):
        with subprocess.Popen([str(self.src / 'bin' / program), *args], env={**self.env, **env},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            self.pid = process.pid
            out, err = process.communicate()
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    def claude(self, *args, **env):
        done = self.launch('software-factory-claude', *args, **env)
        self.assertEqual(done.returncode, 0, done.stderr)
        name, argv, environment = json.loads(done.stdout)
        self.assertEqual(name, 'claude')
        return argv, environment

    def files(self, argv):
        settings = argv[argv.index('--settings') + 1]
        mcp = next(arg for arg in argv if arg.startswith('--mcp-config='))[len('--mcp-config='):]
        return json.loads(Path(settings).read_text()), json.loads(Path(mcp).read_text())['mcpServers']['factory']

    def test_the_lane_execs_the_launcher_of_the_seat_s_harness_with_the_same_arguments(self):
        for harness in ('omp', 'claude'):
            self.stub(self.src / f'bin/software-factory-{harness}', harness)
        self.models({**CLAUDE_MAP, 'worker': 'openai-codex/gpt-6-luna'})
        for component, gate, review, harness in (
                ('factory_orchestrator', '', '', 'claude'), ('ticket_orchestrator', '', '', 'claude'),
                ('worker', 'code', 'contextual', 'omp'), ('worker', 'architecture', '', 'omp'),
                # Reviewers have their own seats: here architecture Reviewer A and Reviewer B of the other gates
                # are on Claude Code, their partners on OMP.
                ('worker', 'architecture', 'contextual', 'claude'), ('worker', 'architecture', 'fresh', 'omp'),
                ('worker', 'code', 'fresh', 'claude'), ('worker', 'tests', 'independent', 'omp')):
            with self.subTest(component=component, gate=gate, review=review):
                done = self.launch('software-factory-lane', '--session-id=x', '--', 'message',
                                   SOFTWARE_FACTORY_COMPONENT=component, SOFTWARE_FACTORY_GATE=gate,
                                   SOFTWARE_FACTORY_REVIEW_MODE=review)
                self.assertEqual(done.returncode, 0, done.stderr)
                name, argv, environment = json.loads(done.stdout)
                self.assertEqual((name, argv), (harness, ['--session-id=x', '--', 'message']))
                self.assertEqual(environment['SOFTWARE_FACTORY_HARNESS'], harness)
        # A launcher's pin wins: a resumed session stays on its harness, or the lane refuses.
        done = self.launch('software-factory-lane', SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_HARNESS='claude')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('worker runs on omp in bin/factory-models.json, not on claude', done.stderr)
        # An explicit model must run on the lane's harness.
        done = self.launch('software-factory-lane', '--model=openai-codex/gpt-6.2-sol')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('cannot run on claude', done.stderr)
        self.assertEqual(done.stdout, '')

    def token(self, text=f'{TOKEN}\n2026-12-22\n', mode=0o600):
        path = self.tmp / '.config/software-factory/claude.token'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def test_claude_code_gets_the_token_of_the_factory_and_in_a_container_never_runs_without_one(self):
        self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', self.claude()[1])
        path = self.token()
        argv, environment = self.claude()
        self.assertEqual(environment['CLAUDE_CODE_OAUTH_TOKEN'], TOKEN)
        self.assertNotIn(TOKEN, ' '.join(argv))

        def refused():
            done = self.launch('software-factory-claude')
            self.assertEqual((done.returncode, done.stdout), (1, ''))
            self.assertIn('use factory-sandbox login', done.stderr)
            self.assertFalse(TOKEN in done.stderr)

        for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_USE_ANTHROPIC_AWS'):  # Claude Code would prefer it.
            self.assertNotIn(name, self.claude(**{name: 'inherited'})[1])
        for text, mode in REFUSED_TOKENS:
            with self.subTest(text=text, mode=mode):
                path = self.token(text, mode)
                refused()
        path = self.token()
        path.rename(path.with_name('moved'))
        path.symlink_to(path.with_name('moved'))
        refused()
        path.unlink()
        launcher, identity = self.src / 'bin/software-factory-claude', self.tmp / 'identity'
        launcher.write_text(launcher.read_text().replace('/run/software-factory/identity', str(identity)))
        self.claude()
        identity.write_text(f'{SESSION}/{SESSION}\n')
        refused()

    def test_only_in_a_container_does_the_launcher_trust_the_repository_of_the_lane(self):
        # ADR-042: nobody is there to answer Claude Code's question. On the owner's own machine it stays theirs.
        project, worktree, config = self.tmp / 'project', self.tmp / 'ticket', self.tmp / '.claude.json'
        git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@localhost', '-C']
        for command in (['git', 'init', '-q', project], [*git, project, 'commit', '-q', '--allow-empty', '-m', 'x'],
                        [*git, project, 'worktree', 'add', '-q', worktree]):
            subprocess.run(command, check=True, capture_output=True)
        launcher = [str(self.src / 'bin/software-factory-claude')]
        identity = self.tmp / 'identity'
        for program in ('software-factory-claude', 'factorylib/runtime/_herdr.py'):
            path = self.src / 'bin' / program
            path.write_text(path.read_text().replace('/run/software-factory/identity', str(identity)))

        def start(folder):
            return subprocess.run(launcher, env=self.env, cwd=folder, capture_output=True, text=True)

        self.assertEqual(start(worktree).returncode, 0)
        self.assertFalse(config.exists())
        identity.write_text(f'{SESSION}/{SESSION}\n')
        self.token()
        config.write_text(json.dumps({'numStartups': 3, 'projects': {'/other': {'hasTrustDialogAccepted': False}}}))
        started = start(worktree)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(json.loads(config.read_text()), {
            'numStartups': 3, 'hasCompletedOnboarding': True,
            'projects': {'/other': {'hasTrustDialogAccepted': False}, str(project.resolve()): {'hasTrustDialogAccepted': True}}})
        before = config.stat()
        self.assertEqual(start(project).returncode, 0)
        self.assertEqual((config.stat().st_ino, config.stat().st_mode & 0o777), (before.st_ino, 0o600))
        for folder in (self.tmp, self.src):  # Outside Git, and the home as a repository.
            with self.subTest(folder):
                self.assertEqual((start(folder).returncode, config.stat().st_ino), (1, before.st_ino))
                subprocess.run(['git', 'init', '-q', self.tmp], check=True)
        for damaged in ('{', '[]', '{"projects": []}'):
            with self.subTest(damaged):
                config.write_text(damaged)
                refused = start(project)
                self.assertEqual((refused.returncode, refused.stdout, config.read_text()), (1, '', damaged))
                self.assertIn('is damaged', refused.stderr)
        self.assertEqual([path.name for path in self.tmp.glob('.claude.json*')], ['.claude.json'])

    def test_the_factory_orchestrator_starts_isolated_with_its_hooks_lane_host_and_owner_session(self):
        argv, env = self.claude('--append-system-prompt', 'Use the skill.')
        session = argv[argv.index('--session-id') + 1]
        lanes = self.runtime / 'software-factory-lanes'
        self.assertEqual(argv, [
            '--model', 'claude-opus-5-5', '--settings', f'{lanes}/{session}.settings.json',
            f'--mcp-config={lanes}/{session}.mcp.json', '--strict-mcp-config', '--setting-sources', 'project', '--no-chrome',
            '--tools=Read,Write,Edit,MultiEdit,NotebookEdit,Bash,Glob,Grep,AskUserQuestion,TodoWrite,Agent,Task,WebSearch,WebFetch,Skill',
            '--allowedTools=Read,Write,Edit,MultiEdit,NotebookEdit,Bash,Glob,Grep,AskUserQuestion,TodoWrite,Agent,Task,WebSearch,WebFetch,Skill,mcp__factory',
            '--permission-mode', 'dontAsk', '--session-id', session, '--append-system-prompt=Use the skill.'])
        self.assertEqual(env['SOFTWARE_FACTORY_HARNESS'], 'claude')
        self.assertEqual(env['SOFTWARE_FACTORY_STARTUP_MODEL'], 'anthropic/claude-opus-5-5')
        self.assertEqual(env['SOFTWARE_FACTORY_OWNER_SESSION_ID'], session)
        # The launcher became the harness: the process it recorded for the scheduling lock is the harness's.
        self.assertEqual(json.loads(env['SOFTWARE_FACTORY_OWNER_PROCESS'])['pid'], self.pid)
        self.assertEqual(env['ENABLE_TOOL_SEARCH'], 'false')
        self.assertEqual(env['SOFTWARE_FACTORY_EXECUTION_PROTOCOL'], '1')
        # The resource attributes are OMP's.
        self.assertEqual(env['OTEL_RESOURCE_ATTRIBUTES'], 'langfuse.trace.metadata.factory_run_id=' + 'a' * 32 +
                         ',software_factory.schema_version=1,software_factory.component=factory_orchestrator'
                         ',software_factory.factory_build=unknown,software_factory.source_revision=unknown')
        settings, server = self.files(argv)
        # Its lane host exports the factory's spans with them, in its own environment (ADR-031).
        self.assertEqual(server['env'], {'SOFTWARE_FACTORY_TRACE_ENDPOINT': 'http://localhost:3037/api/public/otel/v1/traces',
                                         'SOFTWARE_FACTORY_TRACE_HEADERS': 'Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4',
                                         'SOFTWARE_FACTORY_TRACE_RESOURCE': env['OTEL_RESOURCE_ATTRIBUTES']})
        self.assertEqual(sorted(settings['hooks']), ['PostToolUse', 'PreToolUse', 'SessionEnd', 'SessionStart', 'Stop',
                                                     'UserPromptSubmit'])
        self.assertEqual(server['args'][-2:], ['--wake', 'pane'])
        self.assertEqual(oct(lanes.stat().st_mode & 0o777), '0o700')

    def test_claude_code_exports_its_spans_with_the_factory_s_validated_telemetry_configuration(self):
        _, env = self.claude(SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_GATE='code',
                             SOFTWARE_FACTORY_ASSIGNMENT_ID='a-1', SOFTWARE_FACTORY_ATTEMPT='2',
                             SOFTWARE_FACTORY_TRACEPARENT='00-' + '1' * 32 + '-' + '2' * 16 + '-01')
        self.assertEqual({key: value for key, value in env.items() if key.startswith(('OTEL_', 'CLAUDE_CODE_', 'TRACE'))}, {
            'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': 'http://localhost:3037/api/public/otel/v1/traces',
            'OTEL_EXPORTER_OTLP_TRACES_HEADERS': 'Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4',
            'OTEL_EXPORTER_OTLP_TRACES_PROTOCOL': 'http/protobuf',
            'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT': 'full',
            'OTEL_LOGS_EXPORTER': 'none', 'OTEL_METRICS_EXPORTER': 'none',
            'OTEL_SDK_DISABLED': 'false', 'OTEL_TRACES_EXPORTER': 'otlp', 'OTEL_TRACES_SAMPLER': 'always_on',
            'CLAUDE_CODE_ENABLE_TELEMETRY': '1', 'CLAUDE_CODE_ENHANCED_TELEMETRY_BETA': '1',
            'OTEL_LOG_USER_PROMPTS': '1', 'OTEL_LOG_TOOL_DETAILS': '1',
            'OTEL_RESOURCE_ATTRIBUTES': 'langfuse.trace.metadata.factory_run_id=' + 'a' * 32 +
            ',software_factory.schema_version=1,software_factory.component=worker,software_factory.assignment_id=a-1'
            ',software_factory.attempt=2,software_factory.factory_build=unknown,software_factory.source_revision=unknown'})
        # Interactive Claude Code ignores TRACEPARENT; an inherited one is dropped, and the lane's own stays the factory's.
        self.assertEqual(env['SOFTWARE_FACTORY_TRACEPARENT'], '00-' + '1' * 32 + '-' + '2' * 16 + '-01')

    def test_a_missing_or_invalid_telemetry_configuration_fails_closed_without_secrets(self):
        valid = TELEMETRY
        for content, mode in ((valid, 0o644), (valid.replace('3037', '3038'), 0o600),
                              (valid.replace('=full', '=none'), 0o600), (valid.replace('Basic%20c2VjcmV0,', ''), 0o600),
                              (valid.replace(',x-langfuse-ingestion-version=4', ''), 0o600),
                              (valid.replace('OTEL_METRICS_EXPORTER=none', 'OTEL_METRICS_EXPORTER=otlp'), 0o600), (None, 0)):
            with self.subTest(content=content, mode=mode):
                if content is None:
                    self.telemetry.unlink()
                else:
                    self.telemetry.write_text(content)
                    self.telemetry.chmod(mode)
                done = self.launch('software-factory-claude')
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stderr, 'software-factory-claude: telemetry configuration unavailable or invalid\n')
                self.assertEqual(done.stdout, '')

    def test_architecture_reviewer_a_starts_on_its_own_seat(self):
        argv, env = self.claude(f'--session-id={SESSION}', SOFTWARE_FACTORY_COMPONENT='worker',
                                SOFTWARE_FACTORY_GATE='architecture', SOFTWARE_FACTORY_REVIEW_MODE='contextual',
                                SOFTWARE_FACTORY_DISPATCH='/run/dispatch.md')
        self.assertEqual(argv[:2], ['--model', 'claude-opus-5-5'])
        self.assertEqual(env['SOFTWARE_FACTORY_STARTUP_MODEL'], 'anthropic/claude-opus-5-5')
        # The architect itself runs on the architecture seat, which this map puts on OMP.
        done = self.launch('software-factory-claude', SOFTWARE_FACTORY_COMPONENT='worker',
                           SOFTWARE_FACTORY_GATE='architecture')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('architecture runs on omp in bin/factory-models.json, not on claude', done.stderr)

    def test_a_ticket_orchestrator_and_a_writer_keep_the_session_the_spawn_tool_named(self):
        for component, gate, model in (('ticket_orchestrator', '', 'claude-sonnet-5-5'), ('worker', 'code', 'claude-haiku-5-5')):
            with self.subTest(component=component):
                argv, env = self.claude(f'--session-id={SESSION}', SOFTWARE_FACTORY_COMPONENT=component,
                                        SOFTWARE_FACTORY_GATE=gate, SOFTWARE_FACTORY_DISPATCH='/run/dispatch.md',
                                        SOFTWARE_FACTORY_OWNER_PROCESS='inherited-must-not-leak')
                self.assertEqual(argv[:2], ['--model', model])
                self.assertEqual(argv[argv.index('--session-id') + 1], SESSION)
                self.assertNotIn('SOFTWARE_FACTORY_OWNER_SESSION_ID', env)
                self.assertNotIn('SOFTWARE_FACTORY_OWNER_PROCESS', env)
                self.assertIn('--tools=Read,Write,Edit,MultiEdit,NotebookEdit,Bash,Glob,Grep,AskUserQuestion,TodoWrite,Agent,'
                              'Task,WebSearch,WebFetch,Skill', argv)
                self.assertEqual(self.files(argv)[1]['args'][-2:], ['--wake', 'pane'])

    def test_a_fresh_reviewer_gets_read_todo_and_only_its_three_factory_tools(self):
        argv, _ = self.claude(f'--session-id={SESSION}', SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_GATE='code',
                              SOFTWARE_FACTORY_REVIEW_MODE='fresh', SOFTWARE_FACTORY_DISPATCH='/run/dispatch.md')
        self.assertIn('--tools=Read,TodoWrite', argv)
        self.assertIn('--allowedTools=Read,TodoWrite,mcp__factory', argv)
        self.assertFalse([arg for arg in argv if 'disallowed' in arg.lower()])
        self.assertEqual(self.files(argv)[1]['args'][-4:], [
            '--wake', 'pane', '--tools', 'factory_assignment_context,factory_review_source,factory_submit_verdict'])
        # A contextual reviewer is not restricted (this map puts architecture Reviewer A on Claude Code).
        argv, _ = self.claude(f'--session-id={SESSION}', SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_GATE='architecture',
                              SOFTWARE_FACTORY_REVIEW_MODE='contextual', SOFTWARE_FACTORY_DISPATCH='/run/dispatch.md')
        self.assertNotIn('--tools=Read,TodoWrite', argv)

    def test_resume_names_the_recorded_session_and_passes_every_option_again(self):
        fresh, _ = self.claude(f'--session-id={SESSION}', SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator')
        transcript = f'/home/user/.claude/projects/-work/{SESSION}.jsonl'
        for resume in ((f'--resume={transcript}',), ('--resume', SESSION)):
            with self.subTest(resume=resume):
                argv, _ = self.claude(*resume, '--append-system-prompt=Resume it.', SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                                      SOFTWARE_FACTORY_HARNESS='claude')
                # Claude Code restores none of --settings, --mcp-config, --tools or the permission options on resume.
                self.assertEqual(argv, [*fresh[:fresh.index('--session-id')], '--resume', SESSION,
                                        '--append-system-prompt=Resume it.'])
        done = self.launch('software-factory-claude', '--resume', SESSION, f'--session-id={SESSION}')
        self.assertIn('Expected either --session-id or --resume', done.stderr)

    def test_the_launcher_refuses_a_changed_build_a_bad_identity_or_another_harness_s_model(self):
        for env, message in (({'SOFTWARE_FACTORY_PARENT_BUILD': 'sha256:' + 'b' * 64}, 'factory build or source revision changed'),
                             ({'SOFTWARE_FACTORY_RUN_ID': 'bad'}, 'lane environment unavailable or invalid'),
                             ({'SOFTWARE_FACTORY_TRACEPARENT': 'invalid'}, 'lane environment unavailable or invalid'),
                             ({'SOFTWARE_FACTORY_COMPONENT': 'architect'}, 'lane environment unavailable or invalid')):
            with self.subTest(env=env):
                done = self.launch('software-factory-claude', **env)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f'software-factory-claude: {message}', done.stderr)
                self.assertEqual(done.stdout, '')
        for args in (('--model', 'openai-codex/gpt-6.2-sol'), ('--model=sonnet',), ('--session-id', 'not-a-session')):
            with self.subTest(args=args):
                done = self.launch('software-factory-claude', *args)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, '')
        self.models({**CLAUDE_MAP, 'factoryOrchestrator': 'openai-codex/gpt-6.2-sol'})
        self.assertIn('runs on omp', self.launch('software-factory-claude').stderr)

    def test_an_installation_adds_the_project_so_ticket_worktrees_find_its_skills(self):
        (self.src / '.install-manifest.json').write_text('{}')
        argv, _ = self.claude()
        self.assertIn(f'--add-dir={self.tmp / "checkout"}', argv)


if __name__ == '__main__':
    unittest.main()
