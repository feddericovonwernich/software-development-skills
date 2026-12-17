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


def factory(*args):
    done = factory_process.run([str(FACTORY), *map(str, args)], capture_output=True, text=True)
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
        self.assertEqual(paths, dict(socket=f'{base}.sock', receipt=f'{base}.session.json',
                                     settings=f'{base}.settings.json', mcp_config=f'{base}.mcp.json'))
        settings = json.loads(documents['settings'])
        self.assertEqual(list(settings), ['hooks'])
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
                '--server', 'factory', '--stop-blocks', '8']}}})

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
        self.assertEqual(refused(self.root / ('x' * 80), '--session-id', SESSION), 'runtime_identity')
        self.assertFalse((self.root / ('x' * 80)).exists())
