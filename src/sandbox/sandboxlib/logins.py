"""The models' logins (ADR-042). OMP uses this machine's login through one gateway, where each factory has a client of its
own, limited to a list of models. Claude Code uses a token of its own per factory. This machine keeps neither: only the
digest of the first, and which factory was given the second and when."""
import contextlib
import datetime
import fcntl
import hashlib
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.request

from . import claude_token, units
from .host import SOURCE, Interrupted, Refused, alone, ask, factory_of, in_factory, record, run, state_folder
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
MAPS = '''for factory in /factory/work/*/.software-factory/bin/factory /factory/home/*/.software-factory/bin/factory; do
    if [ -x "$factory" ]; then "$factory" runtime models | jq -c 'if .ok then .data.omp // [] else null end'; fi
done
'''
# Without a Herdr there is no pane, and so no lane. One that does not answer may have some.
AGENTS = '''pgrep -u "$(id -u)" -x herdr > /dev/null
case $? in
    0) herdr agent list ;;
    1) echo '{"result": {"agents": []}}' ;;
    *) exit 1 ;;
esac'''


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


def _offered(container, token, wanted):
    """The models the gateway offers a factory, once they include those wanted or a while has passed, because it reads its
    clients every ten seconds. None when it does not know the token."""
    offered = None
    for _ in range(30):
        answer = ask(container, f'http://{GATEWAY}/v1/models', f'header = "Authorization: Bearer {token}"\n')
        offered = {one['id'] for one in answer['data']} if answer else None
        if offered is not None and offered >= set(wanted):
            break
        time.sleep(1)
    return offered


def _missing(models):
    return (f'The gateway does not offer {", ".join(sorted(models))}. This machine may need `omp auth-broker login {PROVIDER}`, '
            'or its account or its version of OMP may not have that model')


def _configure(container, token):
    in_factory(container, CONFIGURE, input='providers:\n'
               f'  {PROVIDER}:\n    baseUrl: http://{GATEWAY}\n    transport: pi-native\n    apiKey: {token}\n')


def _shipped():
    """The models of the map this checkout installs, for a factory that has no clone yet."""
    models = json.loads(run(SOURCE / 'bin/factory', 'runtime', 'models'))['data']['omp']
    return [model for model in models if MODEL.fullmatch(model)]


def _own(container, factory):
    """The client in a factory's OMP, unless it is not one of this factory's: a copied volume holds the original's."""
    token = in_factory(container, HELD).strip()
    _, clients, held = _clients(factory)
    return token if TOKEN.fullmatch(token) and _digest(token) in [clients[client]['tokenSha256'] for client in held] else None


def _omp(name, container, factory):
    """A new client with the models of the one it replaces, which goes only once the factory has the new one."""
    with alone():
        if not _own(container, factory):
            in_factory(container, f'rm -f {OMP}/models.yml')  # It would work through the forward, even if this fails.
    _connect(name)
    token = secrets.token_hex(32)
    fresh = f'{factory}.{_digest(token)[:8]}'
    with alone():
        path, clients, held = _clients(factory)
        models = sorted({model for client in held for model in clients[client]['models']}) or _shipped()
        entry = dict(tokenSha256=_digest(token), models=models)
        record(path, {**clients, fresh: entry})
        try:
            offered = _offered(container, token, models)
            if not offered:
                raise Refused(_missing(models))
        except BaseException:
            record(path, clients)
            raise
        _configure(container, token)  # If this fails, both clients stay until the next login.
        record(path, {**{client: kept for client, kept in clients.items() if client not in held}, fresh: entry})
    # One that is gone must not keep a client that may have leaked.
    missing = set(models) - offered
    return '\n'.join([f'OMP of {name} may use {", ".join(models)}', *([_missing(missing)] if missing else [])])


def _tokens():
    """Which Claude token each factory has, those a login that has not finished may have made, and those to withdraw."""
    path, tokens = _file('sandbox-claude.json', {})
    return path, {**dict(held={}, unfinished={}, withdraw=[]), **tokens}


