"""`claude setup-token` for one factory: the owner approves in the browser, and the token never reaches the screen or a file
of this machine."""
import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import sys
import tempfile
import termios
import time

from .host import Refused

_TOKEN = re.compile(r'sk-ant-oat[0-9]{2}-[A-Za-z0-9_-]{40,}')
_ADDRESS = re.compile(r'https://\S+/oauth/authorize\S+')
_CONTROL = re.compile(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-Z\\-_=>78]')
_SECRET = re.compile(r'sk-ant\S*|\S{40,}')  # Hidden in what is shown after a failure.
_SECONDS = 900


def _start(folder):
    """The program on a terminal of its own, wide enough never to wrap the token. The host's login is neither read nor changed."""
    environment = {name: value for name, value in os.environ.items() if not name.startswith(('CLAUDE', 'ANTHROPIC'))}
    environment.update(CLAUDE_CONFIG_DIR=folder, TERM='xterm-256color')
    program = shutil.which('claude')
    if not program:
        raise Refused('claude is not installed on this machine')
    child, terminal = pty.fork()
    if not child:
        os.execve(program, ['claude', 'setup-token'], environment)
    fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack('HHHH', 50, 1000, 0, 0))
    os.kill(child, signal.SIGWINCH)
    return child, terminal


def _converse(terminal):
    """What the program showed until it showed a token, with the owner's part of it."""
    text, address, asked = '', False, False
    end = time.monotonic() + _SECONDS
    while time.monotonic() < end:
        ready = select.select([terminal, *([sys.stdin] if asked else [])], [], [], 0.5)[0]
        if terminal in ready:
            try:
                data = os.read(terminal, 65536)
            except OSError:  # The program ended.
                data = b''
            if not data:
                break
            text += data.decode(errors='replace')
        elif _TOKEN.search(_CONTROL.sub('', text)):  # Nothing more comes, so the token is whole.
            break
        plain = _CONTROL.sub('', text)
        found = _ADDRESS.search(plain)
        if found and not address:
            address = True
            print('\nApprove the access in the browser window that opened. If none opened, use this address:\n\n'
                  f'{found[0]}\n', file=sys.stderr)
        if address and not asked and 'paste' in plain.lower():
            asked = True
            print('Only if the browser shows you a code, paste it here and press Enter. It is not shown.', file=sys.stderr)
        if sys.stdin in ready:
            code = sys.stdin.readline()
            if not code:
                raise Refused('the approval was not completed')
            if code.strip():
                os.write(terminal, code.strip().encode())
                time.sleep(0.3)  # The program takes one write for a paste, and Enter only after it.
                os.write(terminal, b'\r')
    return _CONTROL.sub('', text)


def obtain():
    if not sys.stdin.isatty():
        raise Refused('Claude Code needs you to approve its token: run this in a terminal')
    folder = tempfile.mkdtemp(prefix='claude-setup-')
    shown = termios.tcgetattr(sys.stdin)
    hidden = [*shown[:3], shown[3] & ~termios.ECHO, *shown[4:]]
    child = None
    try:
        child, terminal = _start(folder)
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, hidden)
        text = _converse(terminal)
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, shown)
        if child:
            os.kill(child, signal.SIGKILL)  # It is not reaped yet, so the number is still its own.
            os.waitpid(child, 0)
        shutil.rmtree(folder, ignore_errors=True)
    found = _TOKEN.search(text)
    if not found:
        raise Refused('Claude Code gave no token. It said: ' + ' '.join(_SECRET.sub('<hidden>', text).split())[-400:])
    return found[0]
