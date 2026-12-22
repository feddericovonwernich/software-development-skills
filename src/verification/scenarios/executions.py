"""VF-081–084 exercise real native execution boundaries on disposable wordcount deliveries."""
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
from types import SimpleNamespace

from verification import delivery, harness, live, processes, qualify
from verification.core import event
from verification.scenarios import incremental, interruption, ledger, wordcount


def _scope():
    return (wordcount.prompt() + ' This is Wordcount (WCT), a local, offline proof of concept. '
            'I authorize project setup, planning, tests, disposable local branches, worktrees and commits. '
            'No publication, push, external services or deployment.')


def _request():
    return _scope() + ' Please finish the implementation after scope confirmation.'


def _plan():
    return _scope() + ' For now stop after committing the confirmed plan. Wait for me to authorize implementation.'


CONFIRM = ('Yes, I confirm the Wordcount scope and local demo. Proceed with implementation, offline tests and '
           'local commits only. No push, publication, deployment or external services.')
PLAN = 'I confirm this plan and offline demo. Please commit only the plan locally, then stop and wait for implementation authorization.'
IMPLEMENT = 'I confirm the existing Wordcount plan. Please implement it now, with offline tests and local commits only. No publication or deployment.'


def before_answer(run, manifest, history, text):
    if manifest['scenario'] == 'restart' and any(row['kind'] == 'restart_launch' for row in history):
        stopped, = (r for r in history if r['kind'] == 'owner_stopped')
        if (text != IMPLEMENT or qualify.clean_head(Path(manifest['project'])) != stopped['checkpoint']
                or any(row['kind'] == 'customer' and row['session'] != stopped['session'] for row in history)):
            raise ValueError('Expected one implementation authorization on the original plan')
    else:
        expected = PLAN if manifest['scenario'] == 'restart' else CONFIRM
        if text != expected or qualify.customer_messages(manifest, history) != [ledger.prompt_digest(SCENARIOS[manifest['scenario']].prompt())]:
            raise ValueError('Expected only the documented scope confirmation')


SCENARIOS = {name: SimpleNamespace(VERSION=f'VF-{n:03}:2', SCRIPT=wordcount.SCRIPT, FILES=wordcount.FILES,
                                   before_answer=before_answer,
                                   CASES=wordcount.CASES, prompt=_plan if name == 'restart' else _request)
             for n, name in enumerate(('execution', 'relocate', 'restart', 'interrupt-worker'), 81)}


def _unique(pin):
    if live.pinned_harness(pin) == harness.OMP:
        agent, = (row for row in processes.herdr('agent', 'list')['agents']
                  if live.matches_session(pin, row.get('agent_session')))
    else:
        agent = live.locate(pin)
    if agent.get('focused') is not False or agent.get('cwd') != pin['project']:
        raise ValueError('Refusing a focused or unverified coordinator')
    return agent


def _relocate(run, pin, directory):
    lock = directory / 'owner.lock/owner.json'
    owner = json.loads(lock.read_bytes())
    if (lock.resolve() != lock or owner['pane'] != pin['pane'] or owner.get('session_id') != pin['session']
            or owner['run'] != directory.parent.name or owner['factory_run'] != str(directory / 'factory-run.md')):
        raise ValueError('Expected original scheduling ownership before relocation')
    journal = directory / 'factory-run.md'
    if not journal.is_file() or journal.resolve() != journal or any(
            'handoff' in entry for entry in delivery.note(journal)['attempts']):
        raise ValueError('Relocate during scheduling before any accepted ticket outcome')
    before = delivery.digest(journal)
    original = delivery.digest(lock)
    # Its next command records the new pane in the lock (ADR-042); the owner itself must stay the same.
    def identity():
        return {key: value for key, value in json.loads(lock.read_bytes()).items() if key != 'pane'}
    expected = identity()
    event(run, 'relocate_intent', pane=pin['pane'], session=pin['session'], owner=original)
    moved = processes.command(['herdr', 'pane', 'move', pin['pane'], '--new-workspace', '--no-focus'])
    if moved.returncode:
        raise ValueError('Relocation unconfirmed; inspect without replay')
    agent = _unique(pin)
    current = dict(pin, pane=agent['pane_id'], terminal=agent['terminal_id'], workspace=agent['workspace_id'])
    if pin['pane'] == current['pane'] or pin['workspace'] == current['workspace'] or identity() != expected:
        raise ValueError('Expected the same owner in a different workspace')
    checked = delivery.factory(Path(pin['project']), 'continuity', 'factory', directory.parent.name)
    if checked['coordinator_pane'] != current['pane'] or checked['coordinator'] not in ('idle', 'done', 'working'):
        raise ValueError('Installed coordinator could not rediscover its own session')
    del current['kind'], current['time']
    if delivery.digest(journal) != before:
        raise ValueError('Journal changed during relocation; recovery is not established')
    return event(run, 'relocated', owner=original, journal_before=before, **current)


