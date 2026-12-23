"""Obtaining a Claude Code token that the owner approves in the browser (src/sandbox/sandboxlib/claude_token.py, ADR-042)."""
import os
from pathlib import Path
import pty
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

TOKEN = 'sk-ant-oat01-' + 'Ab_9-' * 19
# `claude setup-token` as it looks on a terminal: colours, an address, a prompt that hides nothing, and the token at the end.
CLAUDE = f'''#!{sys.executable}
import os, pathlib, sys, time, tty
here = pathlib.Path(__file__).parent
(here / 'seen').write_text(repr((sys.argv[1:], sorted(name for name in os.environ if name.startswith(('CLAUDE', 'ANTHROPIC'))))))
(here / 'folder').write_text(os.environ['CLAUDE_CONFIG_DIR'])
pathlib.Path(os.environ['CLAUDE_CONFIG_DIR'], 'left').touch()
address = 'https://claude.example/oauth/authorize?code=true&state=' + 's' * 300
print('\\x1b[2J\\x1b[1mSign in\\x1b[0m ' + address[:60], end='', flush=True)
time.sleep(0.7)
print(address[60:], flush=True)
tty.setcbreak(0)  # Before the prompt, because it discards what was typed.
print('Paste code here if prompted >', flush=True)
code = b''
while not code.endswith(b'\\r') and not code.endswith(b'\\n'):
    code += os.read(0, 1024)
if code.strip() not in (b'the-code', b'b'):
    print('Wrong code ' + code.decode().strip() + ' ' + 'x' * 50)
    sys.exit(1)
token = {TOKEN!r}
print('Your token: \\x1b[33m' + token[:55] + '\\x1b[1m' + token[55:60], end='', flush=True)
time.sleep(0.7)  # Longer than the program waits for more, and what came looks like a token.
print(token[60:] + '\\x1b[0m', flush=True)
'''
PROGRAM = '''import sys
sys.path.insert(0, sys.argv[1])
from sandboxlib import claude_token
from sandboxlib.host import Refused
try:
    claude_token.check()
    token = claude_token.obtain()
except Refused as reason:
    sys.exit(f'refused: {reason}')
with open(sys.argv[2], 'w') as stream:
    stream.write(token)
'''


class ClaudeTokenTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / 'claude').write_text(CLAUDE)
        (self.root / 'claude').chmod(0o755)

    def obtain(self, code):
        """What the owner sees on their terminal, and the exit status."""
        owner, terminal = pty.openpty()
        environment = {**os.environ, 'PATH': f'{self.root}:{os.environ["PATH"]}', 'ANTHROPIC_API_KEY': 'inherited',
                       'CLAUDE_CONFIG_DIR': '/the/owners'}
        with subprocess.Popen([sys.executable, '-c', PROGRAM, ROOT / 'src/sandbox', self.root / 'token'], stdin=terminal,
                              stdout=terminal, stderr=terminal, env=environment) as child:
            os.close(terminal)
            shown = b''
            while True:
                try:
                    data = os.read(owner, 65536)
                except OSError:
                    break
                shown += data
                if b'It is not shown.' in shown and code:
                    os.write(owner, code + b'\n')
                    code = b''
        os.close(owner)
        return shown.decode(), child.returncode

    def test_the_owner_sees_the_address_and_never_the_token_or_the_code(self):
        shown, status = self.obtain(b'the-code')
        self.assertEqual((status, (self.root / 'token').read_text()), (0, TOKEN))
        self.assertIn('https://claude.example/oauth/authorize?code=true&state=' + 's' * 300, shown.replace('\r\n', ''))
        for secret in ('sk-ant', TOKEN[-20:], 'the-code'):
            self.assertFalse(secret in shown)

    def test_a_key_pressed_by_mistake_does_not_damage_the_token(self):
        self.obtain(b'b')  # A letter of it.
        self.assertEqual((self.root / 'token').read_text(), TOKEN)

    def test_the_hosts_own_login_is_not_used_and_nothing_stays(self):
        self.obtain(b'the-code')
        self.assertEqual((self.root / 'seen').read_text(), "(['setup-token'], ['CLAUDE_CONFIG_DIR'])")
        folder = Path((self.root / 'folder').read_text())
        self.assertNotEqual(folder, Path('/the/owners'))
        self.assertFalse(folder.exists())

    def test_a_refusal_shows_what_claude_code_said_without_anything_long(self):
        shown, status = self.obtain(b'another')
        self.assertEqual((status, (self.root / 'token').exists()), (1, False))
        self.assertIn('Wrong code <hidden> <hidden>', shown)

    def test_it_needs_a_terminal(self):
        done = subprocess.run([sys.executable, '-c', PROGRAM, ROOT / 'src/sandbox', self.root / 'token'], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, env={**os.environ, 'PATH': f'{self.root}:{os.environ["PATH"]}'})
        self.assertIn('run this in a terminal', done.stderr)
        self.assertFalse((self.root / 'seen').exists())


if __name__ == '__main__':
    unittest.main()
