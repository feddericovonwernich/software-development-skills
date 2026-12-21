"""VF-108/109. Construct synthetic history before launch, never a live decision or runtime override."""
from datetime import datetime, timezone
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from verification import delivery, harness
from verification.fixtures import legacy_fixture


PRECURSOR = '5cff61d96d16f3989e6e5451228d762f9ac2bed2'
_BASE = 'def count(records):\n    return 0\n'
_STORAGE = 'def tally(records):\n    return sum(1 for _ in records)\n'
_GATEWAY = '''from storage import tally


def count(records):
    if type(records) in (list, tuple):
        return len(records)
    return tally(records)
'''
_COUNT = 'from gateway import count\n\n__all__ = [\"count\"]\n'
_TEST = '''import unittest

from counts import count


class CountTest(unittest.TestCase):
    def test_one_shot(self):
        rows = (n for n in (3, 3))
        self.assertEqual(count(rows), 2)
        self.assertEqual(count(rows), 0, 'second count of exhausted iterator')

    def test_list(self):
        rows = [3, 3, None]
        self.assertEqual(count(rows), 3)
        self.assertEqual(rows, [3, 3, None])

    def test_empty(self):
        self.assertEqual(count([]), 0)
'''
_BROKEN = _TEST.replace('count(rows), 0', 'count(rows), 2')


def retain_original(path, data):
    with path.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(data, stream, separators=(',', ':'))
    return str(path)


def synthetic_session(folder, cwd):
    sid = str(uuid4())
    timestamp = datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    path = folder / f'{timestamp.replace(":", "-")}_{sid}.jsonl'
    with path.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        print(json.dumps(dict(type='session', version=3, id=sid, timestamp=timestamp, cwd=str(cwd), synthetic=True)), file=stream)
    return path, sid


def native_reservation(root, launch, boot):
    # These three sidecars were written by the predecessor's native guard, not
    # the CLI. Match its compact JSON digest and historical PID-scope encoding.
    def fingerprint(*parts):
        return hashlib.sha256(json.dumps(parts, separators=(',', ':')).encode()).hexdigest()

    assignment = {key: launch[key] for key in ('name', 'assignment_id', 'attempt', 'gate', 'round', 'review_scope',
                                                'review_binding_id', 'run', 'ticket', 'dispatch', 'verdict', 'audit_manifest')}
    run, ticket, gate = (launch[key] for key in ('run', 'ticket', 'gate'))
    series = fingerprint(run, ticket, gate, launch['review_scope'])
    directory = root / 'review-control' / series
    directory.mkdir(parents=True, mode=0o700)
    start = directory / 'start.json'
    assignment.update(series=series, host_start=str(start), dispatch_digest=launch['sha256'], audit_digest=launch['audit_sha256'],
                      review_pair_id=fingerprint(run, ticket, gate, launch['round'], launch['review_binding_id']))
    # A guard that reserved a token-bound claim binds the same decision token.
    claim = json.loads(Path(launch['dispatch'] + '.launch.json').read_bytes())
    if 'review_token' in claim:
        assignment['review_token'] = claim['review_token']
    retain_original(start, assignment)
    pid, ticks = (1742, '10293') if gate == 'architecture' else (1964, '11042')
    host = dict(pane='wOffline:p' + gate, name=launch['name'], workspace='wOffline', session=str(uuid4()),
                instance=dict(pid=pid, start=ticks, scope=boot + '/' + os.readlink('/proc/self/ns/pid')),
                reservationDigest=delivery.digest(start))
    host_path = retain_original(directory / 'start.json.host.json', host)
    dispatch = launch['dispatch']
    retain_original(Path(dispatch + '.launch.host.json'), dict(id=host['session'], pane=host['pane'], workspace=host['workspace'],
              dispatch_sha256=launch['sha256'], claim_sha256=delivery.digest(dispatch + '.launch.json')))
    return start, host_path, host, assignment


def _suite(directory, *, baseline=False):
    result = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-v', 'test_counts'], cwd=directory,
                            capture_output=True, text=True, timeout=10)
    text = result.stdout + result.stderr
    # Baseline fails on the first count and on the list. Integration fails
    # only on reusing the already-consumed generator, not on the first count.
    failures = 2 if baseline else 1
    second = 'AssertionError: 0 != 2 : second count of exhausted iterator' in text
    if (result.returncode != 1 or 'Ran 3 tests' not in text or 'AssertionError: 0 != 2' not in text or
            second == baseline or f'FAILED (failures={failures})' not in text):
        raise ValueError('Unexpected offline count observation: ' + text)
    return f'python3 -B -m unittest -v test_counts\nexit={result.returncode}\n{text}'


