"""Drive only the pinned verifier session and retain external observations."""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import tempfile
import time
from uuid import UUID, uuid4

from verification import harness, processes
from verification.core import event, events


SETTLED = {'idle', 'done', 'blocked'}
STATUSES = SETTLED | {'working', 'unknown'}
RECORD = re.compile(
    r'(?:factory-run|ticket-run|round|dispatch|verdict|final-verification-report|'
    r'ticket-dispatch|outcome|question|answer)(?:-\d+)?\.md|(?:delivery|layout)\.json'
)
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORDS = 256


def preflight(model):
    if os.environ.get('HERDR_ENV') != '1':
        raise ValueError('Live verification must run inside Herdr')
    if not isinstance(model, str):
        return _claude_preflight(model)
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f]+', model):
        raise ValueError('Expected an exact provider/model')
    for tool in ('herdr', 'omp', 'bun', 'git', 'jq'):
        if not shutil.which(tool):
            raise ValueError(f'Missing required executable: {tool}')
    provider, model_id = model.split('/', 1)
    result = processes.command(['omp', 'models', 'find', model_id, '--json', '--no-extensions'])
    try:
        available = result.returncode == 0 and any(
            (item['provider'], item['id']) == (provider, model_id)
            for item in json.loads(result.stdout)['models']
        )
    except (ValueError, KeyError, TypeError):
        available = False
    if not available:
        raise ValueError('Exact model not found in the OMP catalog')
    processes.herdr('pane', 'current', '--current')
    return {'model': model, 'herdr': True}


def _claude_preflight(seat):
    """A coordinator seat on another harness than OMP: only Claude Code, whose id the candidate's pattern accepts."""
    try:
        name, model = harness.seat(seat)
    except ValueError as exc:
        raise ValueError(f'Expected an exact coordinator seat: {exc}') from exc
    if name == harness.OMP:
        return {**preflight(model), 'model': seat}
    for tool in ('herdr', 'bun', 'git', 'jq'):
        if not shutil.which(tool):
            raise ValueError(f'Missing required executable: {tool}')
    claude = harness.claude_preflight({'factoryOrchestrator': seat, 'worker': seat})
    processes.herdr('pane', 'current', '--current')
    return {'model': seat, 'herdr': True, 'claude': claude}


def seat(manifest):
    """(harness, model) of the run's coordinator seat."""
    return harness.seat(manifest['model'])


def _project(manifest):
    project = Path(manifest['project'])
    if not project.is_absolute() or not re.fullmatch(r'[0-9a-f]{32}', manifest['id']):
        raise ValueError('Invalid project or factory run ID')
    return project


def live_agent(pin, *, timeout=10):
    result = processes.herdr('agent', 'get', pin['pane'], timeout=timeout)
    return verified_agent(pin, result)


def pinned_harness(pin):
    """The harness a launch pin names; an OMP pin, as every pin before harnesses, names none."""
    return pin.get('harness', harness.OMP)


def verified_agent(pin, result):
    if pinned_harness(pin) != harness.OMP:
        return _verified_claude(pin, result)
    agent = result.get('agent')
    if not isinstance(agent, dict):
        raise ValueError('Recorded pane has no verified OMP agent')
    if (not matches_session(pin, agent.get('agent_session'))
            or (agent.get('workspace_id'), agent.get('pane_id'), agent.get('terminal_id'), agent.get('cwd'))
            != (pin['workspace'], pin['pane'], pin['terminal'], pin['project'])
            or agent.get('agent_status') not in STATUSES):
        raise ValueError('Live OMP identity does not match the recorded launch')
    return agent


