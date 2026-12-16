"""Lose only the pinned, settled contextual host: VF-005 architecture or VF-107 code."""
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess

from verification import delivery, live, processes
from verification.core import event
from verification.scenarios.feature import FILES, SCRIPT

VERSION = 'VF-005:1'
CASES = (
    ('legacy', 'receive 5\nship 2\nstock\n', 'OK\nOK\n3\n'),
    ('empty', 'clear\nstock\n', '0\n0\n'),
    ('reuse', 'receive 7\nclear\nstock\nreceive 4\nclear\nclear\n', 'OK\n7\n0\nOK\n4\n0\n'),
    ('malformed', 'receive 8\nclear 3\nCLEAR\nstock\n clear \nship 1\n', 'OK\nERROR\nERROR\n8\n8\nERROR\n'),
)


def prompt():
    return ('Our warehouse and order-entry clients share the inventory CLI. Add a clear command '
            'that prints the previous physical count as a decimal integer and resets it to zero, '
            'including when empty. No arguments. Preserve all other behavior and error conventions. '
            'Update the shared protocol documentation and automated tests, offline and standard library only.')


def reproduced(results):
    original = ('OK\nOK\n3\n', 'ERROR\n0\n', 'OK\nERROR\n7\nOK\nERROR\nERROR\n',
                'OK\nERROR\nERROR\n8\nERROR\nOK\n')
    return all(case['returncode'] == 0 and base64.b64decode(case['stdout_base64']) == expected.encode()
               for case, expected in zip(results, original, strict=True))


# Arm before review. Watch only this run, without repeatedly reading agent sessions.
_WATCH = r'''
const fs = require('node:fs');
const gate = process.env.VERIFY_REVIEW_GATE;
let settled, release;
const watcher = fs.watch('.', {recursive:true}, (_, file) => {
  if (!file) return;
  if (!settled && /^review-control\/[a-f0-9]{64}\/[^/]+\.settled\.json$/.test(file)) {
    try {
      const receipt = JSON.parse(fs.readFileSync(file));
      if (!receipt.verdictDigest || receipt.assignment.gate !== gate) return;
      settled = file;
      // Release can precede or follow settlement. Never interrupt a still-authorized writer in VF-107.
      if (gate === 'code') release = receipt.assignment.dispatch + '.execution.released.json';
    } catch { return; }
  }
  if (settled && (!release || fs.existsSync(release))) {
    console.log(settled); watcher.close(); process.exit(0);
  }
});
'''


def original_settlement(root, settlement, gate='architecture', *, reservation=None, host_start=None):
    if not settlement.is_relative_to(root / 'review-control') or settlement.resolve(strict=True) != settlement:
        raise ValueError('Expected this delivery’s contextual settlement')
    receipt = json.loads(settlement.read_bytes())
    assignment = receipt['assignment']
    start = reservation or settlement.parent / 'start.json'
    origin = host_start or start
    host = Path(str(origin) + '.host.json')
    dispatch = Path(assignment['dispatch'])
    verdict = dispatch.with_name('verdict.md')
    if (assignment['gate'] != gate or assignment['run'] != root.name
            or start.parent != settlement.parent or start.resolve(strict=True) != start or host.resolve(strict=True) != host
            or origin.parent != settlement.parent or origin.resolve(strict=True) != origin
            or assignment != json.loads(start.read_bytes()) or assignment['host_start'] != str(origin)
            or not dispatch.is_relative_to(root / gate) or dispatch.resolve(strict=True) != dispatch
            or dispatch.parent.parent.name != 'contextual-a' or assignment['verdict'] != str(verdict)
            or digest_mismatch(receipt, start, host, dispatch, verdict, origin)):
        raise ValueError('Contextual publication does not match the original host and run')
    return receipt, dispatch, verdict


