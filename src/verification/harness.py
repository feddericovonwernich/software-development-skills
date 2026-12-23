"""The agent harness a verification seat runs on, OMP or Claude Code (ADR-032), and what the verifier reads of it.

A model map seat is an OMP `provider/model` string or `{"harness", "model"}` (ADR-030). The candidate's CLI owns the
seat rules; the verifier checks a map before it spends anything, so a typo stops at `create` or `preflight`, not in
a launched pane. Identity of a live session is not decided here: `live` asks the installed `factory runtime locate`.
"""
import json
import os
from pathlib import Path
import re
import shutil
import sys

from verification import processes

OMP, CLAUDE = 'omp', 'claude'
HARNESSES = (OMP, CLAUDE)
# An exact OMP provider/model, as the OMP catalog lists it.
OMP_MODEL = re.compile(r'[a-zA-Z0-9_.-]+/[^\s\x00-\x1f\x7f\ufeff]+')
# The Claude Code model id the candidate accepts (factorylib/runtime/_claude.MODEL, ADR-030): aliases are refused.
CLAUDE_MODEL = re.compile(r'claude-[a-z0-9]+(?:[-.][a-z0-9]+)*')
MODELS = {OMP: OMP_MODEL, CLAUDE: CLAUDE_MODEL}
# Not a seat of its own: one model id on the worker seat's harness (ADR-030), or one per harness (ADR-034).
UPGRADE = 'retryUpgradeModel'
# Claude Code names its transcript directory after the launch directory; it shortens longer names with a hash.
_SLUG_LIMIT = 200

# Scenarios whose fixtures or checks read OMP artefacts directly: OMP ask calls, OMP session files or the
# `herdr:omp` session of a worker. They run only with every seat on OMP, and `create` refuses any other map.
# Every other scenario reads only factory records, Herdr and the coordinator's transcript on either harness.
OMP_ONLY = {
    'interruption': "reads the interrupted reviewer's herdr:omp session and its OMP --session-id= argument",
    'rejection': "binds each reviewer to its OMP transcript header or pending OMP transcript name",
    'reset': "reads the owner's native retry decision from the coordinator's OMP ask call and result",
    **dict.fromkeys(('upgrade', 'upgrade-complex'),
                    "replays OMP history and reads the owner's decisions from OMP ask results"),
    **dict.fromkeys(('review-loss', 'review-boot', 'review-upgrade'),
                    'replays or interrupts OMP review sessions and reads OMP ask calls'),
    'review-dispute': 'replays synthetic OMP reviewer sessions and reads OMP ask calls',
    **dict.fromkeys(('retained', 'retained-broken', 'retained-upgrade'),
                    'replays OMP ticket sessions and reads OMP ask calls'),
}


def override_models(m):
    """The bytes of the run's --models map, or None: a scenario installs them with the candidate (ADR-032)."""
    override = m.get('models_override')
    return override['text'].encode() if override else None


def seat(value):
    """(harness, model) of one seat, or ValueError."""
    if isinstance(value, str):
        name, model = OMP, value
    elif isinstance(value, dict) and set(value) == {'harness', 'model'}:
        name, model = value['harness'], value['model']
    else:
        raise ValueError('A seat is an OMP provider/model or {"harness": ..., "model": ...}')
    if name not in MODELS:
        raise ValueError(f'Unknown agent harness: {name!r}')
    if not isinstance(model, str) or not MODELS[name].fullmatch(model):
        raise ValueError(f'Invalid {name} model: {model!r}')
    return name, model


def upgrade_for(models, name='worker'):
    """The upgrade target of a lane of seat `name` in a model map: its one model id, or the entry for the seat's
    harness when it names one per harness (ADR-034)."""
    value = models[UPGRADE]
    return value if isinstance(value, str) else value[seat(models[name])[0]]


def lanes(models):
    """{seat: (harness, model)} of a model map. One upgrade model id runs on the worker seat's harness; an upgrade
    object `{harness: model}` gives one entry per harness, as `retryUpgradeModel.<harness>` (ADR-034)."""
    if not isinstance(models, dict) or 'factoryOrchestrator' not in models or 'worker' not in models:
        raise ValueError('Expected a model map with factoryOrchestrator and worker seats')
    result = {name: seat(value) for name, value in models.items() if name != UPGRADE}
    upgrade = models.get(UPGRADE)
    if isinstance(upgrade, dict):
        if not upgrade:
            raise ValueError(f'{UPGRADE} names no harness')
        result.update({f'{UPGRADE}.{name}': seat({'harness': name, 'model': model}) for name, model in upgrade.items()})
    elif UPGRADE in models:
        result[UPGRADE] = seat({'harness': result['worker'][0], 'model': upgrade})
    if UPGRADE in models:
        # As the candidate's startup check: every harness a seat runs on needs an upgrade target (ADR-034).
        covered = {lane[0] for name, lane in result.items() if name.startswith(UPGRADE)}
        missing = sorted({lane[0] for name, lane in result.items() if not name.startswith(UPGRADE)} - covered)
        if missing:
            raise ValueError(f'{UPGRADE} names no upgrade target for {", ".join(missing)}, which some seat runs on')
    return result


def harnesses(models):
    return {name for name, _ in lanes(models).values()}


def seat_harnesses(models):
    """The harnesses some seat of a model map starts a lane on; an upgrade target alone starts none."""
    return {lane[0] for name, lane in lanes(models).items() if not name.startswith(UPGRADE)}


def refuse_omp_only(scenario, models):
    reason = OMP_ONLY.get(scenario)
    others = sorted(harnesses(models) - {OMP})
    if reason and others:
        raise ValueError(f'{scenario} is OMP-only: it {reason}. Its model map puts a seat on {", ".join(others)}; '
                         'run it with every seat on OMP')


