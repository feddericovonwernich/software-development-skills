"""A factory's GitHub login (ADR-042): one of its own for gh and Git, which the owner approves in the browser with a code, as
`gh auth login` does. gh asks for it on this machine, so that nothing in a factory chooses what the owner approves, and
without touching this machine's own login. The token stays only in the factory; this machine keeps its digest and when it
was made. A token that no factory uses any more is revoked."""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from .host import Interrupted, Refused, alone, factory_of, in_factory, record, state_folder, uninterrupted
from .logins import approving

API, DEVICE, APPS = 'https://api.github.com', 'https://github.com/login/device', 'https://github.com/settings/applications'
TOKEN = re.compile(r'gho_[A-Za-z0-9_.-]+')
FOLDER = '/factory/home/.config/gh'
# Lanes can put anything there: another kind of file, a huge one, or bytes that are no text.
HELD = (f"[ ! -f {FOLDER}/hosts.yml ] || timeout 10 head -c 65536 {FOLDER}/hosts.yml | "
        r"LC_ALL=C sed -n 's/^ *oauth_token: *\([A-Za-z0-9_.-]*\)$/\1/p' | sort -u")
# The login replaces the earlier one last and whole, so after a failure the factory has one or the other. gh is also what
# Git asks for a password. The factory's commits carry the owner's name unless the factory already has one.
STORE = f'''set -e
umask 077
exec 9<> {FOLDER}/.storing
flock 9
IFS= read -r digest; IFS= read -r token; IFS= read -r who; IFS= read -r mail
[ "$(cat {FOLDER}/.storing)" = "$digest" ]
new=$(mktemp -d {FOLDER}/new.XXXXXX)
trap 'rm -rf "$new"' EXIT
printf '%s\\n' "$token" | GH_CONFIG_DIR=$new timeout 60 gh auth login --hostname github.com --git-protocol https --insecure-storage --with-token
GH_CONFIG_DIR=$new timeout 10 gh auth setup-git --hostname github.com
timeout 10 git config --global user.name > /dev/null || timeout 10 git config --global user.name "$who"
timeout 10 git config --global user.email > /dev/null || timeout 10 git config --global user.email "$mail"
mv -T "$new/hosts.yml" {FOLDER}/hosts.yml
'''
# A STORE goes on when Docker loses the connection that started it. So it has to be announced, and what the factory holds is
# settled once none is at work there and none that is announced can begin.
ANNOUNCE = f'umask 077 && mkdir -p {FOLDER} && cat > {FOLDER}/.storing && {{ {HELD}; }}'
SETTLED = f'exec 9<> {FOLDER}/.storing && flock 9 && : > {FOLDER}/.storing && {{ {HELD}; }}'
LIMIT = 120  # Seconds, more than STORE's own limits together. A lane can pause anything that runs in its factory.


