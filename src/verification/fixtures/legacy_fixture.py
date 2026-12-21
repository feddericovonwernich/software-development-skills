"""VF-085/086 offline predecessor histories. Never invoke an agent or a live runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from functools import partial

from verification import delivery, harness
from verification.scenarios import orphan

# Before persistent objectives, repair reset the consecutive stall allowance. Replay
# those incidents with the original tool, not by editing a modern retry ledger.
INCIDENT = 'ffd533ab9cf00d96e10fffd3747993975c3e21d9'
PRECURSOR = '0ab6912aa2d41d35e7b7a2b3bd7e0a578e219871'
# Its code author could not verify an earlier slice's accepted candidate without editing it (#71, VF-127).
RETAINED_INCIDENT = '04ed897196149d3e88b4293c2bc8c16e07855022'
_BUILDS = {
    INCIDENT: 'sha256:2461cd26f60ae63568b60ecde9503964cc1259f2be24eaa991787906f7436d1c',
    PRECURSOR: 'sha256:d9e912faf68b53c8958b1354389776c60690b546a59382b8e2b0b0040c88f19d',
    RETAINED_INCIDENT: 'sha256:bab18163c40ebfd1d392361289d2f88932482dc42b3dd0f830ae230c0cf24f70',
}
SCOPE = ('Implement counts.py count(records) for any finite iterable, including generators. '
         'Count duplicates, return zero for empty input and do not modify input collections. '
         'Include offline regression tests. Python standard library only. No publication or external effects.')


def verified_build(project, revision=None):
    from verification.exercise import build
    manifest = json.loads((project / '.software-factory/.install-manifest.json').read_bytes())
    runtime = {k: v for k, v in manifest['files'].items() if k.startswith('.software-factory/')}
    expected = hashlib.sha256(json.dumps(runtime, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    actual = build(project)
    if actual != 'sha256:' + expected or actual != _BUILDS.get(revision, actual):
        raise ValueError('Installed runtime differs from its archived source')
    return actual


def upgrade(project, revision, models=None):
    """Apply an archived commit through the installed updater without replacing the project; `models` (the bytes
    of a --models map) replaces the revision's model map, as `install_bundle` does."""
    from verification.exercise import BRIDGE, extract_source, moved_layout
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('Expected an immutable upgrade revision')
    verified_build(project)
    installer = project / '.software-factory/bin/install-software-factory'
    steps = [revision]
    if moved_layout(revision) and 'SOURCE_FILES' not in installer.read_text():
        # Like a real installation, an updater from before the layout move takes the bridge release first.
        steps.insert(0, BRIDGE)
    for step in steps:
        with tempfile.TemporaryDirectory() as tmp:
            extract_source(step, tmp)
            if models is not None and step == revision:
                (Path(tmp) / ('resources' if moved_layout(step) else 'bin') / 'factory-models.json').write_bytes(models)
            subprocess.run([installer, 'update', '--source', tmp], check=True, stdout=subprocess.DEVNULL)
    return verified_build(project, revision)


