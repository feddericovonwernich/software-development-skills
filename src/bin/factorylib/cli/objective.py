"""Project delivery objectives from registered dispatches and retained originals."""

from pathlib import Path

from ..delivery.assignment import SAFE_STOPS, incomplete, read_dispatch
from ..delivery.gate import latest_seats
from ..delivery.ticket import closed, effects_unknown, read_brief
from . import _progress, retry
from .._layout import layout
from ..core import Failure, component, parse_input, result
from .git import in_scope
from .handoff import _validate, retained_inputs, writer_ledger
from .hold import holds_at
from .round import locked, validate_history


def _history(opened, brief, *, target=None, include_plans=False):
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
                if not include_plans:
                    continue
                state = 'never_launched'
            attempt = {name: item[name] for name in ('assignment', 'attempt', 'writer', 'prerequisite', 'dispatch')}
            attempt.update(gate=key[0], scope=key[1], disposition='PENDING', launch=state)
            if state in ('settled', 'accepted') or include_plans:
                if state in ('unclaimed', 'not_started', 'claimed'):
                    layout('verify', root, item['dispatch'], item['sha256'])
                dispatch, _ = read_dispatch(Path(item['dispatch']))
                for name in ('step', 'steps', 'milestone', 'milestones', 'restart_step', 'model',
                             'approved_tests', 'progress_from', 'rejected_by'):
                    if name in dispatch:
                        attempt[name] = dispatch[name]
            if state == 'settled':
                from .continuity import premature_exit
                attempt['disposition'] = 'NO_PROGRESS' if premature_exit(item) else 'INTERRUPTED'
            elif state == 'accepted':
                outcome, digest = _validate(link, item['assignment'], item['attempt'])
                attempt.update(disposition=outcome.get('disposition', outcome['status']),
                               outcome_sha256=digest, evidence=outcome.get('evidence', []))
                for name in ('impediment', 'progress'):
                    if name in outcome:
                        attempt[name] = outcome[name]
            yield attempt


def _steps(path, *, parent=None, reserved=()):
    try:
        steps = parse_input(path.read_text())
    except ValueError as exc:
        raise Failure('invalid_steps', 'Use an ordered JSON list of implementation checkpoints') from exc
    limit = 6 if parent else 12
    if not isinstance(steps, list) or not 2 <= len(steps) <= limit:
        raise Failure('invalid_steps', f'Define 2–{limit} ordered obligations')
    seen = set(reserved)
    obligations = set()
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {'id', 'writes', 'check'}
                or component(step['id']) in seen or not isinstance(step['check'], str) or not step['check'].strip()
                or not isinstance(step['writes'], list) or not step['writes']
                or any(not isinstance(p, str) or not Path(p).parts or Path(p).is_absolute()
                       or '..' in Path(p).parts or str(Path(p)) != p or not _progress._product(p)
                       or '\0' in p for p in step['writes'])):
            raise Failure('invalid_steps', 'Each unique checkpoint needs relative writes and a falsifiable check')
        if parent:
            obligation = frozenset(step['writes']), ' '.join(step['check'].split())
            if obligation in obligations or not all(in_scope(p, parent['writes']) for p in step['writes']):
                raise Failure('invalid_steps', 'Milestones need distinct checks within the parent write scope')
            obligations.add(obligation)
        seen.add(step['id'])
    if not parent and steps[-1]['id'] != 'integrate':
        raise Failure('invalid_steps', 'Last checkpoint must integrate the original behavior')
    return steps


def _next(history, steps, tests):
    completed = 0
    for item in history:
        if item.get('steps') != steps or item.get('approved_tests') != tests:
            continue
        if item.get('restart_step'):
            completed = next(i for i, step in enumerate(steps) if step['id'] == item['restart_step'])
        if (item['disposition'] == 'COMPLETE' and not item.get('milestone')
                and completed < len(steps) and item['step'] == steps[completed]['id']):
            completed += 1
    return steps[completed] if completed < len(steps) else None


def _children(history, step, milestones, tests):
    """Only an accepted child advances the ordered prefix. A dependency repair invalidates it."""
    completed = 0
    last = None
    for item in history:
        if item.get('approved_tests') != tests:
            continue
        if item.get('restart_step'):
            # Reopening this completed parent corrects its own contract, not an individual child.
            completed = len(milestones) if item['restart_step'] == step and 'milestones' in item else 0
            last = None
        if (item.get('step') == step and item['disposition'] == 'COMPLETE'
                and completed < len(milestones) and item.get('milestone') == milestones[completed]):
            completed += 1
            last = item
    return (milestones[completed] if completed < len(milestones) else None), last


