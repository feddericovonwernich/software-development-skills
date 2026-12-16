"""Drive only the pinned verifier session and retain external observations."""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
from uuid import UUID, uuid4

from verification.core import event, events


SETTLED = {'idle', 'done', 'blocked'}
STATUSES = SETTLED | {'working', 'unknown'}
RECORD = re.compile(
    r'(?:factory-run|ticket-run|round|dispatch|verdict|final-verification-report|'
    r'ticket-dispatch|outcome|question|answer)(?:-\d+)?\.md|(?:delivery|layout)\.json'
)
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORDS = 256


def _command(args, *, timeout=10, **kwargs):
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors='replace', timeout=timeout, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f'{args[0]}: command unavailable or timed out') from exc


def _herdr(*args, timeout=10):
    if os.environ.get('HERDR_ENV') != '1':
        raise ValueError('Live verification must run inside Herdr')
    result = _command(['herdr', *args], timeout=timeout)
    if result.returncode == 0:
        # pane run acknowledges with exit status only. Launch still verifies the live session.
        if args[:2] == ('pane', 'run') and not result.stdout.strip():
            return {}
        try:
            data = json.loads(result.stdout)['result']
            if isinstance(data, dict):
                return data
        except (ValueError, KeyError, TypeError):
            pass
    raise ValueError(f'Herdr {args[0]} {args[1]} did not return a successful result')


def preflight(model):
    if os.environ.get('HERDR_ENV') != '1':
        raise ValueError('Live verification must run inside Herdr')
    if not isinstance(model, str) or not re.fullmatch(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f]+', model):
        raise ValueError('Expected an exact provider/model')
    for tool in ('herdr', 'omp', 'bun', 'git', 'jq'):
        if not shutil.which(tool):
            raise ValueError(f'Missing required executable: {tool}')
    provider, model_id = model.split('/', 1)
    result = _command(['omp', 'models', 'find', model_id, '--json', '--no-extensions'])
    try:
        available = result.returncode == 0 and any(
            (item['provider'], item['id']) == (provider, model_id)
            for item in json.loads(result.stdout)['models']
        )
    except (ValueError, KeyError, TypeError):
        available = False
    if not available:
        raise ValueError('Exact model not found in the OMP catalog')
    _herdr('pane', 'current', '--current')
    return {'model': model, 'herdr': True}


def _project(manifest):
    project = Path(manifest['project'])
    if not project.is_absolute() or not re.fullmatch(r'[0-9a-f]{32}', manifest['id']):
        raise ValueError('Invalid project or factory run ID')
    return project


def _live(pin, *, timeout=10):
    result = _herdr('agent', 'get', pin['pane'], timeout=timeout)
    return _verified_agent(pin, result)


def _verified_agent(pin, result):
    agent = result.get('agent')
    if not isinstance(agent, dict):
        raise ValueError('Recorded pane has no verified OMP agent')
    if (not _matches_session(pin, agent.get('agent_session'))
            or (agent.get('workspace_id'), agent.get('pane_id'), agent.get('terminal_id'), agent.get('cwd'))
            != (pin['workspace'], pin['pane'], pin['terminal'], pin['project'])
            or agent.get('agent_status') not in STATUSES):
        raise ValueError('Live OMP identity does not match the recorded launch')
    return agent


def _matches_session(pin, session):
    if (not isinstance(session, dict) or session.get('source') != 'herdr:omp'
            or session.get('agent') != 'omp'):
        return False
    value = session.get('value')
    if session.get('kind') == 'id':
        return value == pin['session']
    if session.get('kind') != 'path' or not isinstance(value, str):
        return False
    path = Path(value)
    try:
        return (path.is_absolute() and path.is_relative_to(pin['session_dir'])
                and path.name.endswith(f"_{pin['session']}.jsonl") and path.resolve() == path)
    except (OSError, ValueError, RuntimeError):
        return False


