"""A factory's GitHub login: one of its own, which leaves this machine's alone (src/sandbox/sandboxlib/github.py, ADR-042)."""
import contextlib
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import pty
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from support import ROOT

ONE, TWO = '11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'
A, B, C = (f'gho_{letter * 36}' for letter in 'ABC')
# Docker with two factories; what runs in one sees its own folder of `volumes` as /factory.
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, signal, subprocess, sys
signal.signal(signal.SIGINT, signal.SIG_DFL)  # The real one listens to it even when it was started without.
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
    if (here / 'late').exists() and 'mv -T' in args[-1]:  # It has not begun when the connection is lost.
        (here / 'late').write_text(sys.stdin.read())
        sys.exit(1)
    if (here / 'lost').exists() and 'mv -T' in args[-1]:  # The connection, while the command goes on.
        (here / 'lost').unlink()
        with open(here / 'sent', 'w+') as sent:
            sent.write(sys.stdin.read())
            sent.seek(0)
            subprocess.Popen(['sh', '-c', args[-1].replace('/factory/', f'{{volume}}/')], stdin=sent, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, env={{**os.environ, 'HOME': f'{{volume}}/home', 'INSIDE': '1'}})
        sys.exit(1)
    given = sys.stdin.read()  # As the real one, which passes it on.
    # What runs there holds nothing of the host open, and goes on when the client ends.
    done = subprocess.run(['sh', '-c', args[-1].replace('/factory/', f'{{volume}}/')], input=given, text=True, capture_output=True,
                          start_new_session=True, env={{**os.environ, 'HOME': f'{{volume}}/home', 'INSIDE': '1'}})
    print(done.stdout, end='', flush=True)
    print(done.stderr, end='', file=sys.stderr)
    sys.exit(done.returncode)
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
        token=$(cat)
        [ ! -e "$here/slow" ] || sleep 0.5
        [ ! -e "$here/paused" ] || cat "$here/paused" ;;
    *setup-git*)
        cat "${GH_CONFIG_DIR:-$HOME/.config/gh}/hosts.yml" > /dev/null
        [ ! -e "$here/signals" ] || { kill -INT $(cat "$here/signals"); sleep 0.3; }
        exit ;;
    'auth token'*)
        [ ! -e "$here/killed" ] || kill -KILL $$
        sed -n 's/^    oauth_token: //p' "$GH_CONFIG_DIR/hosts.yml" 2> /dev/null
        exit ;;
    *) exit 0 ;;