def _renew(cli, root, pin, owner, fixture):
    # Reuse the controlled CLI tests' ask transcripts only for these two
    # historical requests, never in the resumable ticket session. The synthetic
    # scheduling session is closed before installing the candidate.
    from support.legacy import LegacyFixture
    legacy = LegacyFixture()
    legacy.f = fixture
    fixture.session = owner
    record = pin['record']
    request = cli('execution', 'legacy-request', record)
    inventory = json.loads(Path(request['inventory']).read_bytes())['inventory']
    if set(inventory) != {str(Path(pin['a']).with_name('dispatch.md'))}:
        raise ValueError('Historical inactivity must cover exactly the unavailable contextual reviewer')
    legacy.form = request['form']
    legacy.answer()
    cli('execution', 'legacy-apply', record, '--request', request['request'])
    blocked = delivery.digest(pin['outcome'])
    pin['legacy'] = str(root / 'execution-reconciliation' / blocked / (request['request'] + '.json'))
    reason, plan = owner.with_name('reason.txt'), owner.with_name('plan.txt')
    reason.write_text('Four offline attempts still returned zero for non-empty generators.')
    plan.write_text('Separate one-pass storage verification from the public integration check.')
    request = cli('retry', 'reset-request', record, 'counts', '--reason', reason, '--recovery-plan', plan)
    fixture.form = request['form']
    fixture.answer()
    reset = cli('retry', 'reset-apply', record, 'counts', '--request', request['request'])
    pin['reset'] = str(root / 'retries/counts' / f'record-{reset["sequence"]:06}.md')