def _survives(history, tree, steps, paths):
    # Scope eligibility to the unit, but any later checkpoint may have extended a shared file.
    if not paths:
        return False
    for item in reversed(history):
        if (item.get('steps') != steps or item['disposition'] not in ('COMPLETE', 'PARTIAL')
                or not _evidenced(item)):
            continue
        changes = item['progress']['changed_paths']
        for name in paths.intersection(changes):
            if _progress._file(tree, name)[0] != changes[name]:
                return False
            paths.remove(name)
        if not paths:
            return True
    return False


def check_settlement(opened, fields, records):
    """Reject an irreversible ledger entry that would strand an accepted attempt."""
    if fields['disposition'] not in ('resolved', 'stalled'):
        return
    brief, _ = read_brief(Path(opened['ticket_run']))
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
        if args.steps or args.milestones or args.write_scope or args.restart_step:
            raise Failure('invalid_steps', 'Only implementation dispatches can specify product writes')
        return []
    registered = list(_history(opened, brief, target=(metadata['gate'], metadata['scope']), include_plans=True))
    history = [item for item in registered if item['launch'] not in ('not_started', 'unclaimed', 'never_launched')]
    if (any(item['disposition'] == 'PENDING' for item in history)
            or any(a['launch'] in ('not_started', 'unclaimed') and ('steps' in a or args.steps) for a in registered)):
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
    plan = next((item for item in registered if 'steps' in item), None)
    if plan and plan['prerequisite'] != args.prerequisite:
        raise Failure('objective_changed', 'Continue the original checkpoint objective')
    steps = plan['steps'] if plan else None
    if args.steps:
        if steps:
            raise Failure('invalid_steps', 'Continue the registered checkpoints; do not replace the plan')
        steps = _steps(args.steps)
    if args.milestones and (not steps or args.restart_step):
        raise Failure('invalid_steps', 'Only decompose the current unfinished checkpoint')
    if args.restart_step:
        if not steps or args.steps or args.role != 'fixer':
            raise Failure('invalid_steps', 'Only a fixer may reopen a completed step on the same approved inputs')
        metadata['restart_step'] = args.restart_step
    if steps:
        if writes:
            raise Failure('invalid_steps', 'The checkpoint determines the write scope')
        pending_step = _next(history, steps, metadata.get('approved_tests'))
        step = pending_step
        if args.restart_step:
            index = next((i for i, s in enumerate(steps) if s['id'] == args.restart_step), None)
            if index is None or (pending_step and index >= steps.index(pending_step)):
                raise Failure('invalid_steps', 'Only reopen checkpoints in the currently verified prefix')
            step = steps[index]
        elif not step:
            step = steps[-1]
        metadata.update(steps=steps, step=step['id'], persistence=True,
                        fresh_after_repair=sorted({e['sha256'] for a in history for e in a.get('evidence', [])}))
        prior = {}
        for a in history:
            for name, hashes in a.get('progress', {}).get('fingerprints', {}).items():
                prior.setdefault(name, set()).update(hashes.values())
        if prior:
            metadata['milestone_exclude'] = {name: sorted(values, key=str) for name, values in prior.items()}
        plans = {a['step']: a['milestones'] for a in registered if 'milestones' in a}
        milestones = plans.get(step['id'])
        if args.milestones:
            if milestones or not pending_step:
                raise Failure('invalid_steps', 'Do not replace or nest a checkpoint decomposition')
            reserved = {s['id'] for s in steps}
            reserved.update(m['id'] for children in plans.values() for m in children)
            milestones = _steps(args.milestones, parent=step, reserved=reserved)
        if milestones:
            metadata['milestones'] = milestones
            if pending_step and not args.restart_step:
                tests = metadata.get('approved_tests')
                child, _ = _children(history, step['id'], milestones, tests)
                if child:
                    metadata['milestone'] = child
        writes = metadata.get('milestone', step)['writes']
        if pending_step and not args.restart_step:
            after = _recheck_after(history, metadata, Path(args.root))
            if after:
                metadata['recheck'] = {'after': after}
    return writes