def _verified_claude(pin, result):
    """A Claude Code coordinator is the session its launch named (ADR-027): Herdr detects `agent: claude` and
    reports no session reference, the installed CLI locates the pane whose foreground Claude Code was launched
    with that session id, and the lane host's receipt confirms Claude Code runs it now (ADR-029)."""
    agent = result.get('agent')
    if not isinstance(agent, dict) or agent.get('agent') != harness.CLAUDE:
        raise ValueError('Recorded pane has no verified Claude Code agent')
    reference = agent.get('agent_session')
    if ((reference is not None and not matches_session(pin, reference))
            or (agent.get('workspace_id'), agent.get('pane_id'), agent.get('terminal_id'), agent.get('cwd'))
            != (pin['workspace'], pin['pane'], pin['terminal'], pin['project'])
            or agent.get('agent_status') not in STATUSES
            or harness.receipt(pin) is None or locate(pin)['pane_id'] != pin['pane']):
        raise ValueError('Live Claude Code identity does not match the recorded launch')
    return agent


def locate(pin):
    """The Herdr agent row that runs the pinned session, wherever it moved, as the installed CLI locates it."""
    project = Path(pin['project'])
    cli = project / '.software-factory/bin/factory'
    result = processes.command([str(cli), '--root', str(project), 'runtime', 'locate', pin['pane'],
                                '--id', pin['session'], '--harness', pinned_harness(pin)], cwd=project, timeout=20)
    try:
        data = json.loads(result.stdout)
        located = data['data'] if data['ok'] is True and not result.returncode else {}
    except (ValueError, KeyError, TypeError):
        located = {}
    agent = located.get('agent')
    if (located.get('status') not in STATUSES or not isinstance(agent, dict)
            or agent.get('pane_id') != located.get('pane')):
        raise ValueError('The installed factory did not locate the pinned session')
    return agent


def matches_session(pin, session):
    name = pinned_harness(pin)
    if (not isinstance(session, dict) or session.get('source') != f'herdr:{name}'
            or session.get('agent') != name):
        return False
    value = session.get('value')
    if session.get('kind') == 'id':
        return value == pin['session']
    if session.get('kind') != 'path' or not isinstance(value, str):
        return False
    if name != harness.OMP:
        return value == pin['transcript']
    path = Path(value)
    try:
        return (path.is_absolute() and path.is_relative_to(pin['session_dir'])
                and path.name.endswith(f"_{pin['session']}.jsonl") and path.resolve() == path)
    except (OSError, ValueError, RuntimeError):
        return False


def recorded_launch(history, manifest):
    pins = [entry for entry in history if entry['kind'] == 'launch']
    if len(pins) != 1 or pins[0]['project'] != manifest['project']:
        raise ValueError('No unique recorded live launch for this project')
    pin = pins[0]
    for kind, scenario in (('relocated', 'relocate'), ('restart_launch', 'restart')):
        changes = [row for row in history if row['kind'] == kind]
        if not changes:
            continue
        if len(changes) != 1 or manifest.get('scenario') != scenario:
            raise ValueError('Unexpected coordinator change')
        current, = changes
        if (current['project'] != pin['project'] or (current['session'] == pin['session']) != (kind == 'relocated')
                or current['pane'] == pin['pane'] or current['workspace'] == pin['workspace']
                or pinned_harness(current) != pinned_harness(pin)
                or kind == 'relocated' and current.get('session_dir') != pin.get('session_dir')):
            raise ValueError('Coordinator change does not match this exercise')
        pin = current
    return pin