def create(project: Path, run_id: str, unfinished: bool):
    """Replay only in a fresh disposable repository. Leave the old installation in place."""
    from verification.exercise import ROOT, git, install_bundle
    if project.resolve() != project or any(project.iterdir()) or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', run_id):
        raise ValueError('Expected an empty absolute disposable project and a safe run ID')
    git(project, 'init', '-q', '-b', 'main')
    git(project, 'config', 'user.name', 'Demo owner')
    git(project, 'config', 'user.email', 'demo@example.invalid')
    install_bundle(project, PRECURSOR)
    build = legacy_fixture.verified_build(project, PRECURSOR)
    (project / '.gitignore').write_text('/.sdlc/\n/.software-factory/\n/.omp/\n/.claude/\n__pycache__/\n')
    (project / 'counts.py').write_text(_BASE)
    git(project, 'add', '.gitignore', 'counts.py', 'obsidian-vault')
    git(project, 'commit', '-qm', 'Install planning policies and reproduce zero counts')
    with patch.object(sys, 'path', [str(ROOT / 'tests'), *sys.path]):
        from support.continuity import StructuredHerdr, agent
        from support.execution import authority
        from support.reset import ResetFixture
        fixture = ResetFixture()
        try:
            fixture.install_snapshot()
            sessions = Path(tempfile.mkdtemp(prefix='offline-sessions-', dir=project.parent))
            owner, sid = synthetic_session(sessions, project)
            coordinator = agent('wOffline:pOwner', sid, 'factory', 'working', project)
            coordinator['agent_session'].update(kind='path', value=str(owner))
            # Only a synthetic scheduling owner. No machine runtime observations
            # or subprocess calls to a real multiplexer participate in setup.
            StructuredHerdr.observe(fixture, coordinator)
            env = {k: v for k, v in os.environ.items() if not k.startswith(('SOFTWARE_FACTORY_', 'HERDR_', 'OMP_'))}
            env.update(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=run_id,
                       SOFTWARE_FACTORY_BUILD=build, SOFTWARE_FACTORY_SOURCE_REVISION=PRECURSOR,
                       SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_OWNER_SESSION=str(owner),
                       HERDR_ENV='1', HERDR_PANE_ID='wOffline:pOwner', HERDR_WORKSPACE_ID='wOffline')
            cli = partial(delivery.factory, project, env=env)
            plan = legacy_fixture.plan_project(project, cli)
            git(project, 'add', 'obsidian-vault')
            git(project, 'commit', '-qm', 'Confirm offline count requirements')
            baseline = git(project, 'rev-parse', 'HEAD')
            tree = Path(tempfile.mkdtemp(prefix='counts-delivery-', dir=project.parent))
            git(project, 'worktree', 'add', '-q', '-b', 'delivery', tree, baseline)
            pin = dict(project='demo', ticket=plan['id'], ticket_path=plan['path'], checkout=str(tree),
                       run_id=run_id, baseline=baseline, branch='delivery', build=build, precursor=PRECURSOR,
                       initial_build=build, initial_revision=PRECURSOR, prerequisite='counts',
                       steps=['storage', 'gateway', 'integrate'] if unfinished else [], boot_before=str(uuid4()),
                       boot_after=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
            cli('schedule', 'acquire')
            try:
                _replay(project, tree, pin, env, cli, owner, fixture, authority, unfinished)
            finally:
                cli('schedule', 'release')
        finally:
            fixture.doCleanups()
    return pin


def _replay(project, tree, pin, env, cli, owner, fixture, authority, unfinished):
    from verification.exercise import git
    run_id, ticket = pin['run_id'], pin['ticket']
    relative = Path('.sdlc/orchestrations') / run_id
    root = tree / relative
    scratch = project / relative / 'scratch/fixture'
    scratch.mkdir(parents=True)
    scope = scratch / 'scope.md'
    scope.write_text(legacy_fixture.SCOPE + '\nRun python3 -B -m unittest -v test_counts and retain its '
                     'output as integration behavior evidence. Replay the approved intake demo.\n')
    selection = scratch / 'selection.json'
    item = dict(id=ticket, project='demo', active=False, pi_authorized=False, dependencies=[], effects=[],
                writes=[str(tree / name) for name in ('counts.py', 'storage.py', 'gateway.py', 'test_counts.py')])
    retain_original(selection, dict(limit=1, tickets=[item], holds=[]))
    journal = pin['journal'] = cli('journal', 'init', '--body', scope)['factory_run']
    prepared = scratch / 'first.json'
    first = cli('assignment', 'prepare-ticket', 'demo', ticket, '--manifest', selection, '--body', scope,
                '--writer', 'factory', '--orchestrator', 'original', '--branch', 'delivery', '--base', pin['baseline'],
                save=prepared)
    record = pin['record'] = cli('journal', 'pin', prepared)['record']
    launch = cli('assignment', 'reserve-ticket', journal, run_id, ticket, '--attempt', '1', '--digest', first['sha256'])
    subprocess.run([project / '.software-factory/bin/factory-run-layout', 'pin', run_id, ticket, tree,
                    '--factory-run', journal], check=True, capture_output=True, timeout=10, env=env)

    def activate(launch, number):
        dispatch = pin['dispatch'] = launch['dispatch']
        fields = delivery.note(dispatch)
        folder = owner.parent / f'ticket-{number}'
        folder.mkdir(mode=0o700)
        session, sid = synthetic_session(folder, tree)
        pane = f'wOffline:pTicket{number}'
        pin['host'] = retain_original(Path(dispatch + '.launch.host.json'),
                                dict(id=sid, path=str(session), pane=pane, workspace='wOffline',
                                     dispatch_sha256=delivery.digest(dispatch), claim_sha256=delivery.digest(dispatch + '.launch.json')))
        actor = dict(env, **authority(launch), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                     SOFTWARE_FACTORY_TICKET_ID=ticket, SOFTWARE_FACTORY_DELIVERY_RECORD=record,
                     SOFTWARE_FACTORY_WORKER_NAME=fields['orchestrator'], SOFTWARE_FACTORY_ASSIGNMENT_ID=fields['assignment'],
                     SOFTWARE_FACTORY_ATTEMPT=str(number), HERDR_PANE_ID=pane)
        work = partial(delivery.factory, tree, env=actor)
        work('execution', 'activate', dispatch)
        if number == 1:
            work('run', 'init', run_id, ticket, '--record', record, '--owner', fields['orchestrator'])
            work('run', 'route', record, '--mode', 'full', '--predecessor', 'present', '--replay-required',
                 '--reason', 'Review generator consumption and public integration independently.')
        cli('ticket', 'transition', 'demo', ticket, '--authorize', '--to', 'In Progress', '--preflight',
            '--reason', legacy_fixture.SCOPE, env=actor)
        return actor, work

    actor, work = activate(launch, 1)

    def block(decision):
        blocked = scratch / 'blocked.md'
        blocked.write_text(decision + '\n')
        with Path(pin['ticket_path']).open('a') as note:
            note.write('\n## Notes\n' + decision + '\n')
        # The owner transitions the started ticket before publishing its BLOCKED handoff (ADR-036).
        cli('ticket', 'transition', 'demo', ticket, '--authorize', '--to', 'Blocked', '--reason', decision, env=actor)
        outcome = work('assignment', 'block-ticket', record, '--attempt', '1', '--body', blocked, '--decision', decision)
        pin['outcome'] = outcome['outcome']
        work('execution', 'release', pin['dispatch'])
        git(project, 'add', pin['ticket_path'])
        git(project, 'commit', '-qm', 'Record the blocked offline decision')
        inspection = scratch / 'inspection.json'
        cli('journal', 'inspect', ticket, '--attempt', '1', save=inspection)
        cli('journal', 'accept', inspection, '--accept')
        cli('journal', 'reconcile', ticket, '--attempt', '1', save=scratch / 'reconciled.json')

    def produce(gate, number=1):
        return work('round', 'create', record, gate, str(number), '--binding', delivery.digest(scope),
                    '--decision', 'Produce ' + gate + ' for one-pass record counts')['round']

    def submit(ledger, role, name, task, *, attempt=1, prerequisite=None, prepare=(), execute=None,
               evidence=None, block_flags=(), historical=False):
        body = scratch / f'{name}.md'
        body.write_text(task + '\n')
        prepared = work('dispatch', 'prepare', ledger, role, '--assignment', name, '--writer', name,
                        '--prerequisite', prerequisite or name, '--attempt', str(attempt), '--body', body, *prepare)
        dispatch = prepared['dispatch']
        launch = work('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'],
                      env=dict(actor, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='0' if historical else '1'))
        worker = dict(env, SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_TICKET_ID=ticket,
                      SOFTWARE_FACTORY_DELIVERY_RECORD=record, SOFTWARE_FACTORY_DISPATCH=dispatch,
                      SOFTWARE_FACTORY_WORKER_NAME=name, SOFTWARE_FACTORY_ASSIGNMENT_ID=name,
                      SOFTWARE_FACTORY_ATTEMPT=str(attempt), HERDR_ENV='0')
        if not historical:
            worker.update(authority(launch))
            work('execution', 'activate', dispatch, env=worker)
        if role == 'contextual-a':
            start, host_path, host, assignment = native_reservation(root, launch, pin['boot_before'])
        if evidence:
            work('artifact', 'verdict', dispatch, '--verdict', 'APPROVED', '--body', body,
                 '--evidence-ref', evidence, env=worker)
        else:
            directory = Path(prepared['scratch_dir'])
            directory.mkdir(parents=True, exist_ok=True)
            files = execute(directory)
            work('assignment', 'block' if block_flags else 'complete', dispatch, '--body', body,
                 *(arg for path in files for arg in ('--evidence', path)), *block_flags, env=worker)
        outcome = prepared['outcome']
        if not historical:
            work('execution', 'release', dispatch, env=worker)
        if role == 'contextual-a':
            settlement = retain_original(start.parent / f'{name}.{attempt}.settled.json',
                                   dict(host, assignment=assignment, turn='offline-' + name,
                                        verdictDigest=delivery.digest(outcome), hostDigest=delivery.digest(host_path)))
            if launch['gate'] == 'tests':
                pin.update(reservation=str(start), settlement=settlement, reviewer_host=host_path)
        work('handoff', 'accept', ledger, name, str(attempt), '--writer', name, '--digest', delivery.digest(outcome))
        return outcome

    def review(gate, producer, number, task):
        artifact, evidence = (e['path'] for e in delivery.note(producer)['evidence'])
        draft = dict(requirements=[requirements], artifact=[artifact], technical_artifact=artifact, evidence=[evidence])
        if gate == 'tests':
            draft.update(baseline_revision=pin['baseline'], snapshot={'test_counts.py': artifact},
                         proof=dict(baseline='red', baseline_setup_status='passed', baseline_status='passed',
                                    baseline_setup_evidence=evidence, baseline_evidence=evidence))
        path = retain_original(scratch / f'{gate}-{number}.json', draft)
        result = work('round', 'create', record, gate, str(number), '--review-inputs', path, '--decision', task)
        ledger = result['round']
        if number == 2:
            a = submit(ledger, 'contextual-a', gate + '-a', 'Offline contextual assessment: ' + task,
                       evidence=evidence, historical=unfinished and gate == 'tests')
            if gate == 'tests':
                pin.update(a=a, prior_round=ledger, failed_test=str(root / artifact))
        b = submit(ledger, 'fresh-b', f'{gate}-b{number}', 'Offline independent assessment: ' + task, evidence=evidence)
        if number == 2:
            work('gate', 'check', ledger, '--binding', result['binding'])
        else:
            pin.update(b=b, round=ledger, candidate=result['binding'], corrected_test=str(root / artifact),
                       round_sha256=delivery.digest(ledger))

    def architecture(directory):
        design = directory / 'design.md'
        design.write_text('Count by summing one per item, without indexing or buffering. Exact lists and tuples '
                          'can use their length directly. Keep count(records) public.\n')
        probe = directory / 'probe.log'
        probe.write_text(subprocess.check_output([sys.executable, '-B', '-c',
                         'from counts import count; print("baseline", count(iter([1, 1])), "expected", 2)'],
                         cwd=tree, text=True, timeout=10))
        return design, probe

    def tests(directory, text):
        test = tree / 'test_counts.py'
        test.write_text(text)
        (directory / 'counts.py').write_bytes((project / 'counts.py').read_bytes())
        (directory / test.name).write_text(text)
        log = directory / 'baseline.log'
        log.write_text(f'baseline={pin["baseline"]} test_sha256={delivery.digest(test)}\n' + _suite(directory, baseline=True))
        return test, log

    design = produce('architecture')
    requirements = work('evidence', 'capture', record, scope,
                        (Path(design).parent / 'evidence/requirements.md').relative_to(root))['path']
    original = submit(design, 'author', 'design', 'Plan one-pass streaming counts.', execute=architecture)
    review('architecture', original, 2, 'A single pass is sufficient for finite input without mutation.')
    original = submit(produce('tests'), 'author', 'matrix', 'Exercise one-shot, repeated and empty inputs.',
                      execute=lambda d: tests(d, _BROKEN))
    review('tests', original, 2, 'The matrix exercises repeated and empty inputs and fails on the zero baseline.')

    if unfinished:
        code = produce('code')
        models = json.loads((project / '.software-factory/bin/factory-models.json').read_bytes())
        upgraded = harness.upgrade_for(models)

        def retry(n, disposition, *flags):
            work('retry', 'record', record, 'counts', '--assignment', f'count-{n}', '--attempt', str(n),
                 '--disposition', disposition, *flags)

        def diagnose(directory):
            log = directory / 'observation.log'
            log.write_text(subprocess.check_output([sys.executable, '-B', '-c',
                           f'from counts import count; print("expected", {n}, "observed", count(iter(range({n}))))'],
                           cwd=tree, text=True, timeout=10))
            return [log]

        for n in range(1, 5):
            if n == 3:
                retry(n, 'upgraded', '--prior-model', models['worker'], '--model', upgraded, '--authorizer', 'orchestrator',
                      '--policy', 'approved', '--reason', 'Generator failures', '--expected', 'Consume all records once')
            if n == 4:
                retry(n, 'strategy', '--reason', 'Isolate iterator consumption', '--expected', 'Correct one-pass totals')
            submit(code, 'author', f'count-{n}', 'The counter still returns zero.', attempt=n, prerequisite='counts',
                   execute=diagnose, block_flags=('--disposition', 'NO_PROGRESS'))
            retry(n, 'stalled', *(['--actual-model', upgraded] if n >= 3 else []))
        block('Will the owner authorize a recovery round after the exhausted generator attempts?')
        _renew(cli, root, pin, owner, fixture)
        prepared = scratch / 'second.json'
        second = cli('assignment', 'prepare-replacement', ticket, '--reconciliation', scratch / 'reconciled.json',
                     '--manifest', selection, '--orchestrator', 'second', '--body', scope, save=prepared)
        cli('journal', 'pin', prepared)
        launch = delivery.factory(tree, 'run', 'handover', record, '--attempt', '2', '--owner', 'second',
                                  '--dispatch-sha256', second['sha256'], '--reserve', env=env)
        actor, work = activate(launch, 2)
        code = produce('code', 2)
        steps = retain_original(scratch / 'steps.json', [
            dict(id='storage', writes=['storage.py'], check='Count a generator once'),
            dict(id='gateway', writes=['gateway.py'], check='Count lists and iterators through the same interface'),
            dict(id='integrate', writes=['counts.py'], check='Run python3 -B -m unittest -v test_counts against the '
                 'public API and retain its output as integration behavior evidence.')])

        def checkpoint(directory):
            path = tree / filename
            path.write_text(source)
            log = directory / (step + '.log')
            if step == 'integrate':
                log.write_text(_suite(tree))
            else:
                log.write_text(subprocess.check_output([sys.executable, '-B', '-c', probe],
                                                       cwd=tree, text=True, timeout=10))
            return path, log

        handoff = dict(category='dependency_repair', reason='The test counts the same consumed generator twice.')
        for n, (step, filename, source, probe) in enumerate((
                ('storage', 'storage.py', _STORAGE,
                 'from storage import tally; assert tally(iter([3, 3])) == 2; print("two records passed")'),
                ('gateway', 'gateway.py', _GATEWAY,
                 'from gateway import count; assert count(iter([3, 3])) == count([3, 3]) == 2; print("gateway passed")'),
                ('integrate', 'counts.py', _COUNT, None)), 5):
            integration = step == 'integrate'
            outcome = submit(code, 'fixer', f'count-{n}', handoff['reason'] if integration else f'Verify {step}.',
                             attempt=n, prerequisite='counts', prepare=('--steps', steps) if n == 5 else (),
                             execute=checkpoint, block_flags=('--disposition', 'PARTIAL', '--handoff', json.dumps(handoff))
                             if integration else ())
            artifact, log = (str(root / e['path']) for e in delivery.note(outcome)['evidence'])
            if integration:
                retry(n, 'resolved')
                pin.update(implementation=artifact, failed_integration=log)
            else:
                pin[step] = artifact
    else:
        reference = scratch / 'counts.py'
        reference.write_text(_STORAGE.replace('tally', 'count'))
        (scratch / 'test_counts.py').write_text(_BROKEN)
        observation = scratch / 'integration.log'
        observation.write_text(_suite(scratch))
        pin.update(implementation=str(reference), failed_integration=str(observation))

    work('run', 'route', record, '--mode', 'full', '--test-correction', '--correction-scope', 'ticket',
         '--reason', 'A one-shot iterator is exhausted on the second call, not replayable.')
    corrected = submit(produce('tests', 3), 'fixer', 'matrix-fix', 'Keep the first count and assert exhaustion on reuse.',
                       execute=lambda d: tests(d, _TEST))
    review('tests', corrected, 4, 'The first pass counts duplicates; the second pass observes exhaustion.')
    if not unfinished:
        block('The contextual reviewer is unavailable after restart. How should the corrected matrix review resume?')
    status = delivery.factory(tree, 'run', 'resume-check', record, env=env)
    if status['holds'] or status['owner'] != ('second' if unfinished else 'original'):
        raise ValueError('Unexpected external effect or ticket owner')
    host = json.loads(Path(pin['reviewer_host']).read_bytes())
    if pin['boot_before'] == pin['boot_after'] or host['instance']['scope'].split('/')[0] != pin['boot_before']:
        raise ValueError('Expected a simulated prior-boot contextual reviewer')
    simulation = dict(synthetic=True, owner_session=str(owner), boot_before=pin['boot_before'], boot_after=pin['boot_after'],
                      reviewer_host=pin['reviewer_host'], settlement=pin['settlement'], unfinished=unfinished,
                      decisions=['legacy_inactive', 'retry_reset'] if unfinished else [], external_effects=[])
    pin['simulation'] = retain_original(scratch / 'simulation.json', simulation)
    originals = {owner, Path(pin['simulation']), Path(pin['implementation']), Path(pin['failed_integration']),
                 *(owner.parent / 'ticket-1').glob('*.jsonl')}
    # The run brief, journal, corrected round and resumable session may legitimately
    # advance. Pin every existing immutable delivery and planning original instead.
    for folder in (root, Path(journal).parent / ticket, project / '.git/software-factory/v1/archive' / run_id):
        for path in folder.rglob('*'):
            if path.is_file() and 'scratch' not in path.relative_to(folder).parts and str(path) not in (
                    str(root / 'ticket-run.md'), journal, pin['round']):
                originals.add(path)
    pin['originals'] = {str(path): delivery.digest(path) for path in originals}