def _recheck_after(history, metadata, tree):
    """Reuse surviving product bytes, never the earlier proof or completed position."""
    tests, step = metadata.get('approved_tests'), metadata['step']
    if metadata.get('milestones') and not metadata.get('milestone'):
        child, last = _children(history, step, metadata['milestones'], tests)
        if child:
            return
        if last:
            return last['outcome_sha256'] if _current_children(history, metadata, tree) else None

    # An explicit restart must actually correct its own contract. A later partial
    # can supply that change, even if intervening attempts produced no progress.
    dependency = repaired = None
    paths = set()
    source = None
    for item in history:
        same_tests = item.get('approved_tests') == tests
        if same_tests and item.get('restart_step'):
            if item['restart_step'] == step:
                source = None
                paths.clear()
            repaired = None
            dependency = item['restart_step']
        if (dependency and same_tests and item.get('step') == dependency and dependency != step
                and item['disposition'] == 'COMPLETE' and not item.get('milestone')):
            repaired = item['outcome_sha256']
        if (item.get('steps') == metadata['steps'] and item.get('step') == step
                and item.get('milestone') == metadata.get('milestone')
                and item['disposition'] in ('COMPLETE', 'PARTIAL') and _evidenced(item)):
            source = item
            paths.update(item['progress']['changed_paths'])
    if not source:
        return
    if not repaired and source.get('approved_tests') == tests:
        if source['disposition'] != 'PARTIAL' or not _current_partial(source, tree):
            return
    if _survives(history, tree, metadata['steps'], paths):
        return repaired or source['outcome_sha256']


def require_integration(history, inputs):
    if not history:
        return
    latest = history[-1]
    if latest['disposition'] != 'COMPLETE':
        raise Failure('unaccepted_handoff', 'The latest implementation has not completed')
    if 'steps' in latest:
        if (latest.get('milestone') or latest['step'] != 'integrate'
                or _next(history, latest['steps'], latest.get('approved_tests'))):
            raise Failure('integration_required', 'Complete every checkpoint and the integrated behavior before review')
        proof = latest.get('progress', {}).get('execution_proof')
        evidence = set(proof) if proof is not None else {entry['sha256'] for entry in latest['evidence']}
        prior = {e['sha256'] for item in history[:-1] for e in item.get('evidence', [])}
        if not (evidence - prior).intersection(e['sha256'] for e in inputs['evidence']):
            raise Failure('integration_required', 'Bind fresh integrated evidence, not a checkpoint result')


def _demonstrated(records, attempts):
    start = next((i + 1 for i in reversed(range(len(records))) if records[i]['disposition'] == 'reset'), 0)
    if start:
        records = records[start:]
    originals = {(a['assignment'], a['attempt']): a for a in attempts if a['disposition'] != 'PENDING'}
    prepared = {(r['assignment'], r['attempt']): r['dispatch'] for r in records if r['disposition'] == 'prepared'}
    for record in records:
        kind = record['disposition']
        if kind in ('stalled', 'upgraded', 'retained', 'strategy'):
            key = record['assignment'], record['attempt']
            original = originals.get(key)
            if not original or (kind == 'stalled' and original['disposition'] == 'COMPLETE'):
                return False
            if kind != 'stalled' and prepared.get(key) != original['dispatch']:
                return False
    return True


def _settlement(state, latest):
    for r in reversed(state['records']):
        if r['disposition'] == 'reset' or (r['assignment'], r['attempt']) != (latest['assignment'], latest['attempt']):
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
            and not incomplete(progress))


def _current_partial(item, tree):
    if not item.get('step') or not _evidenced(item):
        return False
    dispatch, _ = read_dispatch(Path(item['dispatch']))
    progress = item['progress']
    current = _progress.observe(tree, dispatch, item['evidence'], progress['publication_inputs'])
    return not incomplete(current) and current['changed_paths'] == progress['changed_paths']


def _current_children(attempts, latest, tree):
    step, milestones = latest['step'], latest['milestones']
    child, _ = _children(attempts, step, milestones, latest.get('approved_tests'))
    # A pending sibling may still need repairs. Only bind paths credited to the
    # verified prefix, including the original product behind evidence-only rechecks.
    verified = milestones[:milestones.index(child)] if child else milestones
    paths = {name for a in attempts if a.get('steps') == latest['steps'] and a.get('step') == step
             and (a.get('milestone') in verified or not child and not a.get('milestone'))
             and a['disposition'] in ('COMPLETE', 'PARTIAL') and _evidenced(a)
             for name in a['progress']['changed_paths']}
    return _survives(attempts, tree, latest['steps'], paths)