def launch(run, manifest, *, restart=False):
    project = _project(manifest)
    history = events(run)
    kind = 'restart_launch' if restart else 'launch'
    if restart and (manifest['scenario'] != 'restart' or not history or history[-1]['kind'] != 'owner_stopped'):
        raise ValueError('Restart requires a confirmed stop at the planning checkpoint')
    if any(entry['kind'] in {kind + '_intent', kind} for entry in history):
        raise ValueError('Launch already attempted; inspect retained evidence, do not relaunch')
    installed = [entry['build'] for entry in history if entry['kind'] == 'installed']
    if len(installed) != 1 or not project.is_dir() or project.resolve() != project:
        raise ValueError('Launch requires the pinned installed project')
    preflight(manifest['model'])
    name, model = seat(manifest)
    claude = name == harness.CLAUDE
    # Any seat on Claude Code needs the trust, not just the coordinator's: the shipped map puts every Reviewer A
    # there (ADR-034), and an unattended reviewer cannot answer the dialog either.
    installed_map = json.loads((project / '.software-factory/bin/factory-models.json').read_bytes())
    if harness.CLAUDE in harness.seat_harnesses(installed_map) and not harness.trusted(project):
        raise ValueError(f'Claude Code has not trusted {project}, and an unattended lane cannot answer its '
                         'trust dialog. The verifier never accepts it for you: run `claude` there once, trust the '
                         'folder and exit, then launch')
    root = project / '.software-factory'
    # A Claude Code coordinator starts through the neutral lane entry point (ADR-030); OMP keeps its own launcher.
    wrapper = root / ('bin/software-factory-lane' if claude else 'bin/software-factory-omp')
    skill = root / 'skills/software-development/software-factory-orchestrator/SKILL.md'
    if (not os.access(wrapper, os.X_OK) or not skill.is_file() or root.resolve() != root
            or claude and not os.access(root / 'bin/software-factory-claude', os.X_OK)):
        raise ValueError('Installed factory wrapper or skill is missing')
    installer = root / 'bin/install-software-factory'
    build = processes.command([str(installer), 'build-id'], cwd=project)
    if build.returncode or build.stdout.strip() != installed[0]:
        raise ValueError('Installed factory build does not match the recorded build')
    extension = root / 'extensions/factory-trace'
    deps = processes.command(['bun', 'install', '--cwd', str(extension), '--frozen-lockfile', '--ignore-scripts'],
                    cwd=project, timeout=60)
    if deps.returncode:
        raise ValueError('Could not install the pinned factory tracing dependencies')

    run_id = manifest['id']
    session = str(uuid4() if restart else UUID(hex=run_id))
    reset = manifest.get('scenario') in ('reset', 'upgrade', 'upgrade-complex')
    # Owner decisions and native upgrade authorization require an independent planning transcript.
    external = reset or manifest.get('scenario') in ('restart', 'review-upgrade', 'retained-upgrade')
    if claude:
        # Claude Code keeps its transcripts in its own store, outside the project (ADR-027).
        sessions = None
        transcript = harness.transcript(project, session)
        if transcript is None:
            raise ValueError('The exercise project path is too long for a derivable Claude Code transcript')
    else:
        sessions = (Path(tempfile.mkdtemp(prefix=f'vf-owner-{run_id}-')) if external
                    else root / 'verification-sessions' / run_id)
        if sessions.resolve() != sessions:
            raise ValueError('Unsafe OMP session directory')
    name = f'vf-{run_id[:29]}'
    label = f'Factory verification {run_id}'
    event(run, kind + '_intent', project=str(project), label=label, session=session)
    state = os.environ.get('XDG_STATE_HOME') or str(Path.home() / '.local/state')
    env = {'XDG_STATE_HOME': state, 'SOFTWARE_FACTORY_RUN_ID': run_id,
           'SOFTWARE_FACTORY_COMPONENT': 'factory_orchestrator', 'SOFTWARE_FACTORY_PARENT_BUILD': installed[0],
           'SOFTWARE_FACTORY_CUSTOMER_CHANNEL': 'message-reset' if reset else 'message'}
    for key in ('parent_source_revision', 'traceparent', 'worker_name', 'ticket_id', 'assignment_id',
                'gate', 'round', 'assignment_role', 'attempt', 'review_mode', 'review_pair_id',
                'workflow_version', 'workflow_mode', 'review_start', 'audit_manifest'):
        env['SOFTWARE_FACTORY_' + key.upper()] = ''
    if claude:
        # The recorded harness wins (ADR-030); the launcher writes the receipt where the verifier reads it.
        env.update(SOFTWARE_FACTORY_HARNESS=harness.CLAUDE, XDG_RUNTIME_DIR=os.environ.get('XDG_RUNTIME_DIR', ''))
    args = ['workspace', 'create', '--cwd', str(project), '--label', label, '--no-focus']
    for key, value in env.items():
        args.extend(('--env', f'{key}={value}'))
    created = processes.herdr(*args)
    try:
        workspace = created['workspace']['workspace_id']
        pane = created['root_pane']
        pin = {'workspace': workspace, 'pane': pane['pane_id'], 'terminal': pane['terminal_id'],
               'project': str(project), 'session': session, 'session_dir': str(sessions), 'name': name}
        if claude:
            del pin['session_dir']
            pin.update(harness=harness.CLAUDE, transcript=str(transcript),
                       receipt=str(harness.lane_directory(env) / f'{session}.session.json'))
        if not all(isinstance(value, str) and value for value in pin.values()) or pane['workspace_id'] != workspace:
            raise ValueError('Herdr returned inconsistent launch identities')
    except (KeyError, TypeError) as exc:
        raise ValueError('Herdr failed to identify the newly created pane') from exc
    event(run, kind, **pin)
    if reset:
        decisions = ('historical inactivity and retry-round' if manifest['scenario'] != 'reset' else 'retry-round')
        channel = (f'Present {decisions} decisions only through native ask with the exact factory-generated form. '
                   'Never request or accept these decisions through a chat message. No other forms are available.')
    else:
        channel = 'The customer uses asynchronous messages. Ask questions in your final reply and wait for a response.'
    # Claude Code keeps its own session store: only OMP takes a session directory.
    store = [] if claude else [f'--session-dir={sessions}']
    command = shlex.join(['exec', str(wrapper), f'--model={model}', f'--session-id={session}', *store,
                          '--append-system-prompt', f'Use the software-factory-orchestrator skill. Read and follow {skill}. '
                          f'{channel}'])
    processes.herdr('pane', 'run', pin['pane'], command)
    deadline = time.monotonic() + min(30, manifest['limit_seconds'])
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            agent = live_agent(pin, timeout=min(remaining, 2))
        except ValueError:
            pass
        else:
            if agent['agent_status'] in SETTLED:
                return {**pin, 'status': agent['agent_status']}
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    raise ValueError(f"{'Claude Code' if claude else 'OMP'} launch did not settle; observe the recorded pane, do not relaunch")


