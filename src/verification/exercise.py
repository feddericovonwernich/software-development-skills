"""Provision a disposable installed project, never the development checkout."""
import hashlib
import http.client
import os
import json
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from verification import acceptance, harness
from verification.core import event, events, now
# review_loss and review_history hold the review recovery cases; review_recovery registers them.
from verification.scenarios import (ambiguous, bugfix, dispute, executions, feature, gateway, incremental, interruption,
                                    ledger, legacy, orphan, rejection, reset, retained, review_history, review_loss,
                                    review_recovery, wordcount)

SCENARIOS = {'wordcount': wordcount, 'bugfix': bugfix, 'feature': feature, 'ledger': ledger, 'gateway': gateway,
             'incremental': incremental, 'reset': reset,
             **executions.SCENARIOS, **review_recovery.SCENARIOS, **dict.fromkeys(legacy.SCENARIOS, legacy),
             'ambiguous': ambiguous, 'interruption': interruption, 'rejection': rejection, 'orphan': orphan,
             'review-dispute': dispute, **retained.SCENARIOS}
ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / '.sdlc/verifications'
SKILL = ROOT / '.agent/skills/software-factory-verification'


def git(root, *args):
    return subprocess.check_output(['git', '-C', root, *args], text=True).strip()


def tooling_files():
    """Every file that defines the verifier's behavior: its CLI, all its modules and its skill."""
    return sorted([ROOT / 'src/bin/factory-verify', *Path(__file__).parent.rglob('*.py'), *SKILL.rglob('*.md')])


