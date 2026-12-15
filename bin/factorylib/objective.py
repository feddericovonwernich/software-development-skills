"""Project delivery objectives from registered dispatches and retained originals."""

import json
from pathlib import Path

from . import _progress, retry
from ._layout import layout
from .core import Failure, component, load_note, result
from .handoff import _validate, retained_inputs, writer_ledger
from .hold import holds_at
from .round import locked, validate_history


def _history(opened, brief, *, target=None):
    from .dispatch import launch_status, never_launched
    root = Path(opened['delivery_root'])
    for link in brief['rounds']:
        fields = writer_ledger(link, root, opened['record'])
        key = fields['gate'], fields['scope']
        if target and key != target:
            continue
        for item in fields['assignments']:
            if item['role'] not in ('author', 'fixer'):
                continue
            try:
                state = launch_status(item)
            except Failure as exc:
                if exc.code != 'outcome_missing':
                    raise
                state = 'claimed'
            if state == 'settled' and never_launched(item):
                continue
            attempt = {name: item[name] for name in ('assignment', 'attempt', 'writer', 'prerequisite', 'dispatch')}
            attempt.update(gate=key[0], scope=key[1], disposition='PENDING', launch=state)
            if state in ('settled', 'accepted'):
                dispatch, _ = load_note(Path(item['dispatch']))
                for name in ('step', 'steps', 'restart_step', 'model', 'approved_tests', 'progress_from', 'rejected_by'):
                    if name in dispatch:
                        attempt[name] = dispatch[name]
                if state == 'settled':
                    attempt['disposition'] = 'INTERRUPTED'
                else:
                    outcome, digest = _validate(link, item['assignment'], item['attempt'])
                    attempt.update(disposition=outcome.get('disposition', outcome['status']),
                                   outcome_sha256=digest, evidence=outcome.get('evidence', []))
                    for name in ('impediment', 'progress'):
                        if name in outcome:
                            attempt[name] = outcome[name]
            yield attempt


def _steps(path):
    try:
        steps = json.loads(path.read_text())
    except ValueError as exc:
        raise Failure('invalid_steps', 'Use an ordered JSON list of implementation checkpoints') from exc
    if not isinstance(steps, list) or not 2 <= len(steps) <= 12:
        raise Failure('invalid_steps', 'Define 2–12 ordered checkpoints including integration')
    seen = set()
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {'id', 'writes', 'check'}
                or component(step['id']) in seen or not isinstance(step['check'], str) or not step['check'].strip()
                or not isinstance(step['writes'], list) or not step['writes']
                or any(not isinstance(p, str) or not Path(p).parts or Path(p).is_absolute()
                       or '..' in Path(p).parts or str(Path(p)) != p for p in step['writes'])):
            raise Failure('invalid_steps', 'Each unique checkpoint needs relative writes and a falsifiable check')
        seen.add(step['id'])
    if steps[-1]['id'] != 'integrate':
        raise Failure('invalid_steps', 'Last checkpoint must integrate the original behavior')
    return steps


def _next(history, steps, tests):
    completed = 0
    for item in history:
        if item.get('steps') != steps or item.get('approved_tests') != tests:
            continue
        if item.get('restart_step'):
            completed = next(i for i, step in enumerate(steps) if step['id'] == item['restart_step'])
        if item['disposition'] == 'COMPLETE' and completed < len(steps) and item['step'] == steps[completed]['id']:
            completed += 1
    return steps[completed] if completed < len(steps) else None


