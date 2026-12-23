"""The models' logins (ADR-042). OMP uses this machine's login through one gateway, where each factory has a client of its
own, limited to a list of models. Claude Code uses a token of its own per factory. This machine keeps neither: only the
digest of the first, and which factory was given the second and when."""
import datetime
import hashlib
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.request

from . import claude_token, units
from .host import SOURCE, Refused, alone, ask, factory_of, in_factory, record, run, state_folder
from .ssh import reach

GATEWAY, BROKER = '127.0.0.1:3038', '127.0.0.1:3039'  # In a factory, the first is the forward to the same address here.
GATEWAY_UNIT, BROKER_UNIT, FORWARD_UNIT = (f'software-factory-{name}' for name in ('gateway', 'broker', 'forward-'))
PROVIDER = 'openai-codex'
MODEL = re.compile(PROVIDER + r'/[A-Za-z0-9][A-Za-z0-9._-]*')  # Never a pattern: the gateway accepts provider/*.
TOKEN = re.compile(r'[a-f0-9]{64}')
OMP = '/factory/home/.omp/agent'
CLAUDE = '/factory/home/.config/software-factory'
# The configuration is the owner's, except for what a lane needs: no first setup (3 is that of the OMP the Dockerfile pins),
# and no tunnel, with which OMP ends a turn when the connection drops. Nor its question about sending reports, which
# would open in the middle of a lane, unless the owner answered it.
CONFIGURE = f'''set -e
umask 077
mkdir -p {OMP}
new=$(mktemp {OMP}/models.XXXXXX)
trap 'rm -f "$new"' EXIT
cat > "$new"
mv -T "$new" {OMP}/models.yml
omp config set setupVersion 3 > /dev/null
omp config set providers.deltaTunnel false > /dev/null
grep -qs autoqaConsent {OMP}/config.yml || omp config set dev.autoqaConsent denied > /dev/null
'''
HELD = f"sed -n 's/^ *apiKey: //p' {OMP}/models.yml 2>/dev/null || true"
STORE = f'''set -e
umask 077
mkdir -p {CLAUDE}
new=$(mktemp {CLAUDE}/claude.XXXXXX)
trap 'rm -f "$new"' EXIT
cat > "$new"
mv -T "$new" {CLAUDE}/claude.token
'''
# The factory's own CLI reads its map. A project that cannot answer prints null.
MAPS = '''for factory in /factory/work/*/.software-factory/bin/factory; do
    if [ -x "$factory" ]; then "$factory" runtime models | jq -c .data.omp; fi
done
'''
AGENTS = 'herdr agent list 2>/dev/null || true'  # Without a server there is no pane, and so no lane.


def _file(name, empty):
    """One of this machine's own records, and its path."""
    path = state_folder() / name
    return path, json.loads(path.read_text()) if path.exists() else empty


def _clients(factory=''):
    """The gateway's clients, and the names of a factory's: one, or two while the first is being replaced."""
    path, clients = _file('sandbox-clients.json', {})
    return path, clients, [name for name in clients if name.startswith(f'{factory}.')]


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _answers(address, unit):
    """Wait for a program of this machine to say that it works."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(30):
        try:
            with opener.open(f'http://{address}', timeout=5):
                return
        except (urllib.error.URLError, OSError):
            time.sleep(1)
    raise Refused(f'{unit} does not answer; see `journalctl --user -u {unit}`')


def _connect(name):
    """The broker, which holds this machine's OMP login, the gateway, and the way to it from a factory."""
    with alone():
        path, clients, _ = _clients()
        if not path.exists():
            record(path, clients)
        units.keep(BROKER_UNIT, ['omp', 'auth-broker', 'serve', f'--bind={BROKER}'])
        _answers(f'{BROKER}/v1/healthz', BROKER_UNIT)
        units.keep(GATEWAY_UNIT, ['omp', 'auth-gateway', 'serve', f'--bind={GATEWAY}', f'--clients={path}'],
                   OMP_AUTH_BROKER_URL=f'http://{BROKER}')
        _answers(f'{GATEWAY}/healthz', GATEWAY_UNIT)
    units.keep(FORWARD_UNIT + name, [*reach(name), '-o', 'ExitOnForwardFailure=yes', '-N', '-R', f'{GATEWAY}:{GATEWAY}',
                                     'factory@127.0.0.1'])


def _accepted(container, token, models):
    """Wait until the gateway, which reads its clients every ten seconds, offers a factory these models."""
    missing = set(models)
    for _ in range(30):
        answer = ask(container, f'http://{GATEWAY}/v1/models', f'header = "Authorization: Bearer {token}"\n')
        missing = set(models) - {one['id'] for one in answer['data']} if answer else missing
        if answer and not missing:
            return
        time.sleep(1)
    raise Refused(f'the gateway does not offer {", ".join(sorted(missing))}. This machine may need '
                  f'`omp auth-broker login {PROVIDER}`, or have no access to that model')


def _configure(container, token):
    in_factory(container, CONFIGURE, input='providers:\n'
               f'  {PROVIDER}:\n    baseUrl: http://{GATEWAY}\n    transport: pi-native\n    apiKey: {token}\n')


def _shipped():
    """The models of the map this checkout installs, for a factory that has no clone yet."""
    models = json.loads(run(SOURCE / 'bin/factory', 'runtime', 'models'))['data']['omp']
    return [model for model in models if MODEL.fullmatch(model)]


