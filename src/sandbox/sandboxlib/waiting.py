"""Which factory waits for its owner, and for what, as seen from this machine (ADR-047)."""
import json
import re

from .host import AGENTS, SOURCE, Refused, run

# What a terminal obeys, and not what it shows. `isprintable` takes the single control characters away.
CODES = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|[ -/]*[0-~])|\x9b[0-?]*[ -/]*[@-~]')
LINES = 12
SECONDS = 20


def shown(line):
    """A line of a factory's screen for this terminal, with its accents and without control codes."""
    return ''.join(one for one in CODES.sub('', line).expandtabs(4) if one.isprintable()).rstrip()


def _inside(container, *command, input=''):
    return run('docker', 'exec', '--interactive', '--user', 'factory', container, 'timeout', SECONDS, *command,
               input=input, errors='replace', seconds=SECONDS + 5)  # Docker itself can hang too.


def _agents(container):
    found = json.loads(_inside(container, 'sh', '-c', AGENTS))['result']['agents']
    return [dict(state=str(one['agent_status']), pane=str(one['pane_id']), folder=str(one.get('foreground_cwd') or one.get('cwd') or ''),
                 name=str(one.get('name') or one.get('agent')), workspace=str(one.get('workspace_id'))) for one in found]


def _signs(container, folders):
    """What the projects of a factory show, by the reader that `bring` uses. The container needs nothing for it."""
    program = '\n'.join((SOURCE / path).read_text() for path in ('bin/factorylib/delivery/ticket/runs.py', 'sandbox/sandboxlib/signs.py'))
    found = json.loads(_inside(container, 'sh', '-c', 'exec python3 -I - "$@" /factory/work/* /factory/home/*', 'sh', *folders, input=program))
    return {str(project): dict(said) for project, said in found.items()}


def _screen(container, pane):
    try:
        lines = [shown(line) for line in _inside(container, 'herdr', 'agent', 'read', pane, '--source', 'visible').splitlines()]
    except Refused:
        return ['its screen could not be read']
    return [line for line in lines if line.strip()][-LINES:] or ['its screen is empty']


def _named(agent):
    return shown(f"{agent['name']} in workspace {agent['workspace']}")


def _details(project, said):
    return [shown(f'{project}: {line}') for line in (
        *said['runs'], *(f'{ticket}: {entry["found"][0]}' for ticket, entry in said['tickets'].items()), *said['refused'])]


def judge(agents, signs):
    """What a factory shows, the first that applies, and the details of it. None stands for what could not be read."""
    if agents is None:
        return 'unknown', ['its Herdr does not say which agents are open']
    blocked = [agent for agent in agents if agent['state'] == 'blocked']
    working = [agent for agent in agents if agent['state'] == 'working']
    unclear = [agent for agent in agents if agent['state'] not in ('blocked', 'working', 'idle', 'done')]
    beside = [f'the state of {_named(agent)} is unknown' for agent in unclear]
    if blocked:
        return 'waits for you', []
    errors = ['its projects could not be read'] if signs is None else [
        shown(f"{project}: {said['error']}") for project, said in signs.items() if 'error' in said]
    if errors or unclear and not working:
        return 'unknown', errors + beside
    if working:
        return 'works', beside
    found = [line for project, said in signs.items() for line in _details(project, said)]
    idle = [f'{_named(agent)} is idle, and may have asked something' for agent in agents]
    return ('stands still', found + idle) if found else ('quiet', idle)


def look(container, brief=False):
    """The state of a running factory and the lines below it. It decides nothing about a delivery."""
    try:
        agents = _agents(container)
    except (Refused, ValueError, KeyError, TypeError, AttributeError):
        agents = None
    signs = None
    try:
        signs = _signs(container, sorted({agent['folder'] for agent in agents or () if agent['folder'].startswith('/')}))
    except (Refused, ValueError, KeyError, TypeError, AttributeError):
        pass
    state, details = judge(agents, signs)
    for agent in agents or ():
        if agent['state'] == 'blocked':
            details.append(f'{_named(agent)} asks:')
            details += [] if brief else [f'    {line}' for line in _screen(container, agent['pane'])]
    return state, details
