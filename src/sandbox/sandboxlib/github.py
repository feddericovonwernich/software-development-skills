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

from .host import Refused, alone, factory_of, in_factory, record, state_folder
from .logins import approving

API, DEVICE, APPS = 'https://api.github.com', 'https://github.com/login/device', 'https://github.com/settings/applications'
TOKEN = re.compile(r'gho_[A-Za-z0-9_.-]+')
FOLDER = '/factory/home/.config/gh'
HELD = f"sed -n 's/^ *oauth_token: *//p' {FOLDER}/hosts.yml 2>/dev/null | sort -u"
# The login replaces the earlier one last and whole, so after a failure the factory still has that one. gh is also what Git
# asks for a password. The factory's commits carry the owner's name unless the factory already has one.
STORE = f'''set -e
umask 077
IFS= read -r token; IFS= read -r who; IFS= read -r mail
mkdir -p {FOLDER}
new=$(mktemp -d {FOLDER}/new.XXXXXX)
trap 'rm -rf "$new"' EXIT
printf '%s\\n' "$token" | GH_CONFIG_DIR=$new gh auth login --hostname github.com --git-protocol https --insecure-storage --with-token
gh auth setup-git --hostname github.com --force
git config --global user.name > /dev/null || git config --global user.name "$who"
git config --global user.email > /dev/null || git config --global user.email "$mail"
mv -T "$new/hosts.yml" {FOLDER}/hosts.yml
'''


def _records():
    """The tokens each factory was given, more than one only when a login was cut, and those that may still work unused."""
    path = state_folder() / 'sandbox-github.json'
    return path, json.loads(path.read_text()) if path.exists() else dict(held={}, withdraw=[])


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _obtain():
    """A new token, once the owner has typed gh's code in the browser."""
    if not shutil.which('gh'):
        raise Refused('gh is not installed on this machine')
    # In memory where the system has such a folder.
    with tempfile.TemporaryDirectory(prefix='gh-login-', dir=os.environ.get('XDG_RUNTIME_DIR')) as folder:
        environment = {name: value for name, value in os.environ.items() if not name.startswith(('GH_', 'GITHUB_'))}
        environment['GH_CONFIG_DIR'] = folder
        if shutil.which('xdg-open') and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            subprocess.Popen(['xdg-open', DEVICE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        # Without a terminal it asks nothing: it shows the code and the address, and waits.
        done = subprocess.run(['gh', 'auth', 'login', '--hostname', 'github.com', '--git-protocol', 'https', '--insecure-storage',
                               '--skip-ssh-key', '--web'], env=environment, stdin=subprocess.DEVNULL, stdout=sys.stderr)
        token = subprocess.run(['gh', 'auth', 'token', '--hostname', 'github.com'], env=environment, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True).stdout.strip()
    if done.returncode or not TOKEN.fullmatch(token):
        raise Refused('GitHub gave no login')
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


def login(name):
    """Give a factory a GitHub login, or a new one. Its lanes may go on: gh and Git read it each time."""
    with approving():  # So nobody deletes it meanwhile.
        container, factory = factory_of(name)
        token = _obtain()
        entry = dict(digest=_digest(token), made=f'{name}, made on {datetime.datetime.now():%Y-%m-%d at %H:%M:%S}')
        before, stored = _records()[1]['held'].get(factory, []), False
        try:
            _keep(factory, [*before, entry])  # First, so that no token of a factory is unknown here.
            user, scopes = _user(token)
            who = ' '.join((user.get('name') or user['login']).split())
            found = in_factory(container, HELD)
            in_factory(container, STORE, input=f'{token}\n{who}\n{user["id"]}+{user["login"]}@users.noreply.github.com\n')
            stored = True
        finally:
            if not stored and _revoke(token):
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
    waiting = _records()[1]['withdraw']
    return [f'These GitHub logins may still work. To end them, revoke GitHub CLI in {APPS}, which also ends the login of gh on this '
            'machine and in every factory. Then use `factory-sandbox withdrawn`:', *(f'  {one}' for one in waiting)] if waiting else []


def waiting():
    return _records()[1]['withdraw']


def noted(gone):
    with alone():
        path, records = _records()
        record(path, {**records, 'withdraw': [one for one in records['withdraw'] if one not in gone]})