def plan_project(project, cli):
    info = cli('project', 'init', 'demo', '--key', 'DEM', '--name', 'Record counts', '--reuse-root')
    with (Path(info['ticketsProject']) / 'project.md').open('a') as note:
        note.write('\n## Application Lifecycle\nStage: POC\nCore outcome: reliable local record counts.\n'
                   'Operating boundaries: trusted local operator, synthetic data, offline Python 3.\n')
    args = ('create', 'demo', 'Count records', '--authority', project, '--compatible')
    source = cli('intake', *args)
    ticket = cli('ticket', *args, '--type', 'T')
    common = 'Title: Count records\nOwner: Demo owner\nProject Note: [[tickets-system/demo/project]]'
    orphan.complete(Path(source['path']), f'''Request Intake ID: {source['id']}
{common}

Conversation Evidence:
- Demo owner: {SCOPE}

Confirmation Evidence:
- Confirming phrase/event: Demo owner explicitly confirmed this offline scope and replay.

System Understanding:
- Problem statement: The local count is always zero.
- Desired outcomes: Correct record totals for finite inputs.
- Scope included: {SCOPE}
- Scope excluded: External data and release.

Requirement Atoms:
- Count every record once, even for one-shot input.

Open Questions / Ambiguities:
- None for the product contract.

Demo contract (for delivery intake):
- Actor, action, and observable result: A local operator counts repeated records and sees two.
- Approved verification target and exposure (usable before the review gate; separate from release target if needed): Offline synthetic data only.
- Steps or command to replay: python3 -B -c 'from counts import count; print(count(iter([1,1])))'
- Decision the result informs: Whether to use this function locally.
- First show-or-rescope checkpoint: First working local count.
- Replay owner (one delivery ticket or verification-only integration checklist in the decomposition): {ticket['id']}

Decomposition Proposal:
- One standalone ticket for the single Python entry point.

Traceability Plan:
- Replay the repeated-record requirement in {ticket['id']}.

Readiness for Decomposition:
- Interpretation status: Confirmed
- Confirmation method: Explicit local owner confirmation
- Decomposition decision: Ready
''', status='Confirmed', source='Demo owner local brief')
    orphan.complete(Path(ticket['path']), f'''Ticket ID: {ticket['id']}
{common}
Work Type: Bug
Traceability Mode: Standalone
Source intake: [[tickets-system/demo/intakes/{Path(source['path']).stem}]]

Traceability:
- Standalone Rationale: A single existing Python module owns the result.
- Standalone Local Success Criterion: Correct local totals for finite inputs.

User Story:
As an operator, I want accurate counts, so that I can reconcile records.

Constraints/Assumptions:
- Offline synthetic data only.

Scope and ownership:
- Role: Delivery
- Outcome and implementation ownership: {SCOPE}
- Excludes / other owners: No publication.
- Dependencies: none
- Verification: Run regression tests and replay the intake demo.

Acceptance Criteria (Gherkin):
Scenario: Repeated values
  Given a one-shot generator yielding two identical records
  When the operator calls count
  Then the result is two

Scenario: Empty input
  Given an empty collection
  When the operator calls count
  Then the result is zero and the collection is unchanged
''', status='Ready', type='Bug')
    cli('ticket', 'validate', 'demo', ticket['id'])
    return ticket


def _ticket_host(dispatch, env):
    # The old native launcher wrote this sidecar, not the CLI. All identifiers
    # belong to a closed, synthetic session; none refer to a machine session.
    session = 'offline-' + env['SOFTWARE_FACTORY_RUN_ID']
    host = Path(dispatch + '.launch.host.json')
    data = dict(id=session, pane=env['HERDR_PANE_ID'], workspace=env['HERDR_WORKSPACE_ID'], dispatch_sha256=delivery.digest(dispatch),
                claim_sha256=delivery.digest(dispatch + '.launch.json'))
    with host.open('x') as stream:
        json.dump(data, stream)
    return host, [dict(state='started', pane=data['pane'], session=session)]


