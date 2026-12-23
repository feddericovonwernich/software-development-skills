"""The model logins of a factory in a container, which `factory-sandbox` of its host gives it (ADR-042)."""
import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import urllib.error
import urllib.request

import yaml

GATEWAY = 'http://127.0.0.1:3038'
PROVIDER = 'openai-codex'
_TOKEN = re.compile(r'sk-ant-oat[0-9]{2}-[A-Za-z0-9_-]{40,}')


def gateway_models():
    """The models the host's gateway offers this factory; None when it refuses the factory's client, or there is none.
    OSError when it does not answer."""
    try:
        written = yaml.safe_load((Path.home() / '.omp/agent/models.yml').read_text())
        token = written['providers'][PROVIDER]['apiKey']
    except (FileNotFoundError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(f'{GATEWAY}/v1/models', headers={'Authorization': f'Bearer {token}'}),
                         timeout=20) as answer:
            return {one['id'] for one in json.load(answer)['data']}
    except urllib.error.HTTPError as refusal:
        if refusal.code in (401, 403):
            return None
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise OSError('the gateway gave no list of models') from exc


def claude_token():
    """The factory's Claude Code token and the day it was approved; None when it has none in a private file. The launcher,
    software-factory-claude, accepts the same files."""
    path = Path.home() / '.config/software-factory/claude.token'
    try:
        found = path.lstat()
        if not stat.S_ISREG(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o777 != 0o600:
            return None
        token, day = path.read_text().split()
        date = datetime.date.fromisoformat(day)
        return (token, date) if _TOKEN.fullmatch(token) and day == date.isoformat() else None
    except (FileNotFoundError, ValueError):
        return None


def claude_accepts(token, model):
    """Whether Claude Code answers with this token, for one short request: True, False when the login is refused, or
    what it said when something else is wrong."""
    environment = {name: value for name, value in os.environ.items() if not name.startswith(('ANTHROPIC_', 'CLAUDE_CODE_'))}
    try:
        done = subprocess.run(['claude', '-p', '--model', model, '--output-format', 'json', '--tools', '', '--strict-mcp-config',
                               '--setting-sources', '', '--no-session-persistence', 'Reply with exactly: OK'],
                              env={**environment, 'CLAUDE_CODE_OAUTH_TOKEN': token}, cwd='/', stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120)
        answer = json.loads(done.stdout)
        if not answer['is_error']:
            return True
        return False if answer.get('api_error_status') in (401, 403) else str(answer.get('result'))[:300]
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return 'it gave no answer'
