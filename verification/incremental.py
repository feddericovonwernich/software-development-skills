"""VF-058: accepted child implementations followed by fresh whole-parent proof."""
import json
from pathlib import Path

from verification import delivery, gateway, ledger, live
from verification.gateway import FILES, PROTECTED, SCRIPT, portable, replay

VERSION = 'VF-058:1'


def prompt():
    return gateway.prompt() + (
        ' The gateway checkpoint needs at least two dependent implementation milestones with separate '
        'bounded changes and executable demonstrations before demonstrating the whole gateway. Cover '
        'request, decision, acknowledgement, immutability and replay across processes. Keep the original '
        'gateway acceptance criteria and demonstrate the integrated product separately.')


def before_answer(run, manifest, history, text):
    ledger.before_answer(run, manifest, history, text, request=prompt)


def messages(manifest, history, *, session=None):
    """Check actual coordinator inputs as well as verifier receipts. Never retain transcript text."""
    pin = live._pin(history, manifest)
    directory = Path(pin['session_dir'])
    path, = directory.rglob('*.jsonl')
    if path.resolve() != path or session is not None and path != Path(session):
        raise ValueError('Expected original coordinator session')
    inputs = []
    header = False
    with path.open('rb') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row['type'] == 'session':
                if header or row['id'] != pin['session'] or row['cwd'] != manifest['project']:
                    raise ValueError('Coordinator session differs from original launch')
                header = True
            if row['type'] != 'message':
                continue
            msg = row['message']
            if msg['role'] == 'user':
                text = msg['content']
                if isinstance(text, list):
                    part, = text
                    text = part['text']
                inputs.append(ledger.prompt_digest(text))
            yield msg, line
    if not header or inputs != ledger._messages(manifest, history):
        raise ValueError('Coordinator received unrecorded customer input')


def checkpoints(objective):
    """Corroborate the installed projection against original worker records verified by delivery.current."""
    attempts = objective['attempts']
    if (objective['actions'] != ['review'] or objective['nextStep'] or objective['canBlock'] or objective['retry']['held']
            or not attempts or [s['id'] for s in attempts[-1]['steps']] != ['storage', 'gateway', 'integrate']
            or attempts[-1]['step'] != 'integrate' or attempts[-1].get('milestone')
            or attempts[-1]['disposition'] != 'COMPLETE'):
        raise ValueError('Expected a completed gateway objective through parent integration')
    seen = set()
    for attempt in attempts:
        dispatch = delivery.note(attempt['dispatch'])
        if (dispatch['steps'] != attempts[-1]['steps'] or dispatch['prerequisite'] != objective['prerequisite']
                or dispatch['persistence'] is not True or not Path(attempt['dispatch'] + '.launch.json').is_file()
                or any(dispatch.get(k) != attempt.get(k) for k in ('assignment', 'attempt', 'step', 'milestone', 'approved_tests'))):
            raise ValueError('Implementation dispatch differs from pinned objective')
        if attempt['disposition'] == 'INTERRUPTED':
            continue
        if attempt['launch'] != 'accepted' or delivery.digest(dispatch['outcome']) != attempt['outcome_sha256']:
            raise ValueError('Missing accepted original implementation outcome')
        evidence = {e['sha256'] for e in attempt['evidence']}
        if (attempt['disposition'] == 'COMPLETE'
                and not (evidence - seen).intersection(attempt['progress']['execution_proof'])):
            raise ValueError('Missing fresh child, parent or integration proof')
        seen.update(evidence)
        yield attempt, dispatch


def _milestones(objective):
    if any(r['disposition'] == 'reset' for r in objective['retry']['records']):
        raise ValueError('Autonomous implementation cannot include a reset')
    children = []
    plan = parent = None
    for attempt, dispatch in checkpoints(objective):
        if attempt.get('approved_tests') != objective['attempts'][-1].get('approved_tests'):
            continue
        if dispatch.get('restart_step') == 'storage':
            children.clear()
            plan = parent = None
        if attempt['step'] != 'gateway' or attempt['disposition'] != 'COMPLETE':
            continue
        child = attempt.get('milestone')
        if child:
            if not children:
                plan = dispatch['milestones']
            progress = attempt['progress']
            if (plan != dispatch['milestones'] or len(children) >= len(plan) or child != plan[len(children)]
                    or not progress['changed_paths'] or progress.get('error') or progress['outside_scope']
                    or progress['protected_inputs']['changed_paths'] or not progress['protected_inputs']['retained_intact']):
                raise ValueError('Expected ordered, scoped gateway milestone changes')
            children.append(attempt['outcome_sha256'])
        elif children:
            if (len(children) < 2 or len(children) != len(plan) or dispatch.get('milestones') != plan
                    or not parent and dispatch.get('recheck', {}).get('after') != children[-1]):
                raise ValueError('Missing whole gateway recheck after all milestones')
            parent = attempt['outcome_sha256']
    if not parent:
        raise ValueError('Incremental delivery NOT_EXERCISED: missing accepted children and parent')
    return dict(children=children, parent=parent, integration=objective['attempts'][-1]['outcome_sha256'])


def verify(run, manifest, history, checkout):
    current = gateway.objective(run, manifest, history, checkout, prompt, PROTECTED)
    for msg, _ in messages(manifest, history):
        if msg.get('toolName') == 'ask':
            raise ValueError('Autonomous implementation cannot include a native decision')
    return gateway.retain(run, 'incremental', current, _milestones(current))
