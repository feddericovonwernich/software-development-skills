"""A factory's GitHub login (ADR-042): one of its own for gh and Git, which the owner approves in the browser with a code, as
`gh auth login` does. gh asks for it on this machine, so that nothing in a factory chooses what the owner approves, and
without touching this machine's own login. The token stays only in the factory. Nothing here revokes one: GitHub then ends
every login of gh that the owner has, on this machine and in the other factories too."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from .host import Refused, factory_of, in_factory
from .logins import approving

API, DEVICE = 'https://api.github.com', 'https://github.com/login/device'
TOKEN = re.compile(r'gho_[A-Za-z0-9_.-]+')
FOLDER = '/factory/home/.config/gh'
# The login replaces the earlier one last and whole, so after a failure the factory has one or the other. gh is also what
# Git asks for a password. The factory's commits carry the owner's name unless the factory already has one. The limits are
# for a lane that leaves a pipe in the place of a file, which would hold up the logins of every factory.
STORE = f'''set -e
umask 077
IFS= read -r token; IFS= read -r who; IFS= read -r mail
mkdir -p {FOLDER}
new=$(mktemp -d {FOLDER}/new.XXXXXX)
trap 'rm -rf "$new"' EXIT
printf '%s\\n' "$token" | GH_CONFIG_DIR=$new timeout 60 gh auth login --hostname github.com --git-protocol https --insecure-storage --with-token
GH_CONFIG_DIR=$new timeout 10 gh auth setup-git --hostname github.com
timeout 10 git config --global user.name > /dev/null || timeout 10 git config --global user.name "$who"
timeout 10 git config --global user.email > /dev/null || timeout 10 git config --global user.email "$mail"
mv -T "$new/hosts.yml" {FOLDER}/hosts.yml
'''


def _obtain():
    """A new token, once the owner has typed gh's code in the browser."""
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
        subprocess.run(['gh', 'auth', 'login', '--hostname', 'github.com', '--git-protocol', 'https', '--insecure-storage',
                        '--skip-ssh-key', '--web'], env=environment, stdin=subprocess.DEVNULL, stdout=sys.stderr)
        token = subprocess.run(['gh', 'auth', 'token', '--hostname', 'github.com'], env=environment, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True).stdout.strip()
    if not TOKEN.fullmatch(token):
        raise Refused('GitHub gave no login')
    return token


def _user(token):
    """Whose token it is, and what it may do."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f'{API}/user', headers={'Authorization': f'Bearer {token}'}), timeout=30) as answer:
            return json.load(answer), answer.headers.get('X-OAuth-Scopes', '')
    except (urllib.error.URLError, OSError, ValueError) as reason:
        raise Refused(f'GitHub does not say whose login it is: {reason}') from None


def login(name, expected=None):
    """Give a factory a GitHub login, or a new one. Its lanes may go on: gh and Git read it each time. `expected` is the
    factory its caller began with, when it took other steps before."""
    with approving():  # So nobody deletes it meanwhile.
        container, factory = factory_of(name)
        if expected not in (None, factory):
            raise Refused(f'{name} is another factory now; repeat this')
        token = _obtain()
        user, scopes = _user(token)
        who = ' '.join((user.get('name') or user['login']).split())
        in_factory(container, STORE, input=f'{token}\n{who}\n{user["id"]}+{user["login"]}@users.noreply.github.com\n')
    return f'{name} uses GitHub as {user["login"]}, with the permissions {scopes}'
