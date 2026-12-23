"""Commands, the lock and the factories of this machine."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time

SOURCE = Path(__file__).resolve().parents[2]
LABEL = 'software-factory.factory'
UUID = re.compile(r'[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}')
ATTEMPTS = 120
# The terminal closing or a request to end must undo a creation too, as Ctrl-C does.
INTERRUPTIONS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Refused(Exception):
    pass


class Interrupted(Exception):
    pass


def interrupted(number, frame):
    raise Interrupted('interrupted')


@contextlib.contextmanager
def uninterrupted():
    """For a short step that must not end halfway. What it runs needs a limit (`within`), which also keeps Ctrl-C from it."""
    handlers = {number: signal.signal(number, signal.SIG_IGN) for number in INTERRUPTIONS}
    try:
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


def run(*command, input=None, errors='strict', within=None):
    """What a command prints, line endings included. Its own diagnostics go to this program's. With a limit in seconds it runs
    apart from the terminal."""
    data = input.encode() if isinstance(input, str) else input
    with subprocess.Popen([str(part) for part in command], stdout=subprocess.PIPE,
                          stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL if within else None,
                          process_group=0 if within else None) as child:
        try:
            printed, _ = child.communicate(data, timeout=within)
        except subprocess.TimeoutExpired:
            child.kill()
            raise Refused(f'{Path(str(command[0])).name} {command[1]} took more than {within} seconds') from None
        except Interrupted:
            # Let it clean up: while it issues keys, software-factory-langfuse has a container that holds them.
            child.terminate()
            child.communicate()
            raise
    if child.returncode:
        raise Refused(f'{Path(str(command[0])).name} {command[1] if len(command) > 1 else ""} failed; see its error above')
    return printed.decode(errors=errors)


def in_factory(container, script, **options):
    return run('docker', 'exec', '--interactive', '--user', 'factory', container, 'sh', '-c', script, **options)


def factory_of(name):
    """The container behind a name, and the id of its factory. Its own network must be the only one, with its label."""
    state = json.loads(run('docker', 'container', 'inspect', name))[0]
    values = dict(item.split('=', 1) for item in state['Config']['Env'])
    factory = values.get('FACTORY_ID', '')
    if not UUID.fullmatch(factory):
        raise Refused(f'{name} is not the container of a factory: it has no FACTORY_ID')
    if not state['State']['Running']:
        raise Refused(f'{name} is not running; start it first')
    networks = list(state['NetworkSettings']['Networks'])
    labels = [(json.loads(run('docker', 'network', 'inspect', network))[0].get('Labels') or {}).get(LABEL)
              for network in networks]
    if labels != [factory]:
        raise Refused(f'{name} must be in one network, its own, with the label {LABEL}={factory}')
    return state['Id'], factory


def ask(container, url, header='', attempts=ATTEMPTS):
    """The JSON answer of a service from inside a factory, as its lanes will ask; None when it refuses the header."""
    for _ in range(attempts):
        answer = in_factory(container, "curl -q --config - --noproxy '*' --silent --max-time 5 --write-out '\\n%{http_code}' "
                            f'{url} || true', input=header)
        body, _, status = answer.rpartition('\n')
        if status == '200':
            try:
                return json.loads(body)
            except ValueError:
                raise Refused(f'what answers inside the container at {url} says nothing usable') from None
        if status.startswith('4'):
            return None
        time.sleep(1)
    raise Refused(f'nothing answers inside the container at {url}')


def state_folder():
    folder = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'software-factory'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid():
        raise Refused(f'{folder} must be a folder of yours and not a link')
    folder.chmod(0o700)
    return folder


def record(path, value):
    """Replace one of this machine's own files, which only you can read."""
    fresh = path.with_name(f'{path.name}.{os.getpid()}')
    fresh.unlink(missing_ok=True)
    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
        stream.write(json.dumps(value, indent=1))
    fresh.replace(path)


@contextlib.contextmanager
def alone():
    """One change to this machine's factories at a time."""
    with (state_folder() / 'sandbox.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def containers():
    """The factories of this machine: what Docker says of each container with the label and a port for SSH, which the
    container that prepares a volume lacks."""
    found = []
    for container in run('docker', 'ps', '--all', '--quiet', '--no-trunc', '--filter', f'label={LABEL}').split():
        with contextlib.suppress(Refused):  # One that ended meanwhile.
            found += json.loads(run('docker', 'container', 'inspect', container))
    return {one['Name'].lstrip('/'): one for one in found if (one['HostConfig'].get('PortBindings') or {}).get('22/tcp')}


def container_of(name):
    found = containers().get(name)
    if not found:
        raise Refused(f'there is no factory called {name}; see `factory-sandbox list`')
    return found


def port_of(found):
    return int(found['HostConfig']['PortBindings']['22/tcp'][0]['HostPort'])