def _omp(name, container, factory):
    """A new client with the models of the one it replaces, which goes only once the factory has the new one."""
    _connect(name)
    token = secrets.token_hex(32)
    fresh = f'{factory}.{_digest(token)[:8]}'
    with alone():
        path, clients, held = _clients(factory)
        models = sorted({model for client in held for model in clients[client]['models']}) or _shipped()
        record(path, {**clients, fresh: dict(tokenSha256=_digest(token), models=models)})
        try:
            _accepted(container, token, models)
        except BaseException:
            record(path, clients)
            raise
        _configure(container, token)  # If this fails, both clients stay until the next login.
        record(path, {client: entry for client, entry in clients.items() if client not in held}
               | {fresh: dict(tokenSha256=_digest(token), models=models)})
    return f'OMP of {name} may use {", ".join(models)}'


def _claude(name, container, factory):
    token = claude_token.obtain()
    now = datetime.datetime.now()
    given = f'{name}, approved on {now:%Y-%m-%d at %H:%M}'
    with alone():
        path, tokens = _file('sandbox-claude.json', dict(held={}, withdraw=[]))
        # Until the factory has it, it is one more to withdraw.
        record(path, {**tokens, 'withdraw': [*tokens['withdraw'], given]})
        in_factory(container, STORE, input=f'{token}\n{now:%Y-%m-%d}\n')
        replaced = [tokens['held'][factory]] if factory in tokens['held'] else []
        record(path, dict(held={**tokens['held'], factory: given}, withdraw=[*tokens['withdraw'], *replaced]))
    return f'Claude Code of {name} has its own token, for a year'


def login(name, only=None):
    container, factory = factory_of(name)
    try:
        agents = json.loads(in_factory(container, AGENTS) or '{"result": {"agents": []}}')['result']['agents']
    except (ValueError, KeyError, TypeError):
        raise Refused(f'the Herdr of {name} does not say which agents are open') from None
    if agents:
        raise Refused(f'{name} has {len(agents)} agents open, which would go on with the login they started with. Close them, or '
                      'stop the factory and start it')
    does = {'omp': _omp, 'claude': _claude}
    return '\n'.join([*(does[one](name, container, factory) for one in ([only] if only else does)), *pending()])


def resume(name):
    """After a start: the gateway and the way to it, and OMP's configuration again, with the client the factory has."""
    container, factory = factory_of(name)
    _connect(name)
    token = in_factory(container, HELD).strip()
    _, clients, held = _clients(factory)
    if not TOKEN.fullmatch(token) or _digest(token) not in [clients[client]['tokenSha256'] for client in held]:
        raise Refused(f'its OMP has no login of its own; use `factory-sandbox login {name} omp`')
    _configure(container, token)


def models(name):
    """Add to a factory's list the models its map names, once the operator agrees. It takes none away: a lane that is
    still working, or its retry, keeps its model whatever the map says now."""
    container, factory = factory_of(name)
    found = [json.loads(line) for line in in_factory(container, MAPS).splitlines()]
    if not found or None in found:
        raise Refused(f'no project of {name} in /factory/work says which models it uses; see `factory runtime models` there')
    named = {model for one in found for model in one}
    foreign = [model for model in named if not MODEL.fullmatch(model)]
    if foreign:
        # ascii(), because whoever edits the map must not write on this terminal.
        raise Refused(f'a factory in a container uses OMP only with {PROVIDER}: {", ".join(map(ascii, sorted(foreign)))}')
    _, clients, held = _clients(factory)
    if not held:
        raise Refused(f'{name} has no OMP login; use `factory-sandbox login {name} omp`')
    allowed = {model for client in held for model in clients[client]['models']}
    added = sorted(named - allowed)
    if not added:
        return f'{name} may already use the models of its map: {", ".join(sorted(named))}'
    print(f'{name} may use {", ".join(sorted(allowed))}.\nIts map also names {", ".join(added)}.\n'
          'Type yes to let it use them too: ', end='', file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != 'yes':
        raise Refused(f'the models of {name} stay as they are')
    with alone():
        path, clients, held = _clients(factory)
        record(path, {client: {**entry, 'models': sorted({*entry['models'], *added})} if client in held else entry
                      for client, entry in clients.items()})
    _accepted(container, in_factory(container, HELD).strip(), added)
    return f'{name} may now use {", ".join(added)} too'


def pause(name):
    units.end(FORWARD_UNIT + name)


def forget(name, factory):
    """End what this machine does for a factory that is being deleted."""
    pause(name)
    with alone():
        path, clients, held = _clients(factory)
        clients = {client: entry for client, entry in clients.items() if client not in held}
        if held:
            record(path, clients)
        if not clients:
            units.end(GATEWAY_UNIT)
            units.end(BROKER_UNIT)
        path, tokens = _file('sandbox-claude.json', dict(held={}, withdraw=[]))
        if factory in tokens['held']:
            given = tokens['held'].pop(factory)
            record(path, dict(held=tokens['held'], withdraw=[*tokens['withdraw'], given]))


def pending():
    """The Claude tokens that no factory uses any more. Only their owner can withdraw them."""
    waiting = _file('sandbox-claude.json', dict(withdraw=[]))[1]['withdraw']
    return ['Withdraw these Claude Code tokens in the settings of your Claude account, then use `factory-sandbox withdrawn`:',
            *(f'  {given}' for given in waiting)] if waiting else []


def withdrawn():
    waiting = pending()
    if not waiting:
        return 'No Claude Code token waits to be withdrawn'
    print('\n'.join(waiting), '\nType yes if you have withdrawn all of them: ', end='', file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != 'yes':
        raise Refused('they stay on the list')
    with alone():
        path, tokens = _file('sandbox-claude.json', dict(held={}, withdraw=[]))
        record(path, {**tokens, 'withdraw': [given for given in tokens['withdraw'] if f'  {given}' not in waiting]})
    return 'Noted'