@contextlib.contextmanager
def approving():
    """One approval at a time, which can take minutes: other changes to factories go on meanwhile, except a deletion."""
    with (state_folder() / 'sandbox-claude.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('a Claude Code login is under way in another terminal; finish it first') from None
        yield


def _claude(name, container, factory):
    claude_token.check()
    given = f'{name}, approval opened on {datetime.datetime.now():%Y-%m-%d at %H:%M:%S}'
    with approving():
        if factory_of(name) != (container, factory):
            raise Refused(f'{name} is another factory now; repeat this')
        # Noted before you approve it: from then on it may exist, whatever happens here.
        with alone():
            path, tokens = _tokens()
            before = tokens['unfinished'].get(factory, [])
            record(path, {**tokens, 'unfinished': {**tokens['unfinished'], factory: [*before, given]}})
        try:
            token = claude_token.obtain()
        except (Refused, Interrupted):
            with alone():
                path, tokens = _tokens()
                others = {one: made for one, made in tokens['unfinished'].items() if one != factory}
                record(path, {**tokens, 'withdraw': [*tokens['withdraw'], given],
                              'unfinished': {**others, factory: before} if before else others})
            raise
        in_factory(container, STORE, input=f'{token}\n{datetime.date.today()}\n')
        with alone():
            path, tokens = _tokens()
            replaced = [tokens['held'].pop(factory)] if factory in tokens['held'] else []
            tokens['unfinished'].pop(factory)
            record(path, {**tokens, 'held': {**tokens['held'], factory: given},
                          'withdraw': [*tokens['withdraw'], *replaced, *before]})
    return f'Claude Code of {name} has its own token, for a year'


def login(name, only=None):
    container, factory = factory_of(name)
    try:
        agents = json.loads(in_factory(container, AGENTS))['result']['agents']
        if not isinstance(agents, list):
            raise ValueError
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

    def own():
        token = _own(container, factory)
        if not token:
            pause(name)
            raise Refused(f'its OMP has no login of its own; use `factory-sandbox login {name} omp`')
        return token

    with alone():  # Between its two readings a login could replace the client.
        own()
    _connect(name)
    with alone():  # Or meanwhile.
        _configure(container, own())


def models(name):
    """Add to a factory's list the models its map names, once the operator agrees. It takes none away: a lane that is
    still working, or its retry, keeps its model whatever the map says now."""
    container, factory = factory_of(name)
    found = [json.loads(line) for line in in_factory(container, MAPS).splitlines()]
    if not found or None in found:
        raise Refused(f'no project of {name} in /factory/work or /factory/home says which models it uses; see '
                      '`factory runtime models` there')
    named = {model for one in found for model in one}
    foreign = [model for model in named if not MODEL.fullmatch(model)]
    if foreign:
        # ascii(), because whoever edits the map must not write on this terminal.
        raise Refused(f'a factory in a container uses OMP only with {PROVIDER}: {", ".join(map(ascii, sorted(foreign)))}')
    _, clients, held = _clients(factory)
    if len(held) != 1:  # None, or also one that a login which was cut had to remove.
        raise Refused(f'{name} has no finished OMP login; use `factory-sandbox login {name} omp`')
    allowed = {model for client in held for model in clients[client]['models']}
    added = sorted(named - allowed)
    token = _own(container, factory)
    if not token:
        raise Refused(f'the OMP of {name} has no login of its own; use `factory-sandbox login {name} omp`')
    if not added:
        missing = named - (_offered(container, token, named) or set())
        if missing:
            raise Refused(f'{name} may use every model of its map, but not all of them work. {_missing(missing)}')
        return f'{name} may already use the models of its map: {", ".join(sorted(named))}'
    print(f'{name} may use {", ".join(sorted(allowed))}.\nIts map also names {", ".join(added)}.\n'
          'Type yes to let it use them too: ', end='', file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != 'yes':
        raise Refused(f'the models of {name} stay as they are')
    with alone():
        path, clients, held = _clients(factory)
        if len(held) != 1 or _own(container, factory) != token:
            raise Refused(f'the login of {name} changed meanwhile; use `factory-sandbox login {name} omp` or repeat this')
        try:
            record(path, {client: {**entry, 'models': sorted({*entry['models'], *added})} if client in held else entry
                          for client, entry in clients.items()})
            missing = set(added) - (_offered(container, token, added) or set())
            if missing:
                raise Refused(f'the models of {name} stay as they are. {_missing(missing)}')
        except BaseException:
            record(path, clients)
            raise
    return f'{name} may now use {", ".join(added)} too'


def pause(name):
    units.end(FORWARD_UNIT + name)


def forget(name, factory):
    """End what this machine does for a factory that is being deleted, under `approving`."""
    with alone():
        path, clients, held = _clients(factory)
        clients = {client: entry for client, entry in clients.items() if client not in held}
        if held:
            record(path, clients)
        path, tokens = _tokens()
        given = [*tokens['unfinished'].pop(factory, []), *([tokens['held'].pop(factory)] if factory in tokens['held'] else [])]
        if given:
            record(path, {**tokens, 'withdraw': [*tokens['withdraw'], *given]})
        for unit in [FORWARD_UNIT + name, *([] if clients else [GATEWAY_UNIT, BROKER_UNIT])]:
            try:
                units.end(unit)
            except Refused as reason:  # Without its client it opens nothing, and the factory has to go.
                print(f'factory-sandbox: {unit} may still run: {reason}', file=sys.stderr)


def pending():
    """What only the owner can do about Claude tokens: withdraw those that no factory uses, and repeat a login that did not
    finish, after which this machine cannot tell which token the factory has."""
    tokens = _tokens()[1]
    steps = [f'The last Claude Code login of {given[-1].partition(",")[0]} has not finished. If it was cut, repeat `factory-sandbox '
             'login` before you withdraw any token of it' for given in tokens['unfinished'].values()]
    if tokens['withdraw']:
        steps += ['Withdraw these Claude Code tokens in the settings of your Claude account, if they are there, then use '
                  '`factory-sandbox withdrawn`:', *(f'  {given}' for given in tokens['withdraw'])]
    return steps


def withdrawn():
    waiting = _tokens()[1]['withdraw']
    if not waiting:
        return 'No Claude Code token waits to be withdrawn'
    print('\n'.join(pending()), '\nType yes if you have withdrawn all of them: ', end='', file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != 'yes':
        raise Refused('they stay on the list')
    with alone():
        path, tokens = _tokens()
        record(path, {**tokens, 'withdraw': [given for given in tokens['withdraw'] if given not in waiting]})
    return 'Noted'
