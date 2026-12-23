"""Runtime routing for the native launcher and continuity watcher, and a Claude Code lane's harness files."""
import datetime
import os
from pathlib import Path
import re
import shutil

from . import _lanes, _runtime
from .. import runtime
from ..core import HOME, Failure
from ..delivery.assignment import COMPONENTS, REVIEW_MODES, coordinator_label, coordinator_name, process_seat

_SESSION = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def locate(args):
    refs = {k: v for k, v in (('id', args.id), ('path', args.path), ('harness', args.harness)) if v is not None}
    if (not _runtime._PANE.fullmatch(args.pane) or not all(refs.values())
            or args.path is not None and not Path(args.path).is_absolute()):
        raise Failure('runtime_identity', 'Expected a runtime pane and canonical session references')
    view = _runtime.snapshot()
    status, pane = _runtime.locate(view, args.pane, refs, args.root)
    return dict(status=status, pane=pane, agent=view[1][pane] if status not in ('unknown', 'missing') else None)


def seat(args):
    """The model seat a factory process starts with (the launcher reads its model from factory-models.json)."""
    if args.component not in COMPONENTS:
        raise Failure('runtime_identity', 'Expected a factory process component')
    return dict(seat=process_seat(args.component, args.gate, args.review_mode or None))


def lane(args):
    """The lane a factory process starts: its seat, the harness it runs on and its exact model (ADR-030)."""
    if args.component not in COMPONENTS:
        raise Failure('runtime_identity', 'Expected a factory process component')
    return _lanes.lane(process_seat(args.component, args.gate, args.review_mode or None),
                       harness=args.harness, model=args.model)


def harnesses(args):
    """The harnesses the model map uses, so that startup requires only their programs."""
    return dict(harnesses=_lanes.harnesses())


def models(args):
    """The models the map names, by harness: what a factory in a container needs its host to allow (ADR-042)."""
    return _lanes.models()


def logins(args):
    """Whether every harness of the map can answer in this container, before any lane starts (ADR-042). What its host has to
    do is in each refusal: `factory-sandbox` gives the logins, and only it can."""
    if not runtime.IDENTITY.exists():
        raise Failure('runtime_identity', 'Outside a container of a factory, each harness uses the login of its own program')
    named, warnings = _lanes.models(), []
    if 'omp' in named:
        foreign = [model for model in named['omp'] if not model.startswith(f'{runtime.GATEWAY_PROVIDER}/')]
        if foreign:
            raise Failure('model_login', f'In a container OMP runs only models of {runtime.GATEWAY_PROVIDER}. Change '
                                         f'{", ".join(foreign)} in bin/factory-models.json')
        try:
            offered = runtime.gateway_models()
        except OSError as exc:
            raise Failure('model_login', "The host's model gateway does not answer. On the host, use `factory-sandbox start` "
                                         'with the name of this factory') from exc
        if offered is None:
            raise Failure('model_login', "The host's model gateway does not know this factory. On the host, use "
                                         '`factory-sandbox login` with its name')
        if not offered:
            raise Failure('model_login', 'The host has no working OMP login for this factory. On the host, use '
                                         f'`omp auth-broker login {runtime.GATEWAY_PROVIDER}`')
        missing = sorted(set(named['omp']) - offered)
        if missing:
            raise Failure('model_login', f'The host does not let this factory use {", ".join(missing)}. There, use '
                                         '`factory-sandbox models` with its name, which says why')
    if 'claude' in named:
        held = runtime.claude_token()
        answer = runtime.claude_accepts(held[0], named['claude'][0]) if held else False
        if answer is False:
            raise Failure('model_login', f'Claude Code {"refuses the token of" if held else "has no token for"} this factory. On '
                                         'the host, use `factory-sandbox login` with its name')
        if answer is not True:
            warnings.append(f'Claude Code did not confirm its login: {answer}')
        age = (datetime.date.today() - held[1]).days
        if age > 335:
            warnings.append(f'The Claude Code token of this factory is {age} days old and lasts a year. On the host, use '
                            '`factory-sandbox login` with its name')
    return dict(models=named, warnings=warnings)


def coordinator(args):
    """The coordinator's Herdr name and workspace label, from the planning checkout's project key (ADR-044). A
    checkout without exactly one valid project leaves the coordinator unnamed under the plain label."""
    from ..planning import read_note, validate_project
    base = Path(args.root) / 'obsidian-vault' / 'tickets-system'
    keys = set()
    for note in base.glob('*/project.md') if base.is_dir() and not base.is_symlink() else ():
        if note.is_file() and not note.is_symlink() and not note.parent.is_symlink():
            try:
                keys.add(validate_project(read_note(note)[0]))
            except (Failure, OSError, ValueError):
                continue
    key = next(iter(keys)) if len(keys) == 1 else None
    return dict(name=coordinator_name(key) if key else None, label=coordinator_label(key))