def check_settlement(opened, fields, records):
    """Reject an irreversible ledger entry that would strand an accepted attempt."""
    if fields['disposition'] not in ('resolved', 'stalled'):
        return
    brief, _ = load_note(Path(opened['ticket_run']))
    attempts = []
    for item in _history(opened, brief):
        if item['prerequisite'] != fields['prerequisite']:
            continue
        attempts.append(item)
        if any(item[name] != fields[name] for name in ('assignment', 'attempt')):
            continue
        if item['disposition'] == 'PENDING' and item['gate'] in ('code', 'final'):
            raise Failure('objective_pending', 'Reconcile the original before recording its terminal disposition')
        if item['disposition'] == 'NO_PROGRESS' and fields['disposition'] != 'stalled':
            raise Failure('recovery_required', 'NO_PROGRESS must count against the objective stall budget')
        if item['disposition'] == 'COMPLETE' and fields['disposition'] == 'stalled':
            raise Failure('recovery_required', 'A completed checkpoint is not a stall')
        if (item['disposition'] == 'PARTIAL' and fields['disposition'] == 'resolved'
                and _consumed(attempts) and not retry._state(records)['haltEquivalent']):
            raise Failure('recovery_required', 'Record repeated partial work on the same checkpoint as stalled')
        if item['disposition'] == 'IMPEDIMENT':
            if fields['disposition'] != 'resolved' or not fields.get('reason') or not fields.get('expected'):
                raise Failure('recovery_required', 'Record verified repair or authority with --reason and --expected')
            if any(h['state'] == 'unknown' for h in holds_at(Path(opened['delivery_root']))):
                raise Failure('objective_held', 'Reconcile unknown effects before recording recovery')


def prepare(opened, brief, metadata, args):
    implementation = metadata['gate'] in ('code', 'final') and metadata['role'] in ('author', 'fixer')
    if not implementation:
        if args.steps or args.write_scope or args.restart_step:
            raise Failure('invalid_steps', 'Only implementation dispatches can specify product writes')
        return []
    history = [item for item in _history(opened, brief, target=(metadata['gate'], metadata['scope']))
               if item['launch'] not in ('not_started', 'unclaimed')]
    if any(item['disposition'] == 'PENDING' for item in history):
        raise Failure('objective_pending', 'Reconcile the existing producer before assigning more work')
    writes = args.write_scope
    if history:
        latest = history[-1]
        if latest['disposition'] != 'COMPLETE' or latest.get('steps'):
            if latest['prerequisite'] != args.prerequisite:
                raise Failure('objective_changed', 'Keep the original prerequisite across recovery')
        root = Path(opened['delivery_root'])
        attempts = [a for a in history if a['prerequisite'] == args.prerequisite]
        if attempts:
            state = retry.project(root, args.prerequisite)
            decision = _decision(attempts, state, opened, brief)
            repaired = (latest.get('outcome_sha256') and metadata.get('approved_tests')
                        and latest.get('approved_tests') != metadata['approved_tests'])
            if decision['actions'] == ['reconcile']:
                raise Failure('objective_held', 'Reconcile the objective before dispatch')
            if decision['actions'] == ['settle'] or (latest['disposition'] == 'IMPEDIMENT' and not _settlement(state, latest)):
                raise Failure('recovery_required', 'Settle the accepted original before recovery')
            if decision['canBlock'] and not repaired:
                raise Failure('objective_held', 'Escalate exhausted recovery')
            if decision.get('rejected_by') and not repaired:
                if not args.restart_step or args.role != 'fixer':
                    raise Failure('invalid_steps', 'Reopen the rejected checkpoint with a scoped fixer')
                metadata['rejected_by'] = decision['rejected_by']
            if repaired or decision.get('progress_from'):
                metadata['progress_from'] = latest['outcome_sha256']
            elif (state['pending'] or {}).get('verified_progress'):
                raise Failure('objective_held', 'Reconcile the interrupted progress reservation before retrying')
            if (args.restart_step and state['haltEquivalent'] and not metadata.get('rejected_by')
                    and not state['pending'] and any(
                        a.get('restart_step') == args.restart_step and a.get('approved_tests') == metadata.get('approved_tests')
                        for a in attempts)):
                raise Failure('invalid_steps', 'Dependency restart already used; continue the current checkpoint')
    steps = next((item['steps'] for item in history if 'steps' in item), None)
    if args.steps:
        if steps:
            raise Failure('invalid_steps', 'Continue the registered checkpoints; do not replace the plan')
        steps = _steps(args.steps)
    if args.restart_step:
        if (not steps or args.steps or args.role != 'fixer' or not any(
                item.get('step') == args.restart_step and item['disposition'] == 'COMPLETE'
                and item.get('approved_tests') == metadata.get('approved_tests') for item in history)):
            raise Failure('invalid_steps', 'Only a fixer may reopen a completed step on the same approved inputs')
        metadata['restart_step'] = args.restart_step
    if steps:
        if writes:
            raise Failure('invalid_steps', 'The checkpoint determines the write scope')
        pending_step = _next(history, steps, metadata.get('approved_tests'))
        step = pending_step
        if args.restart_step:
            index = next(i for i, s in enumerate(steps) if s['id'] == args.restart_step)
            if step and index > steps.index(step):
                raise Failure('invalid_steps', 'Cannot skip a pending dependency')
            step = steps[index]
        elif not step:
            step = steps[-1]
        metadata.update(steps=steps, step=step['id'])
        writes = step['writes']
        # A repair invalidates downstream proof, not necessarily downstream code.
        if args.restart_step or pending_step:
            _repair_proof(history, metadata, Path(args.root))
    return writes