def fingerprint():
    digest = hashlib.sha256()
    for path in tooling_files():
        digest.update(str(path.relative_to(ROOT)).encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def prerequisites(models):
    config = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'software-factory/telemetry.env'
    if not config.is_file() or config.is_symlink() or config.stat().st_uid != os.getuid() or config.stat().st_mode & 0o777 != 0o600:
        raise ValueError('initialize private local factory telemetry before launching')
    client = http.client.HTTPConnection('localhost', 3037, timeout=4)
    try:
        client.request('GET', '/api/public/health')
        if client.getresponse().status != 200:
            raise ValueError('Langfuse health check failed')
    finally:
        client.close()
    lanes = harness.lanes(models)
    result = {'models': models, 'telemetry_health': 'reachable'}
    omp = {model for name, model in lanes.values() if name == harness.OMP}
    if omp:
        catalog = json.loads(subprocess.check_output(['omp', 'models', 'ls', '--json', '--no-extensions'], timeout=20))
        available = {item['provider'] + '/' + item['id'] for item in catalog['models']}
        missing = omp - available
        if missing:
            raise ValueError('missing OMP model(s): ' + ', '.join(sorted(missing)))
    if harness.CLAUDE in harness.harnesses(models):
        result['claude'] = harness.claude_preflight(models)
    return result


def _models(args, revision):
    """The run's model map: the candidate's, or a `--models` file that replaces it for this run only (ADR-032)."""
    candidate = json.loads(git(ROOT, 'show', revision + (':resources/factory-models.json' if moved_layout(revision)
                                                         else ':bin/factory-models.json')))
    path = getattr(args, 'models', None)
    if path is None:
        return candidate, {}
    raw = path.read_bytes()
    try:
        models = json.loads(raw)
    except ValueError as exc:
        raise ValueError('--models must be a JSON model map') from exc
    check_override(models, candidate)
    return models, {'models_override': {'text': raw.decode(), 'sha256': hashlib.sha256(raw).hexdigest()}}


def check_override(models, candidate):
    """Refuse a `--models` map that does not name exactly the candidate map's seats, its upgrade target included, or
    whose lanes the candidate's startup would refuse (ADR-032, ADR-034)."""
    if not isinstance(models, dict) or set(models) != set(candidate):
        raise ValueError('--models must name exactly the seats of the candidate\'s map: ' + ', '.join(sorted(candidate)))
    harness.lanes(models)


def create(args):
    revision = git(ROOT, 'rev-parse', '--verify', '--end-of-options', args.candidate + '^{commit}')
    models, override = _models(args, revision)
    harness.refuse_omp_only(args.scenario, models)
    if args.limit_seconds <= 0:
        raise ValueError('limit must be positive')
    regression = args.regression.read_text().strip() if args.regression else None
    if (args.mode == 'regression') != bool(regression) or regression == '':
        raise ValueError('only regression mode requires a nonempty --regression FILE')
    rid = secrets.token_hex(16)
    run = RUNS / rid
    run.mkdir(parents=True, mode=0o700)
    scenario = SCENARIOS[args.scenario]
    project = Path(tempfile.mkdtemp(prefix=f'{Path(scenario.SCRIPT).stem}-{rid}-'))
    manifest = dict(id=rid, project=str(project), candidate=revision, scenario=args.scenario,
                    version='VF-086:2' if args.scenario == 'upgrade-complex' else scenario.VERSION,
                    mode=args.mode, model=models['factoryOrchestrator'], models=models,
                    created=now(), limit_seconds=args.limit_seconds, tool_revision=git(ROOT, 'rev-parse', 'HEAD'),
                    tooling=fingerprint(), regression=regression, authority='Disposable local commits only; no publication',
                    **override)
    manifest['project_inode'] = [project.stat().st_dev, project.stat().st_ino]
    (run / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    event(run, 'created', manifest_sha256=hashlib.sha256((run / 'manifest.json').read_bytes()).hexdigest())
    return manifest


def load(run):
    raw = (run / 'manifest.json').read_bytes()
    m = json.loads(raw)
    history = events(run)
    if not history or history[0].get('manifest_sha256') != hashlib.sha256(raw).hexdigest() or m['id'] != run.name:
        raise ValueError('missing or conflicting original manifest')
    return m, history


def build(project):
    result = subprocess.check_output([project / '.software-factory/bin/install-software-factory', 'build-id'], text=True).strip()
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', result):
        raise ValueError('unknown installation identity')
    return result


# The first revision whose installer reads the src/ and resources/ source layout (#78). Updaters
# installed from earlier revisions cannot update to a revision in that layout, so installations take
# this one first.
BRIDGE = '9987fbea51b745d17aa7ddb2d2bdc2a20993a488'


def moved_layout(revision):
    """Whether a revision keeps code in src/ and shipped resources in resources/, rather than both at the top."""
    return 'src' in git(ROOT, 'ls-tree', '--name-only', revision).splitlines()


def extract_source(revision, tmp):
    """Extract the files a revision ships into tmp, in that revision's source layout; return its installer."""
    moved = moved_layout(revision)
    paths = (['src/bin', 'src/extensions', 'resources'] if moved else
             ['bin', 'deploy', 'extensions', 'docs', 'skills/software-development', 'obsidian-vault'])
    archive = Path(tmp) / 'snapshot.tar'
    subprocess.run(['git', '-C', ROOT, 'archive', '-o', archive, revision, *paths], check=True)
    with tarfile.open(archive) as snapshot:
        snapshot.extractall(tmp, filter='data')
    return Path(tmp) / ('src/bin' if moved else 'bin') / 'install-software-factory'


def install_bundle(project, revision, models=None):
    """Install a revision's bundle; `models` (the bytes of a --models map) replaces its model map in the source, so
    the installation manifest and build identity cover the map the run uses."""
    with tempfile.TemporaryDirectory() as tmp:
        installer = extract_source(revision, tmp)
        if models is not None:
            source = Path(tmp) / ('resources' if moved_layout(revision) else 'bin') / 'factory-models.json'
            source.write_bytes(models)
        subprocess.run([installer, 'install', project, '--source', tmp], check=True, stdout=subprocess.DEVNULL)


def _check_map(project, override):
    installed_map = project / '.software-factory/bin/factory-models.json'
    if override and hashlib.sha256(installed_map.read_bytes()).hexdigest() != override['sha256']:
        raise ValueError('installed model map differs from the pinned --models map')


def install(run, m):
    project = Path(m['project'])
    if project.is_symlink() or any(project.iterdir()):
        raise ValueError('expected an empty disposable project')
    event(run, 'install_intent')
    scenario = SCENARIOS[m['scenario']]
    override = m.get('models_override')
    if hasattr(scenario, 'install'):
        # A historical build runs with its own map; the --models map replaces the candidate's when it is installed.
        # The scenario returns the event's fields, so nothing is published as installed before the map is checked.
        fields = scenario.install(run, m)
        _check_map(project, override)
        return event(run, 'installed', **fields)
    git(project, 'init', '-q', '-b', 'main')
    if scenario.FILES:
        for name, text in scenario.FILES.items():
            (project / name).write_text(text, encoding='utf-8')
        git(project, 'add', *scenario.FILES)
        git(project, 'commit', '-qm', f'Add {scenario.SCRIPT} and unit tests')
    install_bundle(project, m['candidate'], harness.override_models(m))
    _check_map(project, override)
    (project / '.gitignore').write_text('/.sdlc/\n/.software-factory/\n/.omp/\n/.claude/\n__pycache__/\n')
    git(project, 'add', '.gitignore', 'obsidian-vault')
    git(project, 'commit', '-qm', 'Install planning policies')
    installed = build(project)
    if scenario is orphan:
        orphan.seed(run, m, installed)
    if scenario.FILES:
        acceptance.accept(run, scenario, project, baseline=True)
    return event(run, 'installed', build=installed, baseline=git(project, 'rev-parse', 'HEAD'))


def checkouts(project):
    return [Path(line[9:]) for line in git(project, 'worktree', 'list', '--porcelain', '-z').split('\0') if line.startswith('worktree ')]


def cleanup(run, project, history):
    if not any(x['kind'] == 'report' for x in history):
        raise ValueError('retain a report before cleanup')
    kinds = {x['kind'] for x in history}
    for action in ('launch', 'anchor', 'restart_launch', 'relocate'):
        if action + '_intent' in kinds and ('relocated' if action == 'relocate' else action) not in kinds:
            raise ValueError('unresolved workspace creation; retain project')
    locations = {'launch', 'relocated', 'restart_launch', 'anchor'}
    if kinds & locations:
        if os.environ.get('HERDR_ENV') != '1':
            raise ValueError('check workspaces from Herdr before cleanup')
        workspaces = json.loads(subprocess.check_output(['herdr', 'workspace', 'list']))['result']['workspaces']
        if any(w['workspace_id'] == e['workspace'] for e in history if e['kind'] in locations for w in workspaces):
            raise ValueError('close the exercise workspace after settlement first')
    m, _ = load(run)
    if m['project_inode'] != [project.stat().st_dev, project.stat().st_ino]:
        raise ValueError('original disposable directory was replaced')
    prefix = Path(SCENARIOS[m['scenario']].SCRIPT).stem
    if project.is_symlink() or not project.name.startswith(f'{prefix}-{run.name}-') or checkouts(project) != [project]:
        raise ValueError('unexpected project identity or outstanding linked worktrees')
    baseline = next(e['baseline'] for e in history if e['kind'] == 'installed')
    git(project, 'cat-file', '-e', baseline + '^{commit}')
    if git(project, 'status', '--porcelain'):
        raise ValueError('preserve uncommitted changes before cleanup')
    event(run, 'cleanup_intent')
    shutil.rmtree(project)
    return event(run, 'cleaned')
