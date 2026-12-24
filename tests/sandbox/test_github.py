"""A factory's GitHub login: one of its own, which leaves this machine's alone (src/sandbox/sandboxlib/github.py, ADR-042)."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from support import ROOT
from support.sandbox_docker import copy_run_reader

ONE, TWO = '11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'
A, B = (f'gho_{letter * 36}' for letter in 'AB')
# Docker with two factories; what runs in one sees its own folder of `volumes` as /factory.
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
factories = dict(one='{ONE}', two='{TWO}')
args = sys.argv[1:]
if args[0] == 'ps':
    print('\\n'.join(factories))
elif args[:2] == ['container', 'inspect']:
    print(json.dumps([dict(Id=args[2], Name='/' + args[2], Config=dict(Env=['FACTORY_ID=' + factories[args[2]]], Image='i'),
                           State=dict(Running=True, Status='running'), HostConfig=dict(PortBindings={{'22/tcp': [dict(HostPort='14200')]}}),
                           NetworkSettings=dict(Networks={{args[2]: {{}}}}))]))
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([dict(Labels={{'software-factory.factory': factories[args[2]]}})]))
elif args[0] == 'exec':
    volume = here / 'volumes' / args[4]
    sys.exit(subprocess.run(['sh', '-c', args[-1].replace('/factory/', f'{{volume}}/')],
                            env={{**os.environ, 'HOME': f'{{volume}}/home', 'INSIDE': '1'}}).returncode)
'''
# gh, on the host and in a factory. The next login the owner approves is the first line of `approves`.
GH = '''#!/bin/sh
here=$(dirname "$0")
echo "${INSIDE:-0} $*" >> "$here/gh-calls"
case "$*" in
    *--web)
        [ "$GH_CONFIG_DIR" != "$HOME/.config/gh" ] && [ "$DBUS_SESSION_BUS_ADDRESS" = disabled: ] && [ -z "$GH_TOKEN$GITHUB_TOKEN" ] || exit 9
        echo "$GH_CONFIG_DIR" > "$here/folder"
        echo 'First copy your one-time code: ABCD-1234' >&2
        token=$(head -n 1 "$here/approves")
        [ -n "$token" ] || { echo 'the code expired' >&2; exit 1; }
        sed -i 1d "$here/approves" ;;
    *--with-token)
        [ ! -e "$here/gh-fails" ] || exit 1
        token=$(cat) ;;
    *setup-git*)
        cat "${GH_CONFIG_DIR:-$HOME/.config/gh}/hosts.yml" > /dev/null
        exit ;;
    'auth token'*)
        sed -n 's/^    oauth_token: //p' "$GH_CONFIG_DIR/hosts.yml" 2> /dev/null
        exit ;;
    *) exit 0 ;;
esac
printf 'github.com:\\n    users:\\n        owner:\\n            oauth_token: %s\\n    oauth_token: %s\\n' "$token" "$token" > "$GH_CONFIG_DIR/hosts.yml"
'''


class GitHub(BaseHTTPRequestHandler):
    """What the host asks: whose a token is. It has no answer to anything else, such as a request to revoke one."""
    def do_GET(self):
        self.send_response(200 if self.server.answers else 500)
        self.send_header('X-OAuth-Scopes', 'gist, read:org, repo')
        self.end_headers()
        self.wfile.write(json.dumps(dict(login='owner', id=7, name='The  Owner')).encode())

    def log_message(self, *_):
        pass


class GitHubTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
        self.server.answers = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.program = self.root / 'src/sandbox/factory-sandbox'
        shutil.copytree(ROOT / 'src/sandbox', self.program.parent, ignore=shutil.ignore_patterns('__pycache__'))
        copy_run_reader(self.program.parents[2])
        module = self.program.parent / 'sandboxlib/github.py'
        module.write_text(module.read_text().replace("'https://api.github.com'", f"'http://127.0.0.1:{self.server.server_port}'"))
        for name, body in (('docker', DOCKER), ('gh', GH), ('xdg-open', '#!/bin/sh\n')):
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        for name in ('one', 'two', 'host'):
            (self.root / 'volumes' / name / 'home').mkdir(parents=True)
        self.environment = {**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'), 'XDG_RUNTIME_DIR': str(self.root), 'NO_PROXY': '*',
                            'HOME': str(self.root / 'volumes/host/home'), 'GH_TOKEN': 'gho_host', 'PATH': f'{self.root}:{os.environ["PATH"]}'}
        for name in ('GIT_CONFIG_GLOBAL', 'XDG_CONFIG_HOME'):
            self.environment.pop(name, None)

    def login(self, name, token, fails=None):
        (self.root / 'approves').write_text(f'{token}\n')
        return self.sandbox('login', name, 'github', fails=fails)

    def sandbox(self, *args, fails=None):
        done = subprocess.run([self.program, *args], capture_output=True, text=True, env=self.environment, timeout=30)
        shown = done.stdout + done.stderr
        self.assertEqual(done.returncode != 0, bool(fails), shown)
        self.assertIn(fails or '', shown)
        for never in ('Traceback', 'gho_'):
            self.assertNotIn(never, shown)
        return shown

    def home(self, name, path):
        return self.root / 'volumes' / name / 'home' / path

    def held(self, name):
        return self.home(name, '.config/gh/hosts.yml').read_text()

    def git(self, name):
        return [subprocess.run(['git', 'config', '--file', self.home(name, '.gitconfig'), key], capture_output=True, text=True).stdout.strip()
                for key in ('user.name', 'user.email')]

    def test_a_factory_gets_a_login_of_its_own_and_the_host_keeps_nothing_of_it(self):
        said = self.login('one', A)
        self.assertIn('one-time code: ABCD-1234', said)
        self.assertIn('one uses GitHub as owner, with the permissions gist, read:org, repo', said)
        self.assertIn(f'oauth_token: {A}\n', self.held('one'))
        hosts = self.home('one', '.config/gh/hosts.yml')
        self.assertEqual((hosts.stat().st_mode & 0o777, sorted(path.name for path in hosts.parent.iterdir())), (0o600, ['hosts.yml']))
        calls = (self.root / 'gh-calls').read_text()
        self.assertIn('1 auth setup-git --hostname github.com', calls)
        self.assertNotIn('gho_', calls)
        self.assertEqual(self.git('one'), ['The Owner', '7+owner@users.noreply.github.com'])
        self.assertFalse(Path((self.root / 'folder').read_text().strip()).exists())
        self.assertEqual(list(self.home('host', '').iterdir()), [])  # Neither its gh nor its Git changed.
        for path in (self.root / 'state').rglob('*'):
            self.assertNotIn('gho_', path.read_text() if path.is_file() else '')

    def test_a_name_the_factory_already_commits_with_stays(self):
        self.home('one', '.gitconfig').write_text('[user]\n\tname = Someone\n\temail = some@one.example\n')
        self.login('one', A)
        self.assertEqual(self.git('one'), ['Someone', 'some@one.example'])

    def test_a_new_login_takes_the_place_of_the_earlier_one_and_a_failed_one_does_not(self):
        self.login('one', A)
        self.login('one', '', fails='GitHub gave no login')
        self.server.answers = False
        self.login('one', B, fails='does not say whose login it is')
        self.server.answers = True
        (self.root / 'gh-fails').touch()
        self.login('one', B, fails='docker exec failed')
        self.assertIn(A, self.held('one'))
        (self.root / 'gh-fails').unlink()
        self.login('one', B)
        self.assertIn(B, self.held('one'))
        self.assertNotIn(A, self.held('one'))

    def test_nothing_asks_github_to_revoke_a_login(self):
        # It ends every login of gh its owner has, also the one of this machine (ADR-042).
        for path in (ROOT / 'src/sandbox').rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts:
                self.assertNotIn('credentials/revoke', path.read_text(), path)

    def test_a_login_for_a_factory_that_was_replaced_meanwhile_does_not_begin(self):
        code = ('import sys; sys.path.insert(0, sys.argv[1]); from sandboxlib import github, host\n'
                'try: github.login("one", sys.argv[2])\nexcept host.Refused as reason: print(reason)')
        done = subprocess.run([sys.executable, '-c', code, self.program.parent, TWO], capture_output=True, text=True, env=self.environment)
        self.assertIn('one is another factory now', done.stdout, done.stderr)
        self.assertFalse((self.root / 'gh-calls').exists())

    def test_what_a_lane_leaves_in_the_place_of_its_login_stops_nothing(self):
        for leaves in (lambda path: os.mkfifo(path), lambda path: path.write_bytes(b'    oauth_token: \xff\n'),
                       lambda path: path.symlink_to('/dev/zero')):
            hosts = self.home('one', '.config/gh/hosts.yml')
            hosts.parent.mkdir(parents=True, exist_ok=True)
            leaves(hosts)
            self.login('one', A)
            self.assertIn(A, self.held('one'))
            hosts.unlink()


if __name__ == '__main__':
    unittest.main()