def _repair_proof(history, metadata, tree):
    tests = metadata.get('approved_tests')
    prior = [a for a in history if a.get('approved_tests') == tests and 'step' in a]
    restart = next((i for i in reversed(range(len(prior))) if prior[i].get('restart_step')), None)
    if not metadata.get('restart_step') and restart is None:
        return
    metadata['fresh_after_repair'] = sorted({e['sha256'] for a in history for e in a.get('evidence', [])})
    if metadata.get('restart_step') or metadata['step'] == prior[restart]['step']:
        return
    repaired = next((a for a in prior[restart:] if a['step'] == prior[restart]['step']
                     and a['disposition'] == 'COMPLETE'), None)
    # A successful evidence-only recheck does not replace the product fingerprint.
    previous = next((a for a in reversed(prior[:restart]) if a['step'] == metadata['step']
                     and a.get('progress', {}).get('changed_paths')), None)
    if (repaired and previous and previous['disposition'] in ('COMPLETE', 'PARTIAL')
            and _evidenced(previous) and all(_progress._file(tree, name)[0] == expected
                for name, expected in previous['progress']['changed_paths'].items())):
        metadata['recheck'] = {'after': repaired['outcome_sha256']}


def require_integration(history, inputs):
    if not history:
        return
    latest = history[-1]
    if latest['disposition'] != 'COMPLETE':
        raise Failure('unaccepted_handoff', 'The latest implementation has not completed')
    if 'steps' in latest:
        if _next(history, latest['steps'], latest.get('approved_tests')) or latest['step'] != 'integrate':
            raise Failure('integration_required', 'Complete every checkpoint and the integrated behavior before review')
        evidence = {entry['sha256'] for entry in latest['evidence']}
        prior = {e['sha256'] for item in history[:-1] for e in item.get('evidence', [])}
        if not (evidence - prior).intersection(e['sha256'] for e in inputs['evidence']):
            raise Failure('integration_required', 'Bind fresh integrated evidence, not a checkpoint result')


def _demonstrated(records, attempts):
    originals = {(a['assignment'], a['attempt']): a for a in attempts if a['disposition'] != 'PENDING'}
    prepared = {(r['assignment'], r['attempt']): r['dispatch'] for r in records if r['disposition'] == 'prepared'}
    for record in records:
        kind = record['disposition']
        if kind in ('stalled', 'upgraded', 'strategy'):
            key = record['assignment'], record['attempt']
            original = originals.get(key)
            if not original or (kind == 'stalled' and original['disposition'] == 'COMPLETE'):
                return False
            if kind != 'stalled' and prepared.get(key) != original['dispatch']:
                return False
    return True