def claude_preflight(models):
    """The Claude Code program its seats need, and its version. Claude Code has no offline model catalog: a wrong
    id passes here and fails the lane's startup pin, because Claude Code then reports another model."""
    if not shutil.which('claude'):
        raise ValueError('Missing required executable: claude')
    result = processes.command(['claude', '--version'], timeout=20)
    version = result.stdout.strip()
    if result.returncode or not re.match(r'\d+\.\d+\.\d+', version):
        raise ValueError('Claude Code did not report its version')
    return {'version': version, 'models': sorted({m for h, m in lanes(models).values() if h == CLAUDE})}


def _claude_config():
    base = os.environ.get('CLAUDE_CONFIG_DIR')
    return Path(base) if base else Path.home() / '.claude'


def trusted(project):
    """Whether the user has trusted the exercise project in Claude Code. The project is its own Git root, which
    Claude Code trusts only by its own entry, never by a trusted parent (ADR-032). An unattended coordinator cannot
    answer the trust dialog, and the verifier never accepts it for the user: that writes their configuration. In a
    factory's container each lane's launcher records the trust itself (ADR-042)."""
    if processes.IDENTITY.exists():
        return True
    base = os.environ.get('CLAUDE_CONFIG_DIR')
    config = Path(base) / '.claude.json' if base else Path.home() / '.claude.json'
    try:
        entry = (json.loads(config.read_bytes()).get('projects') or {}).get(str(project))
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(entry, dict) and entry.get('hasTrustDialogAccepted') is True


def transcript(project, session):
    """Where Claude Code writes the transcript of a session launched in `project` (ADR-027), or None."""
    name = re.sub(r'[^A-Za-z0-9]', '-', str(project))
    return _claude_config() / 'projects' / name / f'{session}.jsonl' if len(name) <= _SLUG_LIMIT else None


def lane_directory(environ=os.environ):
    """Where `software-factory-claude` writes a lane's files and its session receipt (ADR-029, ADR-030)."""
    state = Path(environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'software-factory'
    return Path(environ.get('XDG_RUNTIME_DIR') or state) / 'software-factory-lanes'


def names_session(name, argv, session):
    """Whether a launcher's argv starts exactly this session: OMP takes `--session-id=<id>`, while
    `software-factory-claude` passes Claude Code `--session-id <id>` as two arguments."""
    argv = [arg.decode(errors='replace') if isinstance(arg, bytes) else arg for arg in argv]
    if name == OMP:
        return f'--session-id={session}' in argv
    named = [argv[i + 1] if arg == '--session-id' and i + 1 < len(argv) else arg.partition('=')[2]
             for i, arg in enumerate(argv) if arg == '--session-id' or arg.startswith('--session-id=')]
    return named == [session] and '--fork-session' not in argv


def receipt(pin):
    """The lane host's session receipt, when it names the pinned session in the pinned project (ADR-029)."""
    path = Path(pin['receipt'])
    try:
        if path.resolve() != path or not path.is_file():
            return None
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if (not isinstance(data, dict) or data.get('harness') != CLAUDE or data.get('session_id') != pin['session']
            or data.get('cwd') != pin['project'] or data.get('transcript_path') != pin['transcript']):
        return None
    return data


def inputs(path, session, project):
    """(entry, raw line, typed text or None) of a Claude Code coordinator transcript; never retains the text.

    The text is the prompt of a main-chain user entry that the harness did not write itself: not a tool result,
    meta context, a compaction summary or a background-task notification. Every entry names the pinned session.
    """
    header = False
    with Path(path).open('rb') as stream:
        for raw in stream:
            if not raw.strip():
                continue
            entry = json.loads(raw)
            if entry.get('sessionId', session) != session:
                raise ValueError('Coordinator transcript names another session')
            if 'cwd' in entry and not header:
                if entry['cwd'] != project or entry.get('sessionId') != session:
                    raise ValueError('Coordinator session differs from original launch')
                header = True
            yield entry, raw, _typed(entry)
    if not header:
        raise ValueError('Coordinator transcript has no session entry')


def _typed(entry):
    message = entry.get('message')
    if (entry.get('type') != 'user' or entry.get('isSidechain') is not False or not isinstance(message, dict)
            or message.get('role') != 'user' or entry.get('isMeta') or entry.get('isCompactSummary')
            or (entry.get('origin') or {}).get('kind') == 'task-notification'):
        return None
    content = message.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(part, dict) for part in content):
        if any(part.get('type') == 'tool_result' for part in content):
            return None
        return ''.join(part.get('text', '') if part.get('type') == 'text' else '\0' for part in content)
    return '\0'


def observations(run_id, since):
    """The run's Langfuse observations through the factory's projection (ADR-031), each with the raw usage
    numbers the projection drops. Read with the development checkout's telemetry adapter, never the candidate's."""
    root = Path(__file__).resolve().parents[2]
    if str(root / 'src/bin') not in sys.path:
        sys.path.insert(0, str(root / 'src/bin'))
    from factorylib import runtime  # noqa: PLC0415 - the verifier's own checkout, loaded only when needed
    jq = str(root / 'src/extensions/factory-trace/project-observations.jq')
    rows = []
    for page in runtime.observation_pages(since=since):
        usage = {row.get('id'): {key: (row.get('usageDetails') or {}).get(key)
                                 for key in ('input', 'output', 'input_cached_tokens', 'cache_write.input_tokens')}
                 for row in page['data'] if isinstance(row, dict)}
        for row in runtime.project_page(page, jq)['data']:
            if row.get('metadata', {}).get('resourceAttributes.langfuse.trace.metadata.factory_run_id') == run_id:
                rows.append({**row, 'usage': usage.get(row.get('id'), {})})
    return rows