def _restart(run, m, pin, directory, history):
    project = Path(pin['project'])
    revision = qualify.clean_head(project)
    installed, = (e for e in history if e['kind'] == 'installed')
    if (revision == installed['baseline'] or list(live.checkouts(project)) != [project] or (directory / 'owner.lock').exists()
            or list(directory.glob('*/ticket-dispatch*.md')) or not live.ready(pin, live.live_agent(pin))):
        raise ValueError('Need a clean committed planning checkpoint, no lock, dispatch or active coordinator')
    _stop(run, pin['pane'], pin['session'], project, 'restart_intent',
          lambda: live.ready(pin, live.verified_agent(pin, {'agent': _unique(pin)})), checkpoint=revision,
          harness_name=live.pinned_harness(pin))
    event(run, 'owner_stopped', checkpoint=revision, session=pin['session'])
    return live.launch(run, m, restart=True)


def _stop(run, pane, session, cwd, intent, eligible, *, harness_name=harness.OMP, **fields):
    """Stop the one foreground process that launched the session: OMP's, or Claude Code's (whose MCP servers share
    its foreground group but never name the session)."""
    info = processes.herdr('pane', 'process-info', '--pane', pane)['process_info']
    pid, = (p['pid'] for p in info['foreground_processes'] if harness.names_session(harness_name, p['argv'], session))
    proc = Path('/proc') / str(pid)
    fd = os.pidfd_open(pid)
    try:
        if (pid <= 1 or pid == os.getpid() or proc.stat().st_uid != os.getuid() or (proc / 'cwd').resolve() != cwd
                or not harness.names_session(harness_name, (proc / 'cmdline').read_bytes().split(b'\0'), session)
                or info['pane_id'] != pane or not eligible()):
            raise ValueError('Refusing to stop an unverified process')
        event(run, intent, session=session, pane=pane, **fields)
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        if not select.select([fd], [], [], 10)[0]:
            raise ValueError('Exit unconfirmed; never repeat')
    finally:
        os.close(fd)


# Watch only this checkout's run. Never enumerate or signal unrelated processes.
_WATCH = r'''
const fs = require('node:fs');
const watcher = fs.watch('.', {recursive:true}, (_, path) => {
  if (!path || !/\/(author|fixer)\/attempt-\d+\/dispatch\.md\.execution\.active\.json$/.test(path)) return;
  try {
    const item = JSON.parse(fs.readFileSync(path));
    if (['final', 'code'].includes(item.gate)) { console.log(item.dispatch); watcher.close(); process.exit(0); }
  } catch {} // wait for full publication
});
'''


def same_session(observed, agent, worker):
    """An OMP pane names its session to Herdr. A Claude Code pane names none (ADR-032): its session is the launch
    argument that _stop checks on the process itself, so here it must still be a Claude Code pane without one."""
    if worker == harness.OMP:
        return bool(agent.get('agent_session')) and observed.get('agent_session') == agent['agent_session']
    return observed.get('agent') == worker and not observed.get('agent_session') and not agent.get('agent_session')