def _settlement(state, latest):
    for r in reversed(state['records']):
        if (r['assignment'], r['attempt']) != (latest['assignment'], latest['attempt']):
            continue
        if latest['disposition'] == 'IMPEDIMENT':
            return r if r['disposition'] == 'resolved' and r.get('reason') and r.get('expected') else None
        if latest['disposition'] == 'NO_PROGRESS':
            return r if r['disposition'] == 'stalled' else None
        return r if r['disposition'] in ('resolved', 'stalled') else None


def _consumed(attempts):
    # Changing roles or reopening a dependency cannot mint another allowance.
    latest = attempts[-1]
    consumed = {a.get('progress_from') for a in attempts}
    return any(a.get('step') == latest.get('step') and a['disposition'] == 'PARTIAL'
               and a['outcome_sha256'] in consumed for a in attempts[:-1])


def _evidenced(item):
    progress = item.get('progress')
    return (item.get('evidence') and progress and progress['changed_paths']
            and not _progress._incomplete(progress))


def _current_partial(item, tree):
    if not item.get('step') or not _evidenced(item):
        return False
    dispatch, _ = load_note(Path(item['dispatch']))
    progress = item['progress']
    current = _progress.observe(tree, dispatch, item['evidence'], progress['publication_inputs'])
    return not _progress._incomplete(current) and current['changed_paths'] == progress['changed_paths']


def check_launch(opened, brief, fields):
    if any(h['state'] == 'unknown' for h in holds_at(Path(opened['delivery_root']))):
        raise Failure('objective_held', 'Reconcile unknown effects before launch')
    if not fields.get('progress_from'):
        return
    target = fields['gate'], fields['scope']
    previous = None
    for item in _history(opened, brief, target=target):
        if item['dispatch'] == fields['dispatch']:
            continue
        if item['launch'] not in ('not_started', 'unclaimed'):
            previous = item
    if not previous or previous.get('outcome_sha256') != fields['progress_from']:
        raise Failure('dispatch_stale', 'Continuation no longer follows the accepted original')
    if fields.get('rejected_by') and fields['rejected_by'] not in _rejections(opened, brief, previous):
        raise Failure('dispatch_stale', 'The review no longer requires this correction')
    if (previous['disposition'] == 'PARTIAL' and previous.get('approved_tests') == fields.get('approved_tests')
            and not _current_partial(previous, Path(opened['worktree']))):
        raise Failure('dispatch_stale', 'Partial progress changed before launch')


def _rejections(opened, brief, latest):
    """Only the current review of this exact integrated original can fund a repair."""
    from .review import _latest
    root = Path(opened['delivery_root'])
    for link in reversed(brief['rounds']):
        fields = writer_ledger(link, root, opened['record'])
        if (fields['gate'], fields['scope']) != (latest['gate'], latest['scope']):
            continue
        if 'manifest' not in fields:
            if any(a['dispatch'] == latest['dispatch'] for a in fields['assignments']):
                break
            continue
        inputs = retained_inputs(fields, root)['inputs']
        if any(p['sha256'] == latest['outcome_sha256'] for p in inputs.get('producers', [])):
            for seat in _latest(fields['assignments']).values():
                if seat.get('outcome_sha256'):
                    verdict, digest = _validate(link, seat['assignment'], seat['attempt'])
                    if verdict['verdict'] == 'REQUEST_CHANGES':
                        yield digest
        break