def check_launch(opened, brief, fields):
    if any(h['state'] == 'unknown' for h in holds_at(Path(opened['delivery_root']))):
        raise Failure('objective_held', 'Reconcile unknown effects before launch')
    if not fields.get('progress_from') and not fields.get('recheck'):
        return
    target = fields['gate'], fields['scope']
    attempts = [a for a in _history(opened, brief, target=target)
                if a['dispatch'] != fields['dispatch'] and a['launch'] not in ('not_started', 'unclaimed')]
    if (fields.get('recheck') and fields.get('persistence')
            and _recheck_after(attempts, fields, Path(opened['worktree'])) != fields['recheck']['after']):
        raise Failure('dispatch_stale', 'The product backing this recheck changed before launch')
    if not fields.get('progress_from'):
        return
    if not attempts or attempts[-1].get('outcome_sha256') != fields['progress_from']:
        raise Failure('dispatch_stale', 'Continuation no longer follows the accepted original')
    previous = attempts[-1]
    if (previous.get('milestones') and previous['disposition'] == 'COMPLETE'
            and previous.get('approved_tests') == fields.get('approved_tests')
            and not _current_children(attempts, previous, Path(opened['worktree']))):
        raise Failure('dispatch_stale', 'Milestone progress changed before launch')
    if fields.get('rejected_by') and fields['rejected_by'] not in _rejections(opened, brief, previous):
        raise Failure('dispatch_stale', 'The review no longer requires this correction')
    if (previous['disposition'] == 'PARTIAL' and previous.get('approved_tests') == fields.get('approved_tests')
            and not _current_partial(previous, Path(opened['worktree']))):
        raise Failure('dispatch_stale', 'Partial progress changed before launch')


def _rejections(opened, brief, latest):
    """Only the current review of this exact integrated original can fund a repair."""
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
            for seat in latest_seats(fields['assignments']).values():
                if seat.get('outcome_sha256'):
                    verdict, digest = _validate(link, seat['assignment'], seat['attempt'])
                    if verdict['verdict'] == 'REQUEST_CHANGES':
                        yield digest
        break


def _decision(attempts, state, opened, brief):
    latest = attempts[-1]
    disposition = latest['disposition']
    next_step = _next(attempts, latest['steps'], latest.get('approved_tests')) if 'steps' in latest else None
    decision = dict(nextStep=next_step, canBlock=False,
                    verifiedMilestones=len({a['milestone']['id'] for a in attempts
                                            if a.get('milestone') and a['disposition'] == 'COMPLETE'}))
    if next_step:
        milestones = next((a['milestones'] for a in attempts if a.get('step') == next_step['id']
                           and 'milestones' in a), None)
        decision['canDecompose'] = not milestones
        if milestones:
            decision['nextMilestone'], _ = _children(attempts, next_step['id'], milestones, latest.get('approved_tests'))
    reset = next((r for r in reversed(state['records']) if r['disposition'] == 'reset'), None)
    resumed = reset and (reset['assignment'], reset['attempt']) == (latest['assignment'], latest['attempt'])
    settlement = _settlement(state, latest)
    pending = state['pending']
    if disposition == 'PENDING' or state['unknown']:
        actions = ['reconcile']
    elif effects_unknown(holds_at(Path(opened['delivery_root']))):
        # ADR-005: reconcile the unknown effect first; meanwhile the ticket may stop, as for uncertain_effects.
        actions = ['reconcile']
        decision['canBlock'] = True
    elif disposition == 'IMPEDIMENT' and not settlement:
        if latest['impediment']['category'] in SAFE_STOPS:
            actions = ['reconcile' if latest['impediment']['category'] == 'uncertain_effects' else 'ask']
            decision['canBlock'] = True
        else:
            actions = ['repair', 'ask']
    elif ((disposition in ('PARTIAL', 'NO_PROGRESS') and not settlement)
          or pending and (pending['assignment'], pending['attempt']) == (latest['assignment'], latest['attempt'])):
        actions = ['settle']
    elif (disposition == 'COMPLETE' and
          (not next_step or not latest.get('milestones') or _current_children(attempts, latest, Path(opened['worktree'])))):
        actions = ['review']
        if next_step:
            actions = ['continue']
            decision['progress_from'] = latest['outcome_sha256']
        elif latest.get('step') == 'integrate' and (state['haltEquivalent'] or resumed):
            rejection = next(_rejections(opened, brief, latest), None)
            if rejection:
                # A new authorized round can correct a rejected integration on the same pin.
                start = 0
                if reset:
                    start = next(i + 1 for i, a in enumerate(attempts) if
                                 (a['assignment'], a['attempt']) == (reset['assignment'], reset['attempt']))
                used = any(a.get('rejected_by') and a.get('approved_tests') == latest.get('approved_tests')
                           for a in attempts[start:])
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
    decision['resetAvailable'] = actions == ['exhausted'] and latest['gate'] in ('code', 'final')
    if decision['resetAvailable']:
        decision['resetAction'] = 'request_reset'
    elif resumed and actions not in (['reconcile'], ['settle']):
        decision['resetAction'] = 'resume_authorized'
    return dict(decision, actions=actions)