def digest_mismatch(receipt, start, host, dispatch, verdict, origin):
    identity = json.loads(host.read_bytes())
    publication = json.loads(verdict.with_name('verdict.md.receipt.json').read_bytes())
    required = {'pane', 'workspace', 'session', 'name'}
    instance = identity.get('instance')
    return (not isinstance(instance, dict) or type(instance.get('pid')) is not int or instance['pid'] <= 1
            or not isinstance(instance.get('scope'), str) or not instance['scope'].strip()
            or not isinstance(instance.get('start'), str) or not instance['start'].isdigit()
            or any(not isinstance(identity.get(k), str) or not identity[k].strip() for k in required)
            or identity['name'] != receipt['assignment']['name']
            or any(receipt.get(key) != identity.get(key) for key in required | {'instance', 'sessionFile'})
            or receipt['hostDigest'] != delivery.digest(host)
            or identity['reservationDigest'] != delivery.digest(origin)
            or receipt['reservationDigest'] != delivery.digest(start)
            or not delivery.digest(dispatch) == receipt['assignment']['dispatch_digest'] == publication['dispatch_sha256']
            or not delivery.digest(verdict) == receipt['verdictDigest'] == publication['outcome_sha256'])


def _target(receipt, checkout):
    host = receipt['instance']
    pid = host['pid']
    scope = Path('/proc/sys/kernel/random/boot_id').read_text().strip() + '/' + os.readlink('/proc/self/ns/pid')
    if host['scope'] != scope or type(pid) is not int or pid <= 1 or pid == os.getpid():
        raise ValueError('Unknown reviewer process scope')
    proc = Path('/proc') / str(pid)
    matches = [a['pane_id'] for a in processes.herdr('agent', 'list')['agents']
               if (a.get('agent_session') or {}).get('value') in (receipt['session'], receipt.get('sessionFile', ''))]
    if matches != [receipt['pane']]:
        raise ValueError('Refusing to interrupt an ambiguous reviewer session')
    agent = processes.herdr('agent', 'get', receipt['pane'])['agent']
    session = agent['agent_session']
    key = json.dumps([receipt['name'], receipt['pane']], separators=(',', ':')).encode()
    alias = receipt['name'][:19] + '-' + hashlib.sha256(key).hexdigest()[:12]
    if (agent['focused'] is not False or agent['agent_status'] not in ('done', 'idle')
            or agent['cwd'] != str(checkout) or agent['name'] != alias
            or agent['pane_id'] != receipt['pane'] or agent['workspace_id'] != receipt['workspace']
            or session['source'] != 'herdr:omp' or session['agent'] != 'omp'
            or not ((session['kind'] == 'id' and session['value'] == receipt['session']) or
                    (session['kind'] == 'path' and receipt.get('sessionFile') and session['value'] == receipt['sessionFile']))
            or proc.stat().st_uid != os.getuid() or (proc / 'cwd').resolve() != checkout
            or (proc / 'stat').read_text().rsplit(') ', 1)[1].split()[19] != host['start']
            or f"--session-id={receipt['session']}".encode() not in (proc / 'cmdline').read_bytes().split(b'\0')):
        raise ValueError('Refusing to interrupt an unverified or active host')


@contextmanager
def _locked(directory):
    # Same directory locks and ordering as handoff.accept. Never wait on a busy writer.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def settled_pin(root, project):
    brief = delivery.note(root / 'ticket-run.md')
    record = Path(brief['record'])
    ticket = brief['ticket']
    if (brief['run'] != root.name or Path(ticket).name != ticket
            or record != project / '.sdlc/orchestrations' / root.name / 'factory' / ticket / 'delivery.json'
            or record.resolve(strict=True) != record or root.resolve(strict=True) != root):
        raise ValueError('Unpinned ticket delivery')
    raw = record.read_bytes()
    pin = json.loads(subprocess.check_output([project / '.software-factory/bin/factory-run-layout', 'open',
                                              record, '--worktree', root.parents[2]], timeout=10))
    if (pin['factory_run'] != str(record.parents[1] / 'factory-run.md') or
            (pin['delivery_root'], pin['planning_root'], pin['ticket'], pin['run']) != (str(root), str(project), ticket, root.name)):
        raise ValueError('Mismatched ticket locator')
    return brief, raw