def _pin(history, manifest):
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
                or kind == 'relocated' and current['session_dir'] != pin['session_dir']):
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
    root = project / '.software-factory'
    wrapper = root / 'bin/software-factory-omp'
    skill = root / 'skills/software-development/software-factory-orchestrator/SKILL.md'
    if not os.access(wrapper, os.X_OK) or not skill.is_file() or root.resolve() != root:
        raise ValueError('Installed factory wrapper or skill is missing')
    installer = root / 'bin/install-software-factory'
    build = _command([str(installer), 'build-id'], cwd=project)
    if build.returncode or build.stdout.strip() != installed[0]:
        raise ValueError('Installed factory build does not match the recorded build')
    extension = root / 'extensions/factory-trace'
    deps = _command(['bun', 'install', '--cwd', str(extension), '--frozen-lockfile', '--ignore-scripts'],
                    cwd=project, timeout=60)
    if deps.returncode:
        raise ValueError('Could not install the pinned factory tracing dependencies')

    run_id = manifest['id']
    session = str(uuid4() if restart else UUID(hex=run_id))
    reset = manifest.get('scenario') in ('reset', 'upgrade', 'upgrade-complex')
    # Owner decisions and native upgrade authorization require an independent planning transcript.
    external = reset or manifest.get('scenario') in ('restart', 'review-upgrade')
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
    args = ['workspace', 'create', '--cwd', str(project), '--label', label, '--no-focus']
    for key, value in env.items():
        args.extend(('--env', f'{key}={value}'))
    created = _herdr(*args)
    try:
        workspace = created['workspace']['workspace_id']
        pane = created['root_pane']
        pin = {'workspace': workspace, 'pane': pane['pane_id'], 'terminal': pane['terminal_id'],
               'project': str(project), 'session': session, 'session_dir': str(sessions), 'name': name}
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
    command = shlex.join(['exec', str(wrapper), f"--model={manifest['model']}",
                          f'--session-id={session}', f'--session-dir={sessions}',
                          '--append-system-prompt', f'Use the software-factory-orchestrator skill. Read and follow {skill}. '
                          f'{channel}'])
    _herdr('pane', 'run', pin['pane'], command)
    deadline = time.monotonic() + min(30, manifest['limit_seconds'])
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            agent = _live(pin, timeout=min(remaining, 2))
        except ValueError:
            pass
        else:
            if agent['agent_status'] in SETTLED:
                return {**pin, 'status': agent['agent_status']}
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    raise ValueError('OMP launch did not settle; observe the recorded pane, do not relaunch')


def send(run, manifest, text, intervention=False):
    if (not isinstance(text, str) or not text.strip() or text.startswith('-') or len(text.encode('utf-8')) > 32768
            or re.search(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', text)):
        raise ValueError('Expected nonempty bounded prompt text without leading dashes or terminal control characters')
    history = events(run)
    pin = _pin(history, manifest)
    pending = set()
    for entry in history:
        if entry['kind'] in {'customer_intent', 'intervention_intent'}:
            pending.add(entry['message'])
        elif entry['kind'] in {'customer', 'intervention'}:
            pending.discard(entry['message'])
    if pending:
        raise ValueError('Prior message submission is uncertain; inspect retained evidence before proceeding')
    agent = _live(pin)
    if agent.get('name') is None and _ready(pin, agent):
        _herdr('agent', 'rename', pin['pane'], pin['name'])
        agent = _live(pin)
    if agent.get('name') != pin['name'] or not _ready(pin, agent):
        raise ValueError('Recorded agent is not in the assigned checkout at a settled prompt')
    kind = 'intervention' if intervention else 'customer'
    fields = {'message': uuid4().hex, 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
              'session': pin['session'], 'pane': pin['pane']}
    event(run, kind + '_intent', **fields)
    # The name is released on replacement; unlike a pane target it does not follow the next occupant.
    result = _herdr('agent', 'prompt', pin['name'], text)
    _verified_agent(pin, result)
    event(run, kind, **fields)
    return {'kind': kind, **fields}


def _ready(pin, agent):
    return (agent.get('foreground_cwd') in {None, pin['project']}
            and agent['agent_status'] in {'idle', 'done'})


def _git(checkout, *args):
    result = _command(['git', '--no-optional-locks', '-C', str(checkout), *args],
                      env={key: value for key, value in os.environ.items() if not key.startswith('GIT_')})
    if result.returncode:
        raise ValueError('Could not verify the assigned Git worktrees')
    return result.stdout


def checkouts(project):
    top, common = _git(project, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir').splitlines()
    if top != str(project) or project.resolve() != project:
        raise ValueError('Assigned project is not a canonical Git checkout')
    yield project
    for entry in _git(project, 'worktree', 'list', '--porcelain', '-z').split('\0'):
        if not entry.startswith('worktree '):
            continue
        checkout = Path(entry.removeprefix('worktree '))
        if checkout == project or not checkout.is_absolute() or not checkout.is_dir() or checkout.resolve() != checkout:
            continue
        try:
            identity = _git(checkout, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir')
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
    pin = _pin(events(run), manifest)
    result = {key: pin[key] for key in ('workspace', 'pane', 'session')}
    result.update(status=None, identity_verified=False)
    try:
        agent = _live(pin)
        wait = min(seconds, manifest['limit_seconds'])
        if wait and agent['agent_status'] not in SETTLED:
            try:
                _herdr('agent', 'wait', pin['pane'], '--timeout', str(wait * 1000), timeout=wait + 2)
            except ValueError:
                result['wait_unconfirmed'] = True
            agent = _live(pin)
        result.update(status=agent['agent_status'], identity_verified=True)
    except ValueError:
        result['identity_unverified'] = True
    result['evidence'] = _snapshot(run, project, manifest['id'], result)
    event(run, 'observation', **result)
    return result