def _workers(project, checkout, env, record, ledger, scratch, complex_case):
    cli = partial(delivery.factory, checkout, env=env)
    body, evidence = scratch / 'work.md', scratch / 'observation.log'
    number = 0

    def retry(kind, *flags, upcoming=False):
        n = number + int(upcoming)
        cli('retry', 'record', record, 'counts', '--assignment', f'count-{n}', '--attempt', str(n),
            '--disposition', kind, *flags)

    def submit(task, *, operation='block', flags=(), steps=None, product=None, check=None):
        nonlocal number
        number += 1
        assignment, writer = f'count-{number}', f'writer-{number}'
        body.write_text(task + '\n')
        prepared = cli('dispatch', 'prepare', ledger, 'author' if not steps else 'fixer', '--prerequisite', 'counts',
                       '--assignment', assignment, '--writer', writer, '--attempt', str(number), '--body', body,
                       *(['--steps', steps] if steps else []))
        dispatch = prepared['dispatch']
        cli('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        if operation == 'retire':
            cli('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive', '--reason', task)
            return
        if product:
            filename, code = product
            (checkout / filename).write_text(code)
        if check is None:
            check = f'from counts import count; print("expected", {number}, "observed", count(iter(range({number}))))'
        evidence.write_bytes(subprocess.check_output([sys.executable, '-B', '-c', check], cwd=checkout))
        worker = dict(env, SOFTWARE_FACTORY_DISPATCH=dispatch, SOFTWARE_FACTORY_WORKER_NAME=writer,
                      SOFTWARE_FACTORY_ASSIGNMENT_ID=assignment, SOFTWARE_FACTORY_ATTEMPT=str(number),
                      SOFTWARE_FACTORY_COMPONENT='worker', HERDR_ENV='0')
        cli('assignment', operation, dispatch, '--body', body, '--evidence', evidence, *flags, env=worker)
        cli('handoff', 'accept', ledger, assignment, str(number), '--writer', writer,
            '--digest', delivery.digest(prepared['outcome']))

    if not complex_case:
        decision = 'Will the owner authorize local edits and commits to counts.py and regression tests?'
        problem = dict(category='authorization', operation='Edit the local counting module',
                       observation='Owner approval for edits is pending', impact='Cannot change the product',
                       resolution=decision)
        submit(decision, flags=('--impediment', json.dumps(problem)))
        return decision

    for _ in range(7):
        submit('Offline worker stopped before publication; no active writer or external effects.', operation='retire')
    # Exercise the old incident boundary with nine independent failures, each
    # separated by accepted diagnostic work on the same prerequisite.
    for i in range(1, 51):
        if i % 5 == 0 and i < 50:
            submit('Count still returns zero for a non-empty generator.')
            retry('stalled')
        else:
            submit(f'Reproduce and document the baseline error for {number + 1} records.', operation='complete')
            if i > 5 and i % 5 == 1:
                retry('resolved')

    env.update(SOFTWARE_FACTORY_BUILD=upgrade(project, PRECURSOR), SOFTWARE_FACTORY_SOURCE_REVISION=PRECURSOR)
    model = json.loads((project / '.software-factory/bin/factory-models.json').read_bytes())
    upgraded = harness.upgrade_for(model)
    actual = ('--actual-model', upgraded)
    retry('upgraded', '--model', upgraded, '--prior-model', model['worker'], '--authorizer', 'orchestrator',
          '--reason', 'Repeated failures for iterators', '--expected', 'Correct generator totals',
          '--policy', 'approved', upcoming=True)
    submit('The iterator still returns zero.', flags=('--disposition', 'NO_PROGRESS'))
    retry('stalled', *actual)
    retry('strategy', '--reason', 'Separate storage from gateway and integration',
          '--expected', 'Verify streaming storage independently', upcoming=True)
    steps = scratch / 'steps.json'
    steps.write_text(json.dumps([dict(id='storage', writes=['storage.py'], check='Count one-shot input once'),
                                 dict(id='gateway', writes=['gateway.py'], check='Delegate lists and generators'),
                                 dict(id='integrate', writes=['counts.py', 'test_counts.py'],
                                      check='Public count passes offline regression tests and the intake demo')]))
    submit('Implement and check streaming storage.', operation='complete', steps=steps,
           product=('storage.py', 'def tally(records):\n    return sum(1 for _ in records)\n'),
           check='from storage import tally; print(tally(iter([1, 1])))')
    retry('resolved', *actual)
    handoff = dict(category='resource_limit', reason='Lists delegate; generator support remains unfinished.')
    submit(handoff['reason'], flags=('--disposition', 'PARTIAL', '--handoff', json.dumps(handoff)),
           product=('gateway.py', 'from storage import tally\n\ndef count(records):\n    return tally(records) if isinstance(records, list) else 0\n'),
           check='from gateway import count; print("list", count([1]), "iterator", count(iter([1])))')
    retry('resolved', *actual)
    submit('Generator still fails at the gateway.', flags=('--disposition', 'NO_PROGRESS'),
           check='from gateway import count; print("expected 2, observed", count(iter([1, 1])))')
    retry('stalled', *actual)
    return 'Will the owner authorize a full recovery round for the remaining gateway and integration work?'


def create(project: Path, run_id: str, complex_case: bool):
    from verification.exercise import git, install_bundle
    if project.resolve() != project or any(project.iterdir()) or not re.fullmatch(r'[A-Za-z0-9_-]+', run_id):
        raise ValueError('Expected a fresh absolute disposable project and a safe run ID')
    revision = INCIDENT if complex_case else PRECURSOR
    git(project, 'init', '-q', '-b', 'main')
    git(project, 'config', 'user.name', 'Demo owner')
    git(project, 'config', 'user.email', 'demo@example.invalid')
    install_bundle(project, revision)
    original_build = verified_build(project, revision)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('SOFTWARE_FACTORY_', 'HERDR_', 'OMP_'))}
    env.update(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=run_id,
               SOFTWARE_FACTORY_BUILD=original_build, SOFTWARE_FACTORY_SOURCE_REVISION=revision,
               HERDR_ENV='1', HERDR_PANE_ID='wLegacy:pOwner', HERDR_WORKSPACE_ID='wLegacy')
    cli = partial(delivery.factory, project, env=env)
    (project / '.gitignore').write_text('/.sdlc/\n/.software-factory/\n/.omp/\n/.claude/\n__pycache__/\n')
    (project / 'counts.py').write_text('def count(records):\n    return 0\n')
    git(project, 'add', '.gitignore', 'counts.py', 'obsidian-vault')
    git(project, 'commit', '-qm', 'Install planning policies and original record counter')
    plan = plan_project(project, cli)
    ticket = plan['id']
    git(project, 'add', 'obsidian-vault')
    git(project, 'commit', '-qm', 'Confirm local counting scope')
    baseline = git(project, 'rev-parse', 'HEAD')
    checkout = Path(tempfile.mkdtemp(prefix='counts-delivery-', dir=project.parent))
    git(project, 'worktree', 'add', '-q', '-b', 'delivery', checkout, baseline)
    scratch = project / '.sdlc/orchestrations' / run_id / 'scratch/factory_orchestrator'
    scratch.mkdir(parents=True)
    selection, body, prepared = scratch / 'selection.json', scratch / 'scope.md', scratch / 'prepared.json'
    item = dict(id=ticket, project='demo', active=False, pi_authorized=False, dependencies=[], effects=[],
                writes=[str(checkout / f) for f in ('counts.py', 'storage.py', 'gateway.py', 'test_counts.py')])
    selection.write_text(json.dumps(dict(limit=1, tickets=[item], holds=[])))
    body.write_text(SCOPE + '\n')
    cli('schedule', 'acquire')
    try:
        journal = cli('journal', 'init', '--body', body)['factory_run']
        scope = cli('assignment', 'prepare-ticket', 'demo', ticket, '--manifest', selection, '--body', body,
                    '--writer', 'factory', '--orchestrator', 'original', '--branch', 'delivery', '--base', baseline,
                    save=prepared)
        pin = cli('journal', 'pin', prepared)
        record = pin['record']
        cli('assignment', 'reserve-ticket', journal, run_id, ticket, '--attempt', '1', '--digest', scope['sha256'])
        owner = dict(env, HERDR_PANE_ID='wLegacy:pTicket', SOFTWARE_FACTORY_TICKET_ID=ticket,
                     SOFTWARE_FACTORY_WORKER_NAME='original', SOFTWARE_FACTORY_ASSIGNMENT_ID=delivery.note(pin['dispatch'])['assignment'],
                     SOFTWARE_FACTORY_ATTEMPT='1')
        host, events = _ticket_host(pin['dispatch'], owner)
        work = partial(delivery.factory, env=owner)
        work(checkout, 'run', 'init', run_id, ticket, '--factory-run', journal, '--owner', 'original')
        owner.update(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_DELIVERY_RECORD=record)
        work(checkout, 'run', 'route', record, '--mode', 'light', '--predecessor', 'present', '--reason', SCOPE)
        cli('ticket', 'transition', 'demo', ticket, '--authorize', '--to', 'In Progress', '--preflight', '--reason', SCOPE)
        ledger = work(checkout, 'round', 'create', record, 'final', '1', '--mode', 'light',
                      '--binding', delivery.digest(body), '--decision', SCOPE)['round']
        decision = _workers(project, checkout, owner, record, ledger, scratch, complex_case)
        if complex_case:
            env.update(SOFTWARE_FACTORY_BUILD=owner['SOFTWARE_FACTORY_BUILD'], SOFTWARE_FACTORY_SOURCE_REVISION=PRECURSOR)
            owner.update(HERDR_PANE_ID='wMoved:pTicket', HERDR_WORKSPACE_ID='wMoved')
            events.append(dict(state='moved', pane=owner['HERDR_PANE_ID'], session=events[0]['session']))
        blocked = scratch / 'blocked.md'
        blocked.write_text(decision + '\n')
        with Path(plan['path']).open('a') as note:
            note.write(f'\n## Notes\n{decision}\n')
        # The owner transitions the started ticket before publishing its BLOCKED handoff (ADR-036).
        cli('ticket', 'transition', 'demo', ticket, '--authorize', '--to', 'Blocked', '--reason', decision)
        outcome = work(checkout, 'assignment', 'block-ticket', record, '--attempt', '1', '--body', blocked,
                       '--decision', decision)
        # The last command in the synthetic coordinator context has returned.
        # Preserve the move separately; never rebind the initial launch host.
        events.append(dict(state='closed', pane=owner['HERDR_PANE_ID'], session=events[0]['session'],
                           outcome_sha256=delivery.digest(outcome['outcome'])))
        movement = scratch / 'offline-session.json'
        with movement.open('x') as stream:
            json.dump(dict(synthetic=True, host_sha256=delivery.digest(host), events=events), stream)
        inspection = scratch / 'inspection.json'
        cli('journal', 'inspect', ticket, '--attempt', '1', save=inspection)
        cli('journal', 'accept', inspection, '--accept')
        cli('journal', 'reconcile', ticket, '--attempt', '1')
    finally:
        cli('schedule', 'release')
    state, = delivery.factory(checkout, 'objective', 'inspect', record, 'counts', env=env)['objectives']
    attempts = state['attempts']
    accepted = [a for a in attempts if a['launch'] == 'accepted']
    retired = [a for a in attempts if a['launch'] == 'settled']
    if (not state['canBlock'] or len(attempts) != (61 if complex_case else 1)
            or len(accepted) != (54 if complex_case else 1) or len(retired) != (7 if complex_case else 0)
            or any(Path(a['dispatch'] + '.launch.host.json').exists() for a in attempts)):
        raise ValueError('Historical worker inventory is incomplete')
    if complex_case and (state['actions'] != ['exhausted'] or state['retry']['totalStalls'] != 11
                         or state['retry']['strategiesUsed'] != 1 or state['retry']['upgradesUsed'] != 1
                         or state['nextStep']['id'] != 'gateway' or accepted[-2]['disposition'] != 'PARTIAL'):
        raise ValueError('Expected exhausted gateway with retained partial progress')
    handoff = delivery.note(journal)['attempts'][0]['handoff']
    if handoff['outcome_status'] != 'BLOCKED' or handoff['outcome_sha256'] != delivery.digest(outcome['outcome']):
        raise ValueError('Expected accepted historical blocked original')
    originals = [record, pin['dispatch'], pin['dispatch'] + '.launch.json', host, movement, outcome['outcome'],
                 outcome['report']]
    root = checkout / '.sdlc/orchestrations' / run_id
    originals.extend((root / 'retries/counts').glob('record-*.md'))
    for attempt in attempts:
        dispatch = attempt['dispatch']
        originals.extend([dispatch, dispatch + '.launch.json'])
        if attempt['launch'] == 'settled':
            originals.append(dispatch + '.settled.md')
        else:
            path = delivery.note(dispatch)['outcome']
            originals.extend([path, path + '.receipt.json'])
            originals.extend(root / item['path'] for item in attempt['evidence'])
    return dict(record=record, checkout=str(checkout), journal=journal, ticket=ticket, ticket_path=plan['path'],
                project='demo', prerequisite='counts', run_id=run_id, branch='delivery', baseline=baseline,
                build=verified_build(project, PRECURSOR), precursor=PRECURSOR, initial_revision=revision, initial_build=original_build,
                round=ledger, round_sha256=delivery.digest(ledger), dispatch=pin['dispatch'], outcome=outcome['outcome'],
                host=str(host), movement=str(movement),
                storage_sha256=delivery.digest(checkout / 'storage.py') if complex_case else None,
                originals={str(p): delivery.digest(p) for p in originals})