def _records():
    """The tokens each factory was given, more than one only when a login was cut, and those that may still work unused."""
    path = state_folder() / 'sandbox-github.json'
    return path, json.loads(path.read_text()) if path.exists() else dict(held={}, withdraw=[])


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _obtain(note):
    """A new token, once the owner has typed gh's code in the browser. `note` is told of it before anything can interrupt."""
    if not shutil.which('gh'):
        raise Refused('gh is not installed on this machine')
    # In memory where the system has such a folder.
    with tempfile.TemporaryDirectory(prefix='gh-login-', dir=os.environ.get('XDG_RUNTIME_DIR')) as folder:
        environment = {name: value for name, value in os.environ.items() if not name.startswith(('GH_', 'GITHUB_'))}
        # Without a way to the keyring: gh would replace the active login there, whatever its folder.
        environment.update(GH_CONFIG_DIR=folder, DBUS_SESSION_BUS_ADDRESS='disabled:')
        if shutil.which('xdg-open') and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            subprocess.Popen(['xdg-open', DEVICE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        # Without a terminal it asks nothing: it shows the code and the address, and waits.
        stopped = Refused('GitHub gave no login')
        try:
            done = subprocess.run(['gh', 'auth', 'login', '--hostname', 'github.com', '--git-protocol', 'https', '--insecure-storage',
                                   '--skip-ssh-key', '--web'], env=environment, stdin=subprocess.DEVNULL, stdout=sys.stderr)
            if not done.returncode:
                stopped = Refused(f'gh does not say which login GitHub gave, and it may still work ({APPS})')
        except Interrupted as reason:
            stopped = reason
        with uninterrupted():  # A login that GitHub gave is completed, also when Ctrl-C came just after it.
            token = subprocess.run(['gh', 'auth', 'token', '--hostname', 'github.com'], env=environment, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, process_group=0).stdout.strip()
            if not TOKEN.fullmatch(token):
                raise stopped
            note(token)
    return token


def _user(token):
    """Whose token it is, and what it may do."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f'{API}/user', headers={'Authorization': f'Bearer {token}'}), timeout=30) as answer:
            return json.load(answer), answer.headers.get('X-OAuth-Scopes', '')
    except (urllib.error.URLError, OSError, ValueError) as reason:
        raise Refused(f'GitHub does not say whose login it is: {reason}') from None


def _revoke(token):
    """Whether GitHub ended a token. Its owner gets a message about it from GitHub."""
    request = urllib.request.Request(f'{API}/credentials/revoke', json.dumps({'credentials': [token]}).encode(),
                                     {'Content-Type': 'application/json'})
    check = urllib.request.Request(f'{API}/user', headers={'Authorization': f'Bearer {token}'})
    try:
        with urllib.request.urlopen(request, timeout=30):
            pass
        for _ in range(10):  # It only says that it took the request.
            time.sleep(1)
            with urllib.request.urlopen(check, timeout=30):
                pass
    except urllib.error.HTTPError as answer:
        return answer.code == 401
    except (urllib.error.URLError, OSError):
        pass
    return False


def _end(found, given):
    """Revoke the tokens found in a factory that this program gave it, and say which of the given ones may still work. Any
    other is not its own: a copied volume holds the original's, and somebody may have signed in there by hand."""
    digests = {one['digest'] for one in given}
    ended = {_digest(token) for token in found.split() if TOKEN.fullmatch(token) and _digest(token) in digests and _revoke(token)}
    return [one['made'] for one in given if one['digest'] not in ended]


def _keep(factory, held, withdraw=()):
    with alone():
        path, records = _records()
        records['held'][factory] = held
        records['withdraw'] += withdraw
        record(path, records)


def _store(container, token, user):
    """Whether the factory has the token in the end. Raises when it cannot say."""
    who = ' '.join((user.get('name') or user['login']).split())
    with uninterrupted():
        try:
            in_factory(container, STORE, within=LIMIT,
                       input=f'{_digest(token)}\n{token}\n{who}\n{user["id"]}+{user["login"]}@users.noreply.github.com\n')
            return True
        except Refused:  # Perhaps only its answer was lost.
            return token in in_factory(container, SETTLED, within=LIMIT).split()


def login(name, expected=None):
    """Give a factory a GitHub login, or a new one. Its lanes may go on: gh and Git read it each time. `expected` is the
    factory its caller began with, when it took other steps before."""
    with approving():  # So nobody deletes it meanwhile.
        container, factory = factory_of(name)
        if expected not in (None, factory):
            raise Refused(f'{name} is another factory now; repeat this')
        before = _records()[1]['held'].get(factory, [])
        entry = {}

        def note(token):
            entry.update(digest=_digest(token), made=f'{name}, made on {datetime.datetime.now():%Y-%m-%d at %H:%M:%S}')
            try:
                _keep(factory, [*before, {**entry, 'unfinished': True}])
            except OSError as reason:
                raise Refused(f'this login could not be noted here, and it {"was revoked" if _revoke(token) else f"may still work ({APPS})"}: '
                              f'{reason}') from None

        token = _obtain(note)
        unused = True
        try:
            user, scopes = _user(token)
            found = in_factory(container, ANNOUNCE, input=entry['digest'], within=LIMIT)
            unused = False
            unused = not _store(container, token, user)
            if unused:
                raise Refused(f'{name} did not take the login')
        finally:
            if unused and _revoke(token):
                _keep(factory, before)
        _keep(factory, [entry], _end(found, before))
    return '\n'.join([f'{name} uses GitHub as {user["login"]}, with the permissions {scopes}', *pending()])


def forget(factory, read):
    """Revoke the token of a factory that is being deleted, under `approving`. `read` gives what `HELD` finds in it."""
    with alone():
        path, records = _records()
        given = records['held'].pop(factory, [])
        if given:
            records['withdraw'] += _end(read(), given)
        record(path, records)


def pending():
    """What only the owner can do about GitHub's tokens."""
    records = _records()[1]
    steps = [f'The last GitHub login of {given[-1]["made"].partition(",")[0]} has not finished; repeat `factory-sandbox login '
             f'{given[-1]["made"].partition(",")[0]} github`' for given in records['held'].values() if given and 'unfinished' in given[-1]]
    if records['withdraw']:
        steps += [f'These GitHub logins may still work. To end them, revoke GitHub CLI in {APPS}, which also ends the login of gh on this '
            'machine and in every factory. Then use `factory-sandbox withdrawn`:', *(f'  {one}' for one in records['withdraw'])]
    return steps


def waiting():
    return _records()[1]['withdraw']


def noted(gone):
    with alone():
        path, records = _records()
        record(path, {**records, 'withdraw': [one for one in records['withdraw'] if one not in gone]})