esac
printf 'github.com:\\n    users:\\n        owner:\\n            oauth_token: %s\\n    oauth_token: %s\\n' "$token" "$token" > "$GH_CONFIG_DIR/hosts.yml"
'''


class GitHub(BaseHTTPRequestHandler):
    """What the host asks: whose a token is, whether it still works, and to revoke it."""
    def do_POST(self):
        gone = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['credentials']
        if self.server.revokes and 'Authorization' not in self.headers:
            self.server.works -= set(gone)
        self.send_response(202)
        self.end_headers()

    def do_GET(self):
        works = self.headers['Authorization'].split()[1] in self.server.works
        self.send_response((200 if self.server.answers else 500) if works else 401)
        self.send_header('X-OAuth-Scopes', 'gist, read:org, repo')
        self.end_headers()
        self.wfile.write(json.dumps(dict(login='owner', id=7, name='The  Owner')).encode())

    def log_message(self, *_):
        pass


class GitHubTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
        self.server.works, self.server.revokes, self.server.answers = {A, B, C}, True, True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.program = self.root / 'src/sandbox/factory-sandbox'
        shutil.copytree(ROOT / 'src/sandbox', self.program.parent, ignore=shutil.ignore_patterns('__pycache__'))
        module = self.program.parent / 'sandboxlib/github.py'
        module.write_text(module.read_text().replace("'https://api.github.com'", f"'http://127.0.0.1:{self.server.server_port}'")
                          .replace('time.sleep(1)', 'pass').replace('LIMIT = 120', 'LIMIT = 3'))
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

    def sandbox(self, *args, types='', fails=None):
        done = subprocess.run([self.program, *args], capture_output=True, text=True, input=types, env=self.environment, timeout=30)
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

    def record(self):
        return json.loads((self.root / 'state/software-factory/sandbox-github.json').read_text())

    def git(self, name):
        return [subprocess.run(['git', 'config', '--file', self.home(name, '.gitconfig'), key], capture_output=True, text=True).stdout.strip()
                for key in ('user.name', 'user.email')]

    def test_a_factory_gets_a_login_of_its_own_and_the_host_keeps_only_its_digest(self):
        said = self.login('one', A)
        self.assertIn('one-time code: ABCD-1234', said)
        self.assertIn('one uses GitHub as owner, with the permissions gist, read:org, repo', said)
        self.assertIn(f'oauth_token: {A}\n', self.held('one'))
        hosts = self.home('one', '.config/gh/hosts.yml')
        self.assertEqual((hosts.stat().st_mode & 0o777, sorted(path.name for path in hosts.parent.iterdir())), (0o600, ['.storing', 'hosts.yml']))
        calls = (self.root / 'gh-calls').read_text()
        self.assertIn('1 auth setup-git --hostname github.com', calls)
        self.assertNotIn('gho_', calls)
        self.assertEqual(self.git('one'), ['The Owner', '7+owner@users.noreply.github.com'])
        self.assertEqual([one['digest'] for one in self.record()['held'][ONE]], [hashlib.sha256(A.encode()).hexdigest()])
        self.assertFalse(Path((self.root / 'folder').read_text().strip()).exists())
        self.assertEqual(list(self.home('host', '').iterdir()), [])  # Neither its gh nor its Git changed.
        self.assertNotIn(A, json.dumps(self.record()))

    def test_a_name_the_factory_already_commits_with_stays(self):
        self.home('one', '.gitconfig').write_text('[user]\n\tname = Someone\n\temail = some@one.example\n')
        self.login('one', A)
        self.assertEqual(self.git('one'), ['Someone', 'some@one.example'])

    def test_the_login_a_new_one_replaces_is_revoked_and_no_other(self):
        self.login('one', A)
        self.home('two', '.config/gh').mkdir(parents=True)
        self.home('two', '.config/gh/hosts.yml').write_text(self.held('one'))  # As in a copied volume.
        self.login('two', B)
        self.assertEqual(self.server.works, {A, B, C})
        self.assertNotIn('may still work', self.login('one', C))
        self.assertEqual((self.server.works, self.record()['withdraw']), ({B, C}, []))
        self.assertIn(C, self.held('one'))

    def test_a_login_github_does_not_revoke_waits_for_its_owner(self):
        self.login('one', A)
        self.server.revokes = False
        self.assertIn('\n  one, made on ', self.login('one', B))
        self.assertIn('These GitHub logins may still work', self.sandbox('list'))
        self.sandbox('withdrawn', types='no\n', fails='they stay on the list')
        self.assertIn('Noted', self.sandbox('withdrawn', types='yes\n'))
        self.assertNotIn('may still work', self.sandbox('list'))

    def test_a_login_that_fails_leaves_the_earlier_one_and_no_other(self):
        self.login('one', A)
        before = self.record()
        self.login('one', '', fails='GitHub gave no login')
        (self.root / 'gh-fails').touch()
        self.login('one', B, fails='one did not take the login')
        self.assertEqual((self.server.works, self.record()), ({A, C}, before))
        self.server.answers = False
        self.login('one', C, fails='does not say whose login it is')
        self.assertEqual((self.server.works, self.record()), ({A}, before))
        self.assertIn(A, self.held('one'))

    def test_a_login_that_cannot_be_taken_back_is_told_and_the_next_one_ends_the_matter(self):
        self.login('one', A)
        (self.root / 'gh-fails').touch()
        self.server.revokes = False
        self.login('one', B, fails='did not take the login')
        self.assertIn('has not finished; repeat `factory-sandbox login one github`', self.sandbox('list'))
        (self.root / 'gh-fails').unlink()
        self.server.revokes = True
        self.assertNotIn('not finished', self.login('one', C))
        self.assertEqual((self.server.works, len(self.record()['held'][ONE]), len(self.record()['withdraw'])), ({B, C}, 1, 1))

    def test_a_connection_to_docker_that_was_lost_does_not_end_the_login_the_factory_gets(self):
        self.login('one', A)
        (self.root / 'slow').touch()
        (self.root / 'lost').touch()
        self.assertIn('one uses GitHub', self.login('one', B))
        self.assertIn(B, self.held('one'))
        self.assertEqual(self.server.works, {B, C})

    def test_a_login_that_gh_does_not_say_is_told(self):
        (self.root / 'killed').touch()
        self.login('one', A, fails='it may still work (https://github.com/settings/applications)')

    def test_a_login_that_cannot_be_noted_is_revoked(self):
        self.login('one', A)
        state = self.root / 'state/software-factory'
        module = self.program.parent / 'sandboxlib/host.py'
        module.write_text(module.read_text().replace("path.with_name(f'{path.name}.{os.getpid()}')", "path.parent / 'none/file'"))
        for revokes, says, works in ((True, 'was revoked', {A, C}), (False, 'may still work (https://github.com/settings/applications)', {A, C})):
            with self.subTest(revokes):
                self.server.revokes = revokes
                self.login('one', B if revokes else C, fails=says)
                self.assertEqual(self.server.works, works)
        self.assertEqual(len(json.loads((state / 'sandbox-github.json').read_text())['held'][ONE]), 1)

    def test_a_store_that_begins_after_its_login_was_given_up_changes_nothing(self):
        self.login('one', A)
        (self.root / 'late').touch()
        self.login('one', B, fails='did not take the login')
        code = 'import sys; sys.path.insert(0, sys.argv[1]); from sandboxlib import github; print(github.STORE)'
        store = subprocess.run([sys.executable, '-c', code, self.program.parent], capture_output=True, text=True, check=True).stdout
        volume = self.root / 'volumes/one'
        done = subprocess.run(['sh', '-c', store.replace('/factory/', f'{volume}/')], input=(self.root / 'late').read_text(), text=True,
                              env={**self.environment, 'HOME': f'{volume}/home', 'INSIDE': '1'})
        self.assertEqual((done.returncode, self.server.works), (1, {A, C}))
        self.assertIn(A, self.held('one'))

    def test_a_lane_that_pauses_the_store_holds_nothing_up_for_ever(self):
        self.login('one', A)
        os.mkfifo(self.root / 'paused')
        self.login('one', B, fails='docker exec took more than 3 seconds')
        self.assertIn('has not finished', self.sandbox('list'))
        self.assertEqual(self.server.works, {A, B, C})  # Nobody can tell yet which one it has.
        (self.root / 'paused').write_text('')  # It goes on.
        (self.root / 'paused').unlink()
        with self.home('one', '.config/gh/.storing').open() as storing:
            fcntl.flock(storing, fcntl.LOCK_EX)
        self.assertIn(B, self.held('one'))
        self.login('one', C)
        self.assertEqual((self.server.works, len(self.record()['withdraw'])), ({A, C}, 1))

    def test_a_login_for_a_factory_that_was_replaced_meanwhile_does_not_begin(self):
        code = ('import sys; sys.path.insert(0, sys.argv[1]); from sandboxlib import github, host\n'
                'try: github.login("one", sys.argv[2])\nexcept host.Refused as reason: print(reason)')
        done = subprocess.run([sys.executable, '-c', code, self.program.parent, TWO], capture_output=True, text=True, env=self.environment)
        self.assertIn('one is another factory now', done.stdout, done.stderr)
        self.assertFalse((self.root / 'gh-calls').exists())

    def test_ctrl_c_just_after_the_approval_completes_the_login(self):
        gh = (self.root / 'gh').read_text()
        (self.root / 'gh').write_text(gh.replace(
            "> \"$GH_CONFIG_DIR/hosts.yml\"\n", "> \"$GH_CONFIG_DIR/hosts.yml\"\n[ \"$INSIDE\" ] || { kill -INT $PPID; sleep 0.3; }\n"))
        self.login('one', A)
        self.assertIn(A, self.held('one'))

    def test_a_terminal_does_not_stop_the_second_reading(self):
        self.login('one', A)
        (self.root / 'gh-fails').touch()
        (self.root / 'approves').write_text(f'{B}\n')
        child, terminal = pty.fork()
        if not child:
            os.execve(self.program, [self.program, 'login', 'one', 'github'], self.environment)
        shown = b''
        with contextlib.suppress(OSError):  # Its end.
            while data := os.read(terminal, 65536):
                shown += data
        os.close(terminal)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 1)
        self.assertIn(b'one did not take the login', shown)
        self.assertEqual(self.server.works, {A, C})

    def test_ctrl_c_while_it_is_stored_waits_for_the_end(self):
        self.login('one', A)
        (self.root / 'approves').write_text(f'{B}\n')
        with subprocess.Popen([self.program, 'login', 'one', 'github'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.environment,
                              start_new_session=True, preexec_fn=lambda: (self.root / 'signals').write_text(f'-{os.getpid()}')) as child:
            said = child.communicate(timeout=30)[0].decode()
        self.assertEqual((child.returncode, self.server.works), (0, {B, C}), said)
        self.assertIn(B, self.held('one'))

    def test_what_a_lane_leaves_in_the_place_of_its_login_stops_nothing(self):
        for leaves in (lambda path: os.mkfifo(path), lambda path: path.write_bytes(b'    oauth_token: \xff\n'),
                       lambda path: path.symlink_to('/dev/zero')):
            hosts = self.home('one', '.config/gh/hosts.yml')
            hosts.parent.mkdir(parents=True, exist_ok=True)
            leaves(hosts)
            self.server.works = {A}
            self.login('one', A)
            self.assertIn(A, self.held('one'))
            hosts.unlink()

    def test_a_deleted_factory_leaves_no_login(self):
        code = ('import sys; sys.path.insert(0, sys.argv[1]); from sandboxlib import github, host\n'
                'github.forget(sys.argv[2], lambda: host.in_factory("one", github.HELD))')
        for token, revokes, works in ((A, True, {B, C}), (B, False, {B, C})):
            with self.subTest(revokes):
                self.server.revokes = revokes
                self.login('one', token)
                subprocess.run([sys.executable, '-c', code, self.program.parent, ONE], check=True, env=self.environment)
                self.assertEqual((self.server.works, self.record()['held'], len(self.record()['withdraw'])), (works, {}, 0 if revokes else 1))


if __name__ == '__main__':
    unittest.main()