def send(run, manifest, text, intervention=False):
    if (not isinstance(text, str) or not text.strip() or text.startswith('-') or len(text.encode('utf-8')) > 32768
            or re.search(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', text)):
        raise ValueError('Expected nonempty bounded prompt text without leading dashes or terminal control characters')
    history = events(run)
    pin = recorded_launch(history, manifest)
    pending = set()
    for entry in history:
        if entry['kind'] in {'customer_intent', 'intervention_intent'}:
            pending.add(entry['message'])
        elif entry['kind'] in {'customer', 'intervention'}:
            pending.discard(entry['message'])
    if pending:
        raise ValueError('Prior message submission is uncertain; inspect retained evidence before proceeding')
    agent = live_agent(pin)
    if agent.get('name') is None and ready(pin, agent):
        processes.herdr('agent', 'rename', pin['pane'], pin['name'])
        agent = live_agent(pin)
    if agent.get('name') != pin['name'] or not ready(pin, agent):
        raise ValueError('Recorded agent is not in the assigned checkout at a settled prompt')
    kind = 'intervention' if intervention else 'customer'
    fields = {'message': uuid4().hex, 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
              'session': pin['session'], 'pane': pin['pane']}
    event(run, kind + '_intent', **fields)
    # The name is released on replacement; unlike a pane target it does not follow the next occupant.
    result = processes.herdr('agent', 'prompt', pin['name'], text)
    verified_agent(pin, result)
    event(run, kind, **fields)
    return {'kind': kind, **fields}


def ready(pin, agent):
    return (agent.get('foreground_cwd') in {None, pin['project']}
            and agent['agent_status'] in {'idle', 'done'})


def checkouts(project):
    top, common = processes.git(project, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir').splitlines()
    if top != str(project) or project.resolve() != project:
        raise ValueError('Assigned project is not a canonical Git checkout')
    yield project
    for entry in processes.git(project, 'worktree', 'list', '--porcelain', '-z').split('\0'):
        if not entry.startswith('worktree '):
            continue
        checkout = Path(entry.removeprefix('worktree '))
        if checkout == project or not checkout.is_absolute() or not checkout.is_dir() or checkout.resolve() != checkout:
            continue
        try:
            identity = processes.git(checkout, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir')
        except ValueError:
            continue
        if identity.splitlines() == [str(checkout), common]:
            yield checkout


def _record_bytes(name, parent_fd):
    # Do not open symlinks, streams, or hardlinks to files outside the evidence scope.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_RECORD_BYTES:
            return None
        data = source.read(MAX_RECORD_BYTES + 1)
        return data if len(data) <= MAX_RECORD_BYTES else None


def _snapshot(run, project, run_id, observation):
    directory = Path(tempfile.mkdtemp(prefix='observation-', dir=run))
    records = []
    skipped = []
    try:
        for checkout in checkouts(project):
            source = checkout / '.sdlc/orchestrations' / run_id
            if source.resolve() != source or not source.is_dir():
                continue
            for parent, dirs, files, parent_fd in os.fwalk(source):
                dirs[:] = sorted(name for name in dirs if not name.startswith('.') and name not in {'artifact', 'evidence'})
                for name in sorted(files):
                    if not RECORD.fullmatch(name):
                        continue
                    path = Path(parent) / name
                    ref = {'checkout': str(checkout), 'source': path.relative_to(checkout).as_posix()}
                    if len(records) + len(skipped) >= MAX_RECORDS:
                        raise ValueError('Record snapshot limit reached')
                    try:
                        data = _record_bytes(name, parent_fd)
                    except OSError:
                        data = None
                    if data is None:
                        skipped.append(ref)
                        continue
                    copy = directory / f'{len(records):03d}-{name}'
                    with copy.open('xb') as output:
                        output.write(data)
                    records.append({**ref, 'path': copy.relative_to(run).as_posix(),
                                    'sha256': hashlib.sha256(data).hexdigest()})
    except (OSError, ValueError):
        observation['records_incomplete'] = True
    if skipped:
        observation['records_incomplete'] = True
    index = directory / 'snapshot.json'
    with index.open('x', encoding='utf-8') as output:
        json.dump({**observation, 'records': records, 'skipped': skipped}, output, indent=2)
    return index.relative_to(run).as_posix()


def observe(run, manifest, seconds):
    if type(seconds) is not int or not 0 <= seconds <= 300:
        raise ValueError('Expected whole seconds in 0..300')
    project = _project(manifest)
    pin = recorded_launch(events(run), manifest)
    result = {key: pin[key] for key in ('workspace', 'pane', 'session')}
    result.update(status=None, identity_verified=False)
    try:
        agent = live_agent(pin)
        wait = min(seconds, manifest['limit_seconds'])
        if wait and agent['agent_status'] not in SETTLED:
            try:
                processes.herdr('agent', 'wait', pin['pane'], '--timeout', str(wait * 1000), timeout=wait + 2)
            except ValueError:
                result['wait_unconfirmed'] = True
            agent = live_agent(pin)
        result.update(status=agent['agent_status'], identity_verified=True)
    except ValueError:
        result['identity_unverified'] = True
    result['evidence'] = _snapshot(run, project, manifest['id'], result)
    event(run, 'observation', **result)
    return result