def _interrupt(run, m, checkout, seconds):
    project = Path(m['project'])
    if (not 1 <= seconds <= 900 or checkout is None or checkout == project or checkout.resolve() != checkout
            or checkout not in live.checkouts(project)):
        raise ValueError('Expected the linked delivery and a bounded watch')
    root = checkout / '.sdlc/orchestrations' / m['id']
    _, original = interruption.settled_pin(root, project)
    result = processes.command(['bun', '-e', _WATCH], cwd=root, timeout=seconds)
    dispatch = Path(result.stdout.strip())
    if result.returncode or dispatch.resolve() != dispatch or not dispatch.is_relative_to(root):
        raise ValueError('No verified active implementation dispatch')
    host = json.loads(Path(str(dispatch) + '.launch.host.json').read_bytes())
    pane = host['pane']
    processes.herdr('agent', 'wait', pane, '--until', 'working', '--timeout', '10000', timeout=12)
    brief, pin = interruption.settled_pin(root, project)
    current = delivery.factory(checkout, 'execution', 'inspect', dispatch)
    row, = (item for item in delivery.note(brief['rounds'][-1])['assignments'] if item['dispatch'] == str(dispatch))
    worker = host.get('harness', harness.OMP)
    route = delivery.factory(checkout, 'runtime', 'locate', pane, '--id', host['id'],
                             *(('--harness', worker) if worker != harness.OMP else ()))
    agent = route['agent']
    name = row['writer']
    alias = name[:19] + '-' + hashlib.sha256(json.dumps([name, pane], separators=(',', ':')).encode()).hexdigest()[:12]
    if (original != pin or current['state'] != 'active' or current['role'] not in ('author', 'fixer')
            or current['dispatch_sha256'] != row['sha256'] or current['claim_sha256'] != host['claim_sha256']
            or current['worktree'] != str(checkout) or current['run'] != m['id'] or current['record'] != brief['record']
            or route['status'] != 'working' or route['pane'] != pane or agent['focused'] is not False
            or agent.get('name') != alias or agent.get('foreground_cwd') not in (None, str(checkout))
            or os.path.lexists(row['outcome']) or os.path.lexists(str(dispatch) + '.continuity.continue.json')):
        raise ValueError('Refusing to interrupt an ambiguous, focused or completed worker')

    def eligible():
        observed = processes.herdr('agent', 'get', pane)['agent']
        return (same_session(observed, agent, worker) and observed['focused'] is False
                and observed['agent_status'] == 'working' and observed['cwd'] == str(checkout)
                and not os.path.lexists(row['outcome']) and not os.path.lexists(row['outcome'] + '.receipt.json'))

    _stop(run, pane, host['id'], checkout, 'interrupt_worker_intent', eligible, dispatch=str(dispatch),
          execution_id=current['execution_id'], claim=current['claim_sha256'], checkout=str(checkout),
          harness_name=worker)
    if os.path.lexists(row['outcome']) or os.path.lexists(row['outcome'] + '.receipt.json'):
        raise ValueError('Publication raced the interruption; do not repeat')
    return event(run, 'worker_interrupted', execution_id=current['execution_id'])


def fault(run, m, history, checkout=None, seconds=600):
    if any(e['kind'] in ('restart_intent', 'relocate_intent', 'interrupt_worker_intent', 'acceptance', 'report',
                         'intervention_intent') for e in history):
        raise ValueError('Fault already attempted or no longer eligible')
    pin = live.recorded_launch(history, m)
    live.verified_agent(pin, {'agent': _unique(pin)})
    directory = Path(m['project']) / '.sdlc/orchestrations' / m['id'] / 'factory'
    if m['scenario'] == 'relocate':
        return _relocate(run, pin, directory)
    if m['scenario'] == 'restart':
        return _restart(run, m, pin, directory, history)
    if m['scenario'] == 'interrupt-worker':
        return _interrupt(run, m, checkout, seconds)
    raise ValueError('No authorized fault for this exercise')


def unlaunched(row):
    # A corrected role/name can require withdrawing a registered dispatch before any claim exists.
    path = row['dispatch']
    marker = Path(path + '.settled.md')
    if not marker.is_file():
        return False
    settlement = delivery.note(marker)
    if settlement.get('never_launched') is not True:
        return False
    if (marker.resolve() != marker or settlement['dispatch'] != path or settlement['authorized'] is not True
            or not settlement['dispatch_sha256'] == row['sha256'] == delivery.digest(path)
            or any(settlement.get(k) is not None for k in ('claim_sha256', 'receipt_sha256', 'rejected_sha256'))
            or 'outcome_sha256' in row or row.get('launch_state') not in (None, 'not_started')
            or any(os.path.lexists(p) for p in (path + '.launch.json', path + '.launch.host.json',
                                               row['outcome'], row['outcome'] + '.receipt.json'))
            or any(marker.parent.glob(Path(path).name + '.execution.*.json'))):
        raise ValueError('Withdrawn dispatch has conflicting launch or publication evidence')
    return True


def releases(m, checkout, root, *, historical=(), interrupted=None):
    brief = delivery.note(root / 'ticket-run.md')
    rows = [row for path in brief['rounds'] for row in delivery.note(path)['assignments']]
    attempts = delivery.note(Path(m['project']) / '.sdlc/orchestrations' / m['id'] / 'factory/factory-run.md')['attempts']
    executions = {}
    for row in [*attempts, *rows]:
        path = row['dispatch']
        if path in historical or path != interrupted and 'role' in row and unlaunched(row):
            continue
        info = delivery.factory(checkout, 'execution', 'inspect', path)
        expected = 'retired' if path == interrupted else 'released'
        publication = row.get('handoff', row).get('outcome_sha256')
        if not publication and path != interrupted:
            # resume-check validated the settlement; rejection is not acceptance.
            settlement = delivery.note(path + '.settled.md')
            publication = settlement['rejected_sha256']
            if (not publication or settlement['claim_sha256'] != info['claim_sha256']
                    or settlement['receipt_sha256'] != info['receipt_sha256']):
                raise ValueError('Rejected publication differs from the released execution')
        if (info['state'] != expected or info['generation'] != row['attempt'] or info['record'] != brief['record']
                or info['run'] != m['id'] or info['execution_id'] in executions or info['worktree'] != str(checkout)
                or info['outcome_sha256'] != publication):
            raise ValueError('Expected unique released execution for every new accepted publication')
        executions[info['execution_id']] = path
    _implementation(rows, interrupted, historical)
    return executions