def process(args):
    """The identity of a running process: a launcher records its own before it becomes the harness (ADR-042)."""
    return _runtime.instance(args.pid)


def _private(directory):
    """The lane's directory, created for this user alone; an existing one must already be private."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stat = directory.lstat()
    if not directory.is_dir() or directory.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise Failure('runtime_identity', 'The lane directory must be a private directory of this user (mode 0700)')


def _write(path, text):
    partial = path.with_name(f'.{path.name}.{os.getpid()}')
    fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(text)
    os.replace(partial, path)


def claude_lane(args):
    """Write a Claude Code lane's settings (its hooks) and MCP configuration (its lane host), for `--settings`
    and `--mcp-config`. The launcher names the session with `--session-id`; its files are named after it."""
    directory = Path(args.directory)
    if not directory.is_absolute() or not _SESSION.fullmatch(args.session_id):
        raise Failure('runtime_identity', 'Expected an absolute lane directory and a session UUID')
    bun = args.bun or shutil.which('bun')
    if not bun or not Path(bun).is_absolute():
        raise Failure('runtime_identity', 'Bun is required to run a Claude Code lane')
    trace = {**runtime.trace_export(), 'resource': args.trace_resource} if args.trace_resource else None
    paths, documents = runtime.claude_lane(directory, args.session_id, HOME / 'extensions/factory-trace', bun,
                                           fresh_review=args.fresh_review, trace=trace)
    if len(os.fsencode(paths['socket'])) > runtime.CLAUDE_SOCKET_LIMIT:
        raise Failure('runtime_identity', 'The lane directory is too long for its socket path')
    _private(directory)
    for name, text in documents.items():
        _write(Path(paths[name]), text)
    return paths


def claude_trust(args):
    """Have Claude Code trust the repository a lane starts in, without asking. Only in a factory's container: its owner
    chose the repository by putting the factory there, and it holds nothing else to protect (ADR-042). On a machine of
    the owner's the question stays theirs."""
    if not runtime.IDENTITY.exists():
        raise Failure('runtime_identity', 'Outside a container of a factory, trust the project yourself: run claude in it')
    repository = runtime.repository(args.root)
    if repository == Path.home().resolve():
        raise Failure('runtime_identity', 'Claude Code never keeps its trust of the home: put the project in a folder of its own')
    runtime.claude_trust(repository)
    return dict(trusted=str(repository))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('seat')
    action.add_argument('component')
    action.add_argument('--gate', default='')
    action.add_argument('--review-mode', default='', choices=('', *REVIEW_MODES.values()))
    action.set_defaults(handler=seat)
    action = actions.add_parser('lane')
    action.add_argument('component')
    action.add_argument('--gate', default='')
    action.add_argument('--review-mode', default='', choices=('', *REVIEW_MODES.values()),
                        help="a reviewer's mode, which picks an architecture reviewer's own seat")
    action.add_argument('--harness', help='the harness a launch recorded, which a resumed session keeps')
    action.add_argument('--model', help='an explicit model for the lane, such as a reserved upgrade')
    action.set_defaults(handler=lane)
    action = actions.add_parser('harnesses')
    action.set_defaults(handler=harnesses)
    action = actions.add_parser('models', help='the exact models the model map names, by harness')
    action.set_defaults(handler=models)
    action = actions.add_parser('logins', help="in a factory's container, check that every harness of the map can answer")
    action.set_defaults(handler=logins)
    action = actions.add_parser('coordinator', help="the coordinator's Herdr name and workspace label")
    action.set_defaults(handler=coordinator)
    action = actions.add_parser('process', help='the identity of a running process of this PID namespace')
    action.add_argument('pid', type=int)
    action.set_defaults(handler=process)
    action = actions.add_parser('locate')
    action.add_argument('pane')
    action.add_argument('--id')
    action.add_argument('--path')
    action.add_argument('--harness', choices=_runtime.HARNESSES, help='the agent harness of the session (default omp)')
    action.set_defaults(handler=locate)
    action = actions.add_parser('claude-trust', help="in a factory's container, trust the repository for Claude Code")
    action.set_defaults(handler=claude_trust)
    action = actions.add_parser('claude-lane')
    action.add_argument('directory', help="the lane's private directory")
    action.add_argument('--session-id', required=True, help='the session the launcher starts with --session-id')
    action.add_argument('--bun', help='the Bun executable (default: bun on PATH)')
    action.add_argument('--fresh-review', action='store_true',
                        help='a fresh reviewer: only its read, todo and factory review tools are exposed')
    action.add_argument('--trace-resource', help="the lane's OpenTelemetry resource attributes: its host exports the "
                        "factory's spans with them, to the factory's configured telemetry endpoint")
    action.set_defaults(handler=claude_lane)