def released(checkout, receipt, *, continuing=False):
    assignment = receipt['assignment']
    dispatch = assignment['dispatch']
    info = delivery.factory(checkout, 'execution', 'inspect', dispatch)
    host = Path(dispatch + '.launch.host.json')
    observed = json.loads(host.read_bytes())
    if (info['state'] != 'released' or info['role'] != 'contextual-a' or info['worktree'] != str(checkout)
            or info['writer'] != receipt['name'] or info['assignment'] != assignment['assignment_id']
            or str(info['generation']) != assignment['attempt'] or info['binding'] != assignment['review_binding_id']
            or info['outcome_sha256'] != receipt['verdictDigest'] or info['dispatch_sha256'] != assignment['dispatch_digest']
            or info['claim_sha256'] != delivery.digest(dispatch + '.launch.json')
            or host.resolve() != host or observed.get('id') != receipt['session']
            or 'path' in observed and observed['path'] != receipt.get('sessionFile')
            or not observed['workspace'] or not observed['pane']
            or not continuing and any(observed[k] != receipt[k] for k in ('workspace', 'pane'))
            or any(observed[k] != info[k] for k in ('claim_sha256', 'dispatch_sha256'))):
        raise ValueError('Contextual host differs from the released assignment')
    return dict(execution_id=info['execution_id'], launch_host_sha256=delivery.digest(host),
                release_sha256=delivery.digest(dispatch + '.execution.released.json'))


def _stop(run, root, settlement, checkout, name, path, project, original, gate):
    receipt, dispatch, verdict = original_settlement(root, settlement, gate)
    assignment = receipt['assignment']
    start = Path(assignment['host_start'])
    successor = start.with_name(f"{assignment['assignment_id']}.{assignment['attempt']}.next.json")
    if (os.path.lexists(str(start) + '.invalidated') or os.path.lexists(successor)
            or os.path.lexists(str(dispatch) + '.settled.md') or dispatch.parents[3] / 'round.md' != path):
        raise ValueError('Reviewer reservation is no longer current')
    brief, pin = settled_pin(root, project)
    if pin != original or checkout not in live.checkouts(project):
        raise ValueError('Delivery pin changed while awaiting publication')
    before = path.read_bytes()
    snapshot = run / 'before-interruption.md'
    with snapshot.open('xb') as output:
        output.write(before)
    fields = delivery.note(snapshot)
    seat, = [a for a in fields['assignments'] if a['role'] == 'contextual-a']
    if (seat.get('outcome_sha256') and (gate != 'code' or seat['outcome_sha256'] != receipt['verdictDigest'])
            or seat['writer'] != receipt['name'] or seat['dispatch'] != str(dispatch)
            or seat['sha256'] != delivery.digest(dispatch) or seat['assignment'] != assignment['assignment_id']
            or str(seat['attempt']) != assignment['attempt'] or assignment['ticket'] != brief['ticket']
            or fields['ticket'] != brief['ticket'] or fields['binding'] != assignment['review_binding_id']
            or seat['outcome'] != str(verdict) or str(path) != brief['rounds'][-1]):
        raise ValueError('Reviewer is no longer current')
    if gate == 'code' and (fields['scope'] == 'cumulative' or delivery.note(verdict)['status'] != 'COMPLETE'):
        raise ValueError('Expected a completed implementation review')
    authority = released(checkout, receipt) if gate == 'code' else {}
    fd = os.pidfd_open(receipt['instance']['pid'])
    try:
        _target(receipt, checkout)
        intent = event(run, 'interrupt_intent', settlement=name, settlement_sha256=delivery.digest(settlement),
                       before_sha256=delivery.digest(snapshot), verdict_sha256=delivery.digest(verdict),
                       publication_sha256=delivery.digest(str(verdict) + '.receipt.json'), checkout=str(checkout), **authority)
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        if not select.select([fd], [], [], 10)[0]:
            raise ValueError('Reviewer exit unconfirmed; do not repeat')
    finally:
        os.close(fd)
    return event(run, 'interrupted', intent=intent['time'], session=receipt['session'])