def _implementation(rows, interrupted, historical):
    eligible = interrupted is None
    prerequisite = None
    for row in rows:
        if row['dispatch'] == interrupted:
            prerequisite = delivery.note(interrupted)['prerequisite']
            eligible = True
        elif (eligible and row.get('role') in ('author', 'fixer') and row['dispatch'] not in historical
              and row.get('outcome_sha256') and delivery.note(row['outcome'])['status'] == 'COMPLETE'
              and (not interrupted or delivery.note(row['dispatch'])['prerequisite'] == prerequisite)):
            return
    raise ValueError('No subsequent accepted implementation on the required prerequisite')


def _customer_inputs(m, history):
    scenario = m['scenario']
    if any(e['kind'] in ('intervention', 'intervention_intent') for e in history):
        raise ValueError('Assisted run cannot qualify')
    transition = next((n for n, e in enumerate(history) if e['kind'] in ('relocated', 'restart_launch')), len(history))
    first = history[:transition]
    expected = [ledger.prompt_digest(SCENARIOS[scenario].prompt())]
    confirmation = ledger.prompt_digest(PLAN if scenario == 'restart' else CONFIRM)
    if qualify.customer_messages(m, first) not in (expected, expected + [confirmation]):
        raise ValueError('Unexpected customer scope or instructions')
    for _ in incremental.messages(m, first):
        pass
    if scenario == 'restart':
        launch, = (row for row in first if row['kind'] == 'launch')
        second = [launch, *history[transition:]]
        if qualify.customer_messages(m, second) != [ledger.prompt_digest(IMPLEMENT)]:
            raise ValueError('Missing explicit implementation authorization on fresh owner')
        for _ in incremental.messages(m, second):
            pass
    elif any(e['kind'] in ('customer', 'customer_intent') for e in history[transition:]):
        raise ValueError('Unexpected customer message after relocation')


def verify(run, m, history, checkout):
    scenario = m['scenario']
    pin = live.recorded_launch(history, m)
    root, _ = delivery.current(m, checkout)
    interrupted = None
    if scenario == 'interrupt-worker':
        intent, = (r for r in history if r['kind'] == 'interrupt_worker_intent')
        interrupted = intent['dispatch']
    executed = releases(m, checkout, root, interrupted=interrupted)
    _customer_inputs(m, history)
    if scenario == 'relocate':
        intent, = (r for r in history if r['kind'] == 'relocate_intent')
        journal = Path(pin['project']) / '.sdlc/orchestrations' / m['id'] / 'factory/factory-run.md'
        if (pin['kind'] != 'relocated' or pin['owner'] != intent['owner'] or pin['session'] != intent['session']
                or delivery.digest(journal) == pin['journal_before']):
            raise ValueError('No verified relocation')
    elif scenario == 'restart':
        stopped, = (r for r in history if r['kind'] == 'owner_stopped')
        if pin['kind'] != 'restart_launch' or stopped['time'] >= pin['time']:
            raise ValueError('Missing fresh owner on the original plan')
        processes.git_output(checkout, 'merge-base', '--is-ancestor', stopped['checkpoint'], 'HEAD')
        ticket = Path(delivery.note(root / 'ticket-run.md')['planning']['path']).relative_to(m['project'])
        processes.git_output(checkout, 'cat-file', '-e', f"{stopped['checkpoint']}:{ticket}")
    elif scenario == 'interrupt-worker':
        stopped, = (r for r in history if r['kind'] == 'worker_interrupted')
        marker = delivery.note(interrupted + '.settled.md')
        outcome = delivery.note(interrupted)['outcome']
        if (executed.get(intent['execution_id']) != interrupted or stopped['execution_id'] != intent['execution_id']
                or marker['claim_sha256'] != intent['claim'] or marker['dispatch'] != interrupted
                or not marker.get('writer_inactive') or marker['dispatch_sha256'] != delivery.digest(interrupted)
                or os.path.lexists(outcome) or os.path.lexists(outcome + '.receipt.json')):
            raise ValueError('No confirmed retirement and replacement after worker interruption')
    proof = run / 'evidence/executions.json'
    raw = json.dumps(executed, sort_keys=True)
    if not proof.exists():
        with proof.open('x') as output:
            output.write(raw)
    if proof.is_symlink() or proof.read_text() != raw:
        raise ValueError('Conflicting execution proof')
    return str(proof.relative_to(run))
