"""The files of a Claude Code lane (ADR-029): `factory runtime claude-lane` writes the settings that hold only the
factory's hooks and the MCP configuration that holds only its lane host, named after the launched session."""
import json
import os
from pathlib import Path
import shlex
import sys
from tempfile import TemporaryDirectory
import unittest

from support import factory_process
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime

SESSION = '11111111-2222-4333-8444-555555555555'
EVENTS = ['PostToolUse', 'PreToolUse', 'SessionEnd', 'SessionStart', 'Stop', 'UserPromptSubmit']


def factory(*args, env=None):
    done = factory_process.run([str(FACTORY), *map(str, args)], capture_output=True, text=True, env=env)
    return json.loads(done.stdout)


class ClaudeLaneTest(unittest.TestCase):
    def setUp(self):
        # Short: the lane's socket lives in this directory, and a socket path has a length limit.
        self.root = Path(self.enterContext(TemporaryDirectory(dir='/tmp', prefix='cl-'))).resolve()
        self.lane = self.root / 'lane'
        self.extension = FACTORY.resolve().parents[1] / 'extensions/factory-trace'

    def test_the_generator_is_deterministic_and_names_every_file_after_the_session(self):
        first = runtime.claude_lane(self.lane, SESSION, self.extension, '/opt/bun')
        self.assertEqual(first, runtime.claude_lane(self.lane, SESSION, self.extension, '/opt/bun'))
        paths, documents = first
        base = f'{self.lane}/{SESSION}'
        # EP-053 (ADR-030) added the launch options the CLI decides: built-in tools, allow rules, permission mode.
        self.assertEqual(paths, dict(socket=f'{base}.sock', receipt=f'{base}.session.json',
                                     settings=f'{base}.settings.json', mcp_config=f'{base}.mcp.json',
                                     tools=','.join(runtime.CLAUDE_LANE_TOOLS),
                                     allowed_tools=','.join(runtime.CLAUDE_LANE_TOOLS) + ',mcp__factory',
                                     permission_mode='dontAsk'))
        settings = json.loads(documents['settings'])
        # The lane keeps no auto-memory of its own (ADR-030).
        self.assertEqual(sorted(settings), ['autoMemoryEnabled', 'enabledPlugins', 'hooks'])
        self.assertIs(settings['autoMemoryEnabled'], False)
        self.assertEqual(settings['enabledPlugins'], {'cc-plugin-easel@builtin': False})
        self.assertEqual(sorted(settings['hooks']), EVENTS)
        for event, groups in settings['hooks'].items():
            group, = groups
            self.assertEqual(group.get('matcher'), '*' if event in ('PreToolUse', 'PostToolUse') else None)
            hook, = group['hooks']
            command = shlex.split(hook['command'])
            self.assertEqual(command[:4], ['/opt/bun', str(self.extension / 'claude/hook.ts'), event, paths['socket']])
            # The client answers, with a refusal if it must, before Claude Code would time the hook out.
            self.assertLess(int(command[4]), hook['timeout'] * 1000)
            self.assertEqual(hook['type'], 'command')
        self.assertEqual(json.loads(documents['mcp_config']), {'mcpServers': {'factory': {
            'type': 'stdio', 'command': '/opt/bun', 'env': {}, 'args': [
                str(self.extension / 'claude/mcp.ts'), '--socket', paths['socket'], '--receipt', paths['receipt'],
                '--server', 'factory', '--stop-blocks', '8', '--wake', 'pane']}}})

    def test_a_fresh_reviewer_lane_exposes_only_read_todo_and_its_three_factory_tools(self):
        paths, documents = runtime.claude_lane(self.lane, SESSION, self.extension, '/opt/bun', fresh_review=True)
        self.assertEqual((paths['tools'], paths['allowed_tools']), ('Read,TodoWrite', 'Read,TodoWrite,mcp__factory'))
        server = json.loads(documents['mcp_config'])['mcpServers']['factory']
        # Exposure, not --disallowedTools: the host registers only these, so its startup check sees exactly them.
        self.assertEqual(server['args'][-2:], ['--tools', 'factory_assignment_context,factory_review_source,factory_submit_verdict'])
        data = factory('runtime', 'claude-lane', self.lane, '--session-id', SESSION, '--bun', '/opt/bun', '--fresh-review')['data']
        self.assertEqual(data, paths)
        self.assertEqual(Path(data['mcp_config']).read_text(), documents['mcp_config'])

    def test_every_lane_tool_is_one_the_registration_maps(self):
        mapped = (self.extension / 'claude/tools.ts').read_text()
        for tool in runtime.CLAUDE_LANE_TOOLS:
            self.assertIn(f'  {tool}: [', mapped)

    def test_the_command_writes_private_files_in_a_private_directory(self):
        data = factory('runtime', 'claude-lane', self.lane, '--session-id', SESSION, '--bun', '/opt/bun')['data']
        paths, documents = runtime.claude_lane(self.lane, SESSION, self.extension, '/opt/bun')
        self.assertEqual(data, paths)
        self.assertEqual(self.lane.stat().st_mode & 0o777, 0o700)
        for name in ('settings', 'mcp_config'):
            path = Path(data[name])
            self.assertEqual(path.read_text(), documents[name])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(sorted(p.name for p in self.lane.iterdir()), [f'{SESSION}.mcp.json', f'{SESSION}.settings.json'])
        # Writing again replaces the files with the same bytes.
        self.assertEqual(factory('runtime', 'claude-lane', self.lane, '--session-id', SESSION, '--bun', '/opt/bun')['data'], data)

    def test_the_command_refuses_a_shared_directory_a_bad_session_or_a_socket_path_too_long(self):
        shared = self.root / 'shared'
        shared.mkdir(mode=0o755)
        os.chmod(shared, 0o755)
        refused = lambda *args: factory('runtime', 'claude-lane', *args, '--bun', '/opt/bun')['violations'][0]['code']
        self.assertEqual(refused(shared, '--session-id', SESSION), 'runtime_identity')
        self.assertEqual(list(shared.iterdir()), [])
        self.assertEqual(refused(self.lane, '--session-id', 'not-a-session'), 'runtime_identity')
        self.assertEqual(refused('relative/lane', '--session-id', SESSION), 'runtime_identity')
        relative = factory('runtime', 'claude-lane', self.lane, '--session-id', SESSION, '--bun', 'bin/bun')
        self.assertEqual(relative['violations'][0]['code'], 'runtime_identity')
        self.assertFalse(self.lane.exists())
        self.assertEqual(refused(self.root / ('x' * 80), '--session-id', SESSION), 'runtime_identity')
        self.assertFalse((self.root / ('x' * 80)).exists())

    def test_a_traced_lane_host_gets_the_configured_endpoint_and_its_resource_in_its_own_environment(self):
        state = self.root / 'state'
        config = state / 'software-factory/telemetry.env'
        config.parent.mkdir(parents=True)
        env = {**os.environ, 'XDG_STATE_HOME': str(state)}
        traced = lambda: factory('runtime', 'claude-lane', self.lane, '--session-id', SESSION, '--bun', '/opt/bun',
                                 '--trace-resource', 'software_factory.component=worker', env=env)
        # Without a valid telemetry configuration the lane is not written.
        self.assertEqual(traced()['violations'][0]['code'], 'telemetry_access')
        config.write_text('export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://localhost:3037/api/public/otel/v1/traces\n'
                          'export OTEL_EXPORTER_OTLP_TRACES_HEADERS=Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4\n')
        config.chmod(0o644)
        self.assertEqual(traced()['violations'][0]['code'], 'telemetry_access')
        config.chmod(0o600)
        good = config.read_text()
        for old, new in (('localhost', 'other.invalid'), ('Basic%20', 'Bearer%20'), ('c2VjcmV0', '***')):
            config.write_text(good.replace(old, new))
            self.assertEqual(traced()['violations'][0]['code'], 'telemetry_access')
            self.assertFalse(self.lane.exists())
        config.write_text(good)
        private = config.rename(config.with_suffix('.private'))
        config.symlink_to(private)
        self.assertEqual(traced()['violations'][0]['code'], 'telemetry_access')
        self.assertFalse(self.lane.exists())
        private.replace(config)
        data = traced()['data']
        server = json.loads(Path(data['mcp_config']).read_text())['mcpServers']['factory']
        # Claude Code gives its MCP servers no OTEL_* variable: the export reaches the lane host under the factory's names.
        self.assertEqual(server['env'], {
            'SOFTWARE_FACTORY_TRACE_ENDPOINT': 'http://localhost:3037/api/public/otel/v1/traces',
            'SOFTWARE_FACTORY_TRACE_HEADERS': 'Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4',
            'SOFTWARE_FACTORY_TRACE_RESOURCE': 'software_factory.component=worker'})
        self.assertEqual(Path(data['mcp_config']).stat().st_mode & 0o777, 0o600)
        config.write_text(config.read_text().replace(',x-langfuse-ingestion-version=4', ''))
        self.assertEqual(traced()['violations'][0]['code'], 'telemetry_access')
