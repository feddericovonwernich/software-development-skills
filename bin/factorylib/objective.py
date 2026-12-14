"""Project delivery objectives from registered dispatches and retained originals."""

import json
from pathlib import Path

from . import retry
from ._layout import layout
from .core import Failure, component, load_note, result
from .handoff import _validate, writer_ledger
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
                for name in ('step', 'steps', 'restart_step', 'model', 'approved_tests'):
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


def check_settlement(opened, fields):
    """Reject an irreversible ledger entry that would strand an accepted attempt."""
    if fields['disposition'] not in ('resolved', 'stalled'):
        return
    brief, _ = load_note(Path(opened['ticket_run']))
    for item in _history(opened, brief):
        if any(item[name] != fields[name] for name in ('prerequisite', 'assignment', 'attempt')):
            continue
        if item['disposition'] == 'PENDING' and item['gate'] in ('code', 'final'):
            raise Failure('objective_pending', 'Reconcile the original before recording its terminal disposition')
        if item['disposition'] == 'NO_PROGRESS' and fields['disposition'] != 'stalled':
            raise Failure('recovery_required', 'NO_PROGRESS must count against the objective stall budget')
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
        repaired = metadata.get('approved_tests') and latest.get('approved_tests') != metadata['approved_tests']
        if repaired or (latest['disposition'] == 'COMPLETE' and latest.get('steps') and latest['step'] != 'integrate'):
            metadata['progress_from'] = latest.get('outcome_sha256')
        if latest['disposition'] in ('NO_PROGRESS', 'IMPEDIMENT', 'PARTIAL'):
            root = Path(opened['delivery_root'])
            state = retry.project(root, latest['prerequisite'])
            if state['unknown'] or (state['exhausted'] and not repaired):
                raise Failure('objective_held', 'Resolve uncertainty or escalate exhausted recovery')
            settlement = next((r for r in state['records'] if
                               (r['assignment'], r['attempt']) == (latest['assignment'], latest['attempt'])
                               and r['disposition'] in ('resolved', 'stalled')), None)
            if not settlement or (latest['disposition'] == 'NO_PROGRESS' and settlement['disposition'] != 'stalled'):
                raise Failure('recovery_required', 'Record the original attempt; NO_PROGRESS requires stalled')
            if latest['disposition'] == 'IMPEDIMENT':
                if (settlement['disposition'] != 'resolved' or not settlement.get('reason')
                        or not settlement.get('expected') or any(h['state'] == 'unknown' for h in holds_at(root))):
                    raise Failure('objective_held', 'Reconcile effects and record the verified repair or authorization and expected result')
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
        step = _next(history, steps, metadata.get('approved_tests'))
        if args.restart_step:
            index = next(i for i, s in enumerate(steps) if s['id'] == args.restart_step)
            if step and index > steps.index(step):
                raise Failure('invalid_steps', 'Cannot skip a pending dependency')
            step = steps[index]
        elif not step:
            step = steps[-1]
        metadata.update(steps=steps, step=step['id'])
        writes = step['writes']
        # A corrected dependency invalidates downstream proof, not necessarily downstream code.
        if not args.restart_step and step == _next(history, steps, metadata.get('approved_tests')):
            prior = None
            for item in history:
                if item.get('approved_tests') != metadata.get('approved_tests') or item['disposition'] != 'COMPLETE':
                    continue
                if item.get('step') == step['id']:
                    prior = item
                elif prior and item.get('step') and item.get('progress', {}).get('changed_paths'):
                    metadata['recheck'] = {'after': item['outcome_sha256'],
                                           'exclude': [e['sha256'] for a in history for e in a.get('evidence', [])]}
    return writes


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
    originals = {(a['assignment'], a['attempt']) for a in attempts
                 if a['disposition'] not in ('PENDING', 'COMPLETE')}
    return all((r['assignment'], r['attempt']) in originals for r in records
               if r['disposition'] in ('stalled', 'upgraded', 'strategy'))


def project(opened, brief):
    root = Path(opened['delivery_root'])
    grouped = {}
    for item in _history(opened, brief):
        grouped.setdefault((item['gate'], item['scope'], item['prerequisite']), []).append(item)
    objectives = []
    for (gate, scope, key), attempts in grouped.items():
        latest = attempts[-1]
        state = retry.project(root, key)
        disposition = latest['disposition']
        category = latest.get('impediment', {}).get('category')
        next_step = _next(attempts, latest['steps'], latest.get('approved_tests')) if 'steps' in latest else None
        can_block = False
        if disposition == 'PENDING' or state['unknown']:
            actions = ['reconcile']
        elif disposition == 'COMPLETE':
            actions = ['continue'] if next_step else ['review']
        elif state['exhausted'] and _demonstrated(state['records'], attempts):
            actions = ['exhausted']
            can_block = True
        elif disposition == 'IMPEDIMENT' and any(
                r['assignment'] == latest['assignment'] and r['attempt'] == latest['attempt']
                and r['disposition'] == 'resolved' for r in state['records']):
            actions = state['actions'] if state['haltEquivalent'] else ['continue']
        elif disposition == 'IMPEDIMENT' and category in ('authorization', 'access', 'conflicting_requirements', 'uncertain_effects'):
            actions = ['ask' if category not in ('unknown', 'uncertain_effects') else 'reconcile']
            can_block = True
        elif disposition == 'IMPEDIMENT':
            actions = ['repair', 'ask']
        elif disposition == 'PARTIAL' and not state['haltEquivalent']:
            actions = ['continue', 'narrow']
        else:
            actions = state['actions']
        objectives.append(dict(gate=gate, scope=scope, prerequisite=key, attempts=attempts,
                               retry=state, actions=actions, nextStep=next_step, canBlock=can_block))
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