def _decision(attempts, state, opened, brief):
    latest = attempts[-1]
    disposition = latest['disposition']
    next_step = _next(attempts, latest['steps'], latest.get('approved_tests')) if 'steps' in latest else None
    decision = dict(nextStep=next_step, canBlock=False)
    settlement = _settlement(state, latest)
    pending = state['pending']
    if (disposition == 'PENDING' or state['unknown']
            or any(h['state'] == 'unknown' for h in holds_at(Path(opened['delivery_root'])))):
        actions = ['reconcile']
    elif disposition == 'IMPEDIMENT' and not settlement:
        if latest['impediment']['category'] in _progress._SAFE_STOPS:
            actions = ['reconcile' if latest['impediment']['category'] == 'uncertain_effects' else 'ask']
            decision['canBlock'] = True
        else:
            actions = ['repair', 'ask']
    elif ((disposition in ('PARTIAL', 'NO_PROGRESS') and not settlement)
          or pending and (pending['assignment'], pending['attempt']) == (latest['assignment'], latest['attempt'])):
        actions = ['settle']
    elif disposition == 'COMPLETE':
        actions = ['review']
        if next_step:
            actions = ['continue']
            decision['progress_from'] = latest['outcome_sha256']
        elif latest.get('step') == 'integrate' and state['haltEquivalent']:
            rejection = next(_rejections(opened, brief, latest), None)
            if rejection:
                # One review correction, independent of any pre-review partial repair.
                used = any(a.get('rejected_by') and a.get('approved_tests') == latest.get('approved_tests')
                           for a in attempts)
                if not used:
                    actions = ['repair']
                    decision.update(rejected_by=rejection, restartSteps=[s['id'] for s in latest['steps']],
                                    progress_from=latest['outcome_sha256'])
                elif state['exhausted']:
                    decision['canBlock'] = _demonstrated(state['records'], attempts)
                    actions = ['exhausted'] if decision['canBlock'] else ['reconcile']
                else:
                    actions = state['actions']
    elif (disposition == 'PARTIAL' and settlement['disposition'] == 'resolved'
          and not _consumed(attempts) and _current_partial(latest, Path(opened['worktree']))):
        actions = ['continue']
        if latest['step'] != latest['steps'][0]['id']:
            actions.append('repair')
        decision['progress_from'] = latest['outcome_sha256']
    elif state['exhausted']:
        decision['canBlock'] = _demonstrated(state['records'], attempts)
        actions = ['exhausted'] if decision['canBlock'] else ['reconcile']
    elif disposition == 'IMPEDIMENT' and not state['haltEquivalent']:
        actions = ['continue']
    else:
        actions = state['actions']
    if (not actions or ('exhausted' in actions) != (actions == ['exhausted'] and decision['canBlock'])
            or decision['canBlock'] and 'continue' in actions
            or state['exhausted'] and 'continue' in actions and not decision.get('progress_from')):
        raise Failure('objective_inconsistent', 'Recovery must allow a verified next action or a supported escalation')
    return dict(decision, actions=actions)


def project(opened, brief):
    root = Path(opened['delivery_root'])
    grouped = {}
    for item in _history(opened, brief):
        grouped.setdefault((item['gate'], item['scope'], item['prerequisite']), []).append(item)
    objectives = []
    for (gate, scope, key), attempts in grouped.items():
        state = retry.project(root, key)
        objectives.append(dict(gate=gate, scope=scope, prerequisite=key, attempts=attempts,
                               retry=state, **_decision(attempts, state, opened, brief)))
    return objectives


def require_blockable(opened, brief, decision=None):
    objectives = project(opened, brief)
    if any(h['state'] == 'unknown' for h in holds_at(Path(opened['delivery_root']))):
        return
    if any(o['canBlock'] for o in objectives):
        if not isinstance(decision, str) or not decision.strip():
            raise Failure('decision_required', 'Name the missing decision or condition for safe resumption with --decision')
        return
    if any(o['actions'] != ['review'] for o in objectives):
        raise Failure('recovery_required', 'Worker stop is not ticket blockage; inspect objective actions and pursue safe recovery')


def inspect(args):
    opened = layout('open', args.record, '--worktree', args.root)
    with locked(Path(opened['delivery_root'])):
        brief, _ = load_note(Path(opened['ticket_run']))
        validate_history(brief)
        objectives = project(opened, brief)
        if args.prerequisite:
            objectives = [o for o in objectives if o['prerequisite'] == component(args.prerequisite)]
        return result({'objectives': objectives}, judgment_required=(
            'Verify actual progress, diagnose impediments, choose a safe distinct strategy or ask for a decision.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('inspect')
    action.add_argument('record', type=Path)
    action.add_argument('prerequisite', nargs='?')
    action.set_defaults(handler=inspect)
