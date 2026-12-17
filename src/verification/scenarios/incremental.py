"""VF-058: accepted child implementations followed by fresh whole-parent proof."""
import json
from pathlib import Path

from verification import delivery, harness, live, qualify
from verification.scenarios import gateway, ledger
from verification.scenarios.gateway import FILES, PROTECTED, SCRIPT, portable, replay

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
    pin = live.recorded_launch(history, manifest)
    if live.pinned_harness(pin) == harness.CLAUDE:
        yield from _claude_messages(manifest, history, pin, session)
        return
    directory = Path(pin['session_dir'])
    # OMP writes the transcript at the root and sidecars such as <stem>/changes.jsonl below it.
    path, = directory.glob('*.jsonl')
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
                # Herdr's pasted prompt can retain one trailing space in the OMP transcript.
                inputs.append(ledger.prompt_digest(text.removesuffix(' ')))
            yield msg, line
    if not header or inputs != qualify.customer_messages(manifest, history):
        raise ValueError('Coordinator received unrecorded customer input')


def _claude_messages(manifest, history, pin, session):
    """A Claude Code coordinator's transcript entries, from the transcript its launch named (ADR-032)."""
    path = Path(pin['transcript'])
    if path.resolve() != path or not path.is_file() or session is not None and path != Path(session):
        raise ValueError('Expected original coordinator session')
    inputs = []
    for entry, line, text in harness.inputs(path, pin['session'], manifest['project']):
        if text is not None:
            inputs.append(ledger.prompt_digest(text.removesuffix(' ')))
        yield entry.get('message') or {}, line
    if inputs != qualify.customer_messages(manifest, history):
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
    return _milestone_history(checkpoints(objective))


def _survives(dispatch, paths, products):
    """Shared files can be extended by later children. Compare the latest accepted bytes to the recheck baseline."""
    baseline = dispatch['progress_baseline']
    for name in paths:
        expected = products[name]
        if name in baseline['dirty']:
            if baseline['dirty'][name] != expected:
                return False
        else:
            pin = json.loads(Path(dispatch['record']).read_bytes())
            checkout = Path(pin['delivery_root']).parents[2]
            entry = dict(mode=expected['mode'], artifact=name) if expected else None
            qualify.check_snapshot(checkout, baseline['head'], {name: entry},
                                   {name: expected['sha256']} if expected else {})
    return True


def _milestone_history(entries):
    # Invalidation resets the proof sequence, never the original scoped change history.
    sources, paths, products = {}, {}, {}
    children = []
    tests = plan = parent = storage = integration = None
    restarted = False
    for attempt, dispatch in entries:
        if dispatch.get('approved_tests') != tests or dispatch.get('restart_step') == 'storage':
            tests = dispatch.get('approved_tests')
            children.clear()
            parent = storage = integration = None
            restarted = dispatch.get('restart_step') == 'storage'
        step = attempt['step']
        complete = attempt['disposition'] == 'COMPLETE'
        if attempt['disposition'] in ('COMPLETE', 'PARTIAL'):
            products.update(attempt['progress']['changed_paths'])
        if step == 'storage':
            if complete and not attempt.get('milestone'):
                storage = attempt['outcome_sha256']
            continue
        if not storage:
            raise ValueError('Expected completed storage before gateway milestones')
        if step == 'integrate':
            if complete and not attempt.get('milestone'):
                integration = attempt['outcome_sha256'] if parent else None
            continue
        if not complete and attempt['disposition'] != 'PARTIAL':
            continue
        child = attempt.get('milestone')
        progress = attempt['progress']
        changed = progress['changed_paths']
        if (progress.get('error') or progress['outside_scope'] or progress['protected_inputs']['changed_paths']
                or not progress['protected_inputs']['retained_intact']):
            raise ValueError('Expected clean scoped gateway progress')
        if child:
            if plan is None:
                plan = dispatch['milestones']
            if plan != dispatch['milestones'] or len(children) >= len(plan) or child != plan[len(children)]:
                raise ValueError('Expected ordered, scoped gateway milestone changes')
            key = child['id']
            if changed:
                sources[key] = attempt['outcome_sha256']
                paths.setdefault(key, set()).update(changed)
            elif complete and (key not in sources or dispatch.get('recheck', {}).get('after') != (storage if restarted else sources[key])
                               or not _survives(dispatch, paths[key], products)):
                raise ValueError('Missing surviving scoped change or explicit milestone recheck')
            if complete:
                children.append(attempt['outcome_sha256'])
        elif complete and children:
            if (len(children) < 2 or len(children) != len(plan) or dispatch.get('milestones') != plan
                    or not parent and dispatch.get('recheck', {}).get('after') != children[-1]):
                raise ValueError('Missing whole gateway recheck after all milestones')
            parent = attempt['outcome_sha256']
            integration = None
    if not parent or not integration:
        raise ValueError('Incremental delivery NOT_EXERCISED: missing accepted children, parent or integration')
    return dict(children=children, parent=parent, integration=integration)


def verify(run, manifest, history, checkout):
    current = gateway.objective(run, manifest, history, checkout, prompt, PROTECTED)
    for msg, _ in messages(manifest, history):
        if msg.get('toolName') == 'ask':
            raise ValueError('Autonomous implementation cannot include a native decision')
    return gateway.retain(run, 'incremental', current, _milestones(current))