def is_closed(opened, brief):
    from .artifact import current_report
    return closed(current_report(opened, brief, publishing=True), brief.get('reports', []), brief.get('rounds', []))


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


def _contextual_recommendation(link, fields, seat, route):
    """Recommend the route review resolve will admit for a missing contextual verdict (ADR-004)."""
    attempt = seat['attempt'] + 1 if seat else 1
    action = route['action']
    if action == 'continue' and fields['round'] <= route['previous_round']:
        return dict(round=link, action='hold', canBlock=False, reason=(
            'The original contextual reviewer is settled and live, and a continuation needs a later round. '
            'Retire its execution to replace it on this round, or continue it in a later round.'))
    if action in ('start', 'replace', 'continue'):
        writer = route['predecessor'] if action == 'continue' else None
        who = (f'with the original contextual writer {writer}' if writer else
               'with a fresh contextual writer' + (f" (not {', '.join(route['used_writers'])})" if route['used_writers'] else ''))
        return dict(round=link, action='prepare', canBlock=False, attempt=attempt, writer=writer,
                    excludeWriters=route['used_writers'] if not writer else [], reason=(
                        f"{route['reason']}. Prepare contextual-a on this round {who}, then review resolve DISPATCH. "
                        'Keep the accepted fresh-b verdict.'))
    return dict(round=link, action=action, canBlock=action == 'request_decision', reason=route['reason'])


def review_actions(opened, brief):
    """An unclaimed contextual seat can depend on an earlier host, even across objectives."""
    from ._review_recovery import next_route, resolve
    from .dispatch import launch_status
    seen = set()
    root = Path(opened['delivery_root'])
    for link in reversed(brief['rounds']):
        fields = writer_ledger(link, root, opened['record'])
        key = fields['gate'], fields['scope']
        if key in seen:
            continue
        seen.add(key)
        seats = latest_seats(fields['assignments'])
        seat = seats.get('contextual-a')
        if seat and seat.get('outcome_sha256'):
            continue
        try:
            state = launch_status(seat) if seat else 'absent'
        except Failure as exc:
            if exc.code != 'outcome_missing':
                raise
            # A submitted assignment must reconcile its own publication, never its predecessor.
            yield dict(dispatch=seat['dispatch'], action='reconcile', reason=str(exc), canBlock=False)
            continue
        if state in ('absent', 'settled'):
            fresh = seats.get('fresh-b')
            if (fresh and fresh.get('outcome_sha256') and fields['mode'] == 'full'
                    and _validate(link, fresh['assignment'], fresh['attempt'])[0].get('verdict') == 'APPROVED'):
                yield _contextual_recommendation(link, fields, seat, next_route(opened, brief, fields))
        elif state in ('not_started', 'unclaimed'):
            decision = resolve(opened, seat['dispatch'])
            yield dict(decision, dispatch=seat['dispatch'], canBlock=decision['action'] == 'request_decision')


def require_blockable(opened, brief, decision=None):
    objectives = project(opened, brief)
    if effects_unknown(holds_at(Path(opened['delivery_root']))):
        return  # ADR-005: a safe stop; the hold itself records why.
    reviews = list(review_actions(opened, brief))
    if reviews:
        for review in reviews:
            if not review['canBlock']:
                target = review.get('dispatch') or review['round']
                raise Failure('review_recovery', f"Review {target}: {review['action']}: {review['reason']}")
        if not isinstance(decision, str) or not decision.strip():
            raise Failure('decision_required', 'Name the pending reviewer inactivity decision with --decision')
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
        brief, _ = read_brief(Path(opened['ticket_run']))
        validate_history(brief)
        objectives = project(opened, brief)
        if args.prerequisite:
            objectives = [o for o in objectives if o['prerequisite'] == component(args.prerequisite)]
        done = is_closed(opened, brief)
        if done:
            # ADR-008: the coordinator has nothing left to do here until a new round reopens the ticket.
            # A later BLOCKED report still supersedes the closure; require_blockable is unchanged.
            objectives = [dict(o, actions=[], canBlock=False) for o in objectives]
        return result({'closed': done, 'objectives': objectives, 'reviewRecovery': list(review_actions(opened, brief))}, judgment_required=(
            'Verify actual progress, diagnose impediments, choose a safe distinct strategy or ask for a decision.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('inspect')
    action.add_argument('record', type=Path)
    action.add_argument('prerequisite', nargs='?')
    action.set_defaults(handler=inspect)