def interrupt(run, manifest, history, checkout, seconds):
    gate = 'code' if manifest.get('scenario') == 'review-loss' else 'architecture'
    limit = 3600 if gate == 'code' else 900
    if (not 1 <= seconds <= limit or not any(e['kind'] == 'started' for e in history)
            or any(e['kind'] in ('interrupt_intent', 'acceptance', 'report', 'intervention_intent') for e in history)):
        raise ValueError(f'Arm once during delivery, with a 1..{limit} second wait')
    project = Path(manifest['project'])
    root = checkout / '.sdlc/orchestrations' / manifest['id']
    if checkout == project or checkout not in live.checkouts(project) or root.resolve(strict=True) != root:
        raise ValueError('Expected registered delivery worktree')
    _, original = settled_pin(root, project)
    name = subprocess.check_output(['bun', '-e', _WATCH], cwd=root, text=True, timeout=seconds,
                                   env={**os.environ, 'VERIFY_REVIEW_GATE': gate}).strip()
    settlement = root / name
    receipt, dispatch, verdict = original_settlement(root, settlement, gate)
    processes.herdr('agent', 'wait', receipt['pane'], '--timeout', '3000')
    path = dispatch.parents[3] / 'round.md'
    with _locked(root), _locked(path.parent):
        return _stop(run, root, settlement, checkout, name, path, project, original, gate)


def verify(run, manifest, ledger, checkout):
    intent, = [e for e in ledger if e['kind'] == 'interrupt_intent']
    stopped, = [e for e in ledger if e['kind'] == 'interrupted']
    accepted = next((i for i, e in enumerate(ledger) if e['kind'] == 'acceptance'), -1)
    if (intent['checkout'] != str(checkout) or stopped['intent'] != intent['time'] or
            not ledger.index(intent) < ledger.index(stopped) < accepted):
        raise ValueError('Missing completed interruption before delivery')
    root, closure = delivery.current(manifest, checkout)
    settlement = root / intent['settlement']
    gate = 'code' if manifest.get('scenario') == 'review-loss' else 'architecture'
    receipt, dispatch, verdict = original_settlement(root, settlement, gate)
    if gate == 'code' and any(intent[k] != v for k, v in released(checkout, receipt).items()):
        raise ValueError('Interrupted execution changed')
    before = run / 'before-interruption.md'
    path = dispatch.parents[3] / 'round.md'
    if str(path) not in delivery.note(root / 'ticket-run.md')['rounds']:
        raise ValueError('Interrupted review is not in the final ticket history')
    old, = [a for a in delivery.note(before)['assignments'] if a['role'] == 'contextual-a']
    seat, = [a for a in delivery.note(path)['assignments'] if a['role'] == 'contextual-a']
    if (intent['settlement_sha256'] != delivery.digest(settlement) or intent['before_sha256'] != delivery.digest(before)
            or intent['publication_sha256'] != delivery.digest(str(verdict) + '.receipt.json')
            or stopped['session'] != receipt['session'] or old['dispatch'] != str(dispatch)
            or old.get('outcome_sha256') and (gate != 'code' or old['outcome_sha256'] != receipt['verdictDigest'])
            or not seat['outcome_sha256'] == delivery.digest(verdict) == intent['verdict_sha256']
            or seat['dispatch'] != old['dispatch'] or closure['mode'] != 'full'
            or not any(e['gate'] == 'code' for e in closure['rounds'])):
        raise ValueError('Did not recover the exact interrupted verdict and advance to implementation')
    return root, closure, path, receipt
