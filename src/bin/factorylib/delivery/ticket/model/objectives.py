"""Objectives: one implementation prerequisite's checkpoints, recovery and next action."""
from ....core import Failure, component
from ...assignment import SAFE_STOPS, completion_requirement, implementation, incomplete
from ...retry import attempt_settlement, partial_consumed
from .holds import effects_unknown


def next_step(history, steps, tests):
    """The first checkpoint of this plan not yet completed on these approved tests, or None."""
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


def next_milestone(history, step, milestones, tests):
    """The next milestone of a checkpoint and the last accepted one.

    Only an accepted child advances the ordered prefix. A dependency repair invalidates it.
    """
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


def evidenced(item):
    """Whether an attempt published complete product progress backed by evidence."""
    progress = item.get('progress')
    return (item.get('evidence') and progress and progress['changed_paths']
            and not incomplete(progress))


def survives(history, steps, paths, digest):
    """Whether the product bytes of these paths are still those the latest evidenced checkpoints left.

    digest(name) observes a path's current bytes. Eligibility is scoped to the unit, but any later
    checkpoint may have extended a shared file. Removes the paths it accounts for.
    """
    if not paths:
        return False
    for item in reversed(history):
        if (item.get('steps') != steps or item['disposition'] not in ('COMPLETE', 'PARTIAL')
                or not evidenced(item)):
            continue
        changes = item['progress']['changed_paths']
        for name in paths.intersection(changes):
            if digest(name) != changes[name]:
                return False
            paths.remove(name)
        if not paths:
            return True
    return False


def current_children(attempts, latest, digest):
    """Whether the product credited to a checkpoint's verified milestone prefix is still in place."""
    step, milestones = latest['step'], latest['milestones']
    child, _ = next_milestone(attempts, step, milestones, latest.get('approved_tests'))
    # A pending sibling may still need repairs. Only bind paths credited to the
    # verified prefix, including the original product behind evidence-only rechecks.
    verified = milestones[:milestones.index(child)] if child else milestones
    paths = {name for a in attempts if a.get('steps') == latest['steps'] and a.get('step') == step
             and (a.get('milestone') in verified or not child and not a.get('milestone'))
             and a['disposition'] in ('COMPLETE', 'PARTIAL') and evidenced(a)
             for name in a['progress']['changed_paths']}
    return survives(attempts, latest['steps'], paths, digest)


def recheck_after(history, metadata, digest, current_partial):
    """The accepted original whose surviving product bytes a recheck may reuse, or None.

    Reuses surviving product bytes, never the earlier proof or completed position. current_partial(item)
    observes whether a partial attempt's progress is still in place.
    """
    tests, step = metadata.get('approved_tests'), metadata['step']
    if metadata.get('milestones') and not metadata.get('milestone'):
        child, last = next_milestone(history, step, metadata['milestones'], tests)
        if child:
            return
        if last:
            return last['outcome_sha256'] if current_children(history, metadata, digest) else None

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
                and item['disposition'] in ('COMPLETE', 'PARTIAL') and evidenced(item)):
            source = item
            paths.update(item['progress']['changed_paths'])
    if not source:
        return
    if not repaired and source.get('approved_tests') == tests:
        if source['disposition'] != 'PARTIAL' or not current_partial(source):
            return
    if survives(history, metadata['steps'], paths, digest):
        return repaired or source['outcome_sha256']


def validate_steps(steps, *, parent=None, reserved=(), writable, within):
    """The ordered checkpoints (or a parent's milestones) of a plan, or why the plan is refused.

    writable(path) says whether a write is a relative, canonical product path; within(path, scope)
    whether it lies inside a write scope.
    """
    limit = 6 if parent else 12
    if not isinstance(steps, list) or not 2 <= len(steps) <= limit:
        raise Failure('invalid_steps', f'Define 2–{limit} ordered obligations')
    seen = set(reserved)
    obligations = set()
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {'id', 'writes', 'check'}
                or component(step['id']) in seen or not isinstance(step['check'], str) or not step['check'].strip()
                or not isinstance(step['writes'], list) or not step['writes']
                or any(not isinstance(p, str) or not writable(p) or '\0' in p for p in step['writes'])):
            raise Failure('invalid_steps', 'Each unique checkpoint needs relative writes and a falsifiable check')
        if parent:
            obligation = frozenset(step['writes']), ' '.join(step['check'].split())
            if obligation in obligations or not all(within(p, parent['writes']) for p in step['writes']):
                raise Failure('invalid_steps', 'Milestones need distinct checks within the parent write scope')
            obligations.add(obligation)
        seen.add(step['id'])
    if not parent and steps[-1]['id'] != 'integrate':
        raise Failure('invalid_steps', 'Last checkpoint must integrate the original behavior')
    return steps


def implementation_objective(metadata, *, steps, milestones, write_scope, restart_step):
    """Whether a dispatch carries an implementation objective; any other dispatch may not name product writes."""
    if not implementation(metadata):
        if steps or milestones or write_scope or restart_step:
            raise Failure('invalid_steps', 'Only implementation dispatches can specify product writes')
        return False
    return True


def launched_history(registered, steps):
    """The launched attempts of an objective, once no producer is left to reconcile before more work."""
    history = [item for item in registered if item['launch'] not in ('not_started', 'unclaimed', 'never_launched')]
    if (any(item['disposition'] == 'PENDING' for item in history)
            or any(a['launch'] in ('not_started', 'unclaimed') and ('steps' in a or steps) for a in registered)):
        raise Failure('objective_pending', 'Reconcile the existing producer before assigning more work')
    return history


def require_same_prerequisite(latest, prerequisite):
    """Refuse a recovery that changes the prerequisite of an unfinished or planned objective."""
    if latest['disposition'] != 'COMPLETE' or latest.get('steps'):
        if latest['prerequisite'] != prerequisite:
            raise Failure('objective_changed', 'Keep the original prerequisite across recovery')


def admit_recovery(latest, attempts, state, decision, metadata, *, restart_step, role):
    """The fields a recovery dispatch of this objective binds, or why the objective refuses it."""
    updates = {}
    repaired = (latest.get('outcome_sha256') and metadata.get('approved_tests')
                and latest.get('approved_tests') != metadata['approved_tests'])
    if decision['actions'] == ['reconcile']:
        raise Failure('objective_held', 'Reconcile the objective before dispatch')
    if decision['actions'] == ['settle'] or (latest['disposition'] == 'IMPEDIMENT'
                                             and not attempt_settlement(state['records'], latest)):
        raise Failure('recovery_required', 'Settle the accepted original before recovery')
    if decision['canBlock'] and not repaired:
        raise Failure('objective_held', 'Escalate exhausted recovery')
    if decision.get('rejected_by') and not repaired:
        if not restart_step or role != 'fixer':
            raise Failure('invalid_steps', 'Reopen the rejected checkpoint with a scoped fixer')
        updates['rejected_by'] = decision['rejected_by']
    if repaired or decision.get('progress_from'):
        updates['progress_from'] = latest['outcome_sha256']
    elif (state['pending'] or {}).get('verified_progress'):
        raise Failure('objective_held', 'Reconcile the interrupted progress reservation before retrying')
    if (restart_step and state['haltEquivalent'] and not {**metadata, **updates}.get('rejected_by')
            and not state['pending'] and any(
                a.get('restart_step') == restart_step and a.get('approved_tests') == metadata.get('approved_tests')
                for a in attempts)):
        raise Failure('invalid_steps', 'Dependency restart already used; continue the current checkpoint')
    return updates


def registered_plan(registered, prerequisite):
    """The checkpoint plan this objective registered first, which a dispatch must continue."""
    plan = next((item for item in registered if 'steps' in item), None)
    if plan and plan['prerequisite'] != prerequisite:
        raise Failure('objective_changed', 'Continue the original checkpoint objective')
    return plan


def require_unplanned(steps):
    """Refuse a new checkpoint plan for an objective that already has one."""
    if steps:
        raise Failure('invalid_steps', 'Continue the registered checkpoints; do not replace the plan')


def check_plan_request(steps, *, new_steps, milestones, restart_step, role):
    """Refuse a decomposition or restart this plan cannot take."""
    if milestones and (not steps or restart_step):
        raise Failure('invalid_steps', 'Only decompose the current unfinished checkpoint')
    if restart_step:
        if not steps or new_steps or role != 'fixer':
            raise Failure('invalid_steps', 'Only a fixer may reopen a completed step on the same approved inputs')


def select_checkpoint(steps, pending_step, restart_step, write_scope):
    """The checkpoint a dispatch works on: the pending one, a reopened verified one or the last."""
    if write_scope:
        raise Failure('invalid_steps', 'The checkpoint determines the write scope')
    step = pending_step
    if restart_step:
        index = next((i for i, s in enumerate(steps) if s['id'] == restart_step), None)
        if index is None or (pending_step and index >= steps.index(pending_step)):
            raise Failure('invalid_steps', 'Only reopen checkpoints in the currently verified prefix')
        step = steps[index]
    elif not step:
        step = steps[-1]
    return step


def checkpoint_fields(steps, step, history):
    """The dispatch fields that bind a checkpoint, its fresh evidence and the progress it must not reuse."""
    fields = dict(steps=steps, step=step['id'], persistence=True,
                  fresh_after_repair=sorted({e['sha256'] for a in history for e in a.get('evidence', [])}))
    prior = {}
    for a in history:
        for name, hashes in a.get('progress', {}).get('fingerprints', {}).items():
            prior.setdefault(name, set()).update(hashes.values())
    if prior:
        fields['milestone_exclude'] = {name: sorted(values, key=str) for name, values in prior.items()}
    return fields


def milestone_plans(registered):
    """Each checkpoint's registered milestones."""
    return {a['step']: a['milestones'] for a in registered if 'milestones' in a}


def decomposition_reserved(steps, milestones, pending_step, plans):
    """The identifiers a new milestone plan must avoid, once the checkpoint may be decomposed."""
    if milestones or not pending_step:
        raise Failure('invalid_steps', 'Do not replace or nest a checkpoint decomposition')
    reserved = {s['id'] for s in steps}
    reserved.update(m['id'] for children in plans.values() for m in children)
    return reserved


def require_integration(history, inputs):
    """Refuse review of an implementation until its integrated checkpoint completed with fresh evidence."""
    if not history:
        return
    latest = history[-1]
    if latest['disposition'] != 'COMPLETE':
        raise Failure('unaccepted_handoff', 'The latest implementation has not completed')
    if 'steps' in latest:
        if (latest.get('milestone') or latest['step'] != 'integrate'
                or next_step(history, latest['steps'], latest.get('approved_tests'))):
            raise Failure('integration_required', 'Complete every checkpoint and the integrated behavior before review')
        proof = latest.get('progress', {}).get('execution_proof')
        evidence = set(proof) if proof is not None else {entry['sha256'] for entry in latest['evidence']}
        prior = {e['sha256'] for item in history[:-1] for e in item.get('evidence', [])}
        if not (evidence - prior).intersection(e['sha256'] for e in inputs['evidence']):
            raise Failure('integration_required', 'Bind fresh integrated evidence, not a checkpoint result')


def exhaustion_demonstrated(records, attempts):
    """Whether every stall and escalation of the current retry round settled a real, matching original."""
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


def check_continuation(fields, holds, attempts, *, recheck_after, current_children, rejections, current_partial):
    """Refuse a launch whose continuation no longer follows the accepted original or its current product.

    attempts() lists the objective's other launched attempts. recheck_after(attempts),
    current_children(attempts, previous), rejections(previous) and current_partial(previous) observe
    the product and review that back the continuation.
    """
    if effects_unknown(holds):
        raise Failure('objective_held', 'Reconcile unknown effects before launch')
    recheck = completion_requirement(fields)['kind'] == 'recheck'
    if not fields.get('progress_from') and not recheck:
        return
    attempts = attempts()
    if (recheck and fields.get('persistence')
            and recheck_after(attempts) != fields['recheck']['after']):
        raise Failure('dispatch_stale', 'The product backing this recheck changed before launch')
    if not fields.get('progress_from'):
        return
    if not attempts or attempts[-1].get('outcome_sha256') != fields['progress_from']:
        raise Failure('dispatch_stale', 'Continuation no longer follows the accepted original')
    previous = attempts[-1]
    if (previous.get('milestones') and previous['disposition'] == 'COMPLETE'
            and previous.get('approved_tests') == fields.get('approved_tests')
            and not current_children(attempts, previous)):
        raise Failure('dispatch_stale', 'Milestone progress changed before launch')
    if fields.get('rejected_by') and fields['rejected_by'] not in rejections(previous):
        raise Failure('dispatch_stale', 'The review no longer requires this correction')
    if (previous['disposition'] == 'PARTIAL' and previous.get('approved_tests') == fields.get('approved_tests')
            and not current_partial(previous)):
        raise Failure('dispatch_stale', 'Partial progress changed before launch')


def objective_decision(attempts, state, *, holds, current_children, current_partial, rejection):
    """The next actions on one objective, whether it may block the ticket, and what a recovery binds.

    It composes the attempts' progress (Assignment) with the prerequisite's retry budget and settlement
    (RetryBudget) and the ticket's holds. holds() lists the effect holds; current_children() and
    current_partial() observe whether the latest attempt's product is still in place; rejection() is
    the current review's rejection of the latest original, or None.
    """
    latest = attempts[-1]
    disposition = latest['disposition']
    next_ = next_step(attempts, latest['steps'], latest.get('approved_tests')) if 'steps' in latest else None
    decision = dict(nextStep=next_, canBlock=False,
                    verifiedMilestones=len({a['milestone']['id'] for a in attempts
                                            if a.get('milestone') and a['disposition'] == 'COMPLETE'}))
    if next_:
        milestones = next((a['milestones'] for a in attempts if a.get('step') == next_['id']
                           and 'milestones' in a), None)
        decision['canDecompose'] = not milestones
        if milestones:
            decision['nextMilestone'], _ = next_milestone(attempts, next_['id'], milestones, latest.get('approved_tests'))
    reset = next((r for r in reversed(state['records']) if r['disposition'] == 'reset'), None)
    resumed = reset and (reset['assignment'], reset['attempt']) == (latest['assignment'], latest['attempt'])
    settlement = attempt_settlement(state['records'], latest)
    pending = state['pending']
    if disposition == 'PENDING' or state['unknown']:
        actions = ['reconcile']
    elif effects_unknown(holds()):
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
          (not next_ or not latest.get('milestones') or current_children())):
        actions = ['review']
        if next_:
            actions = ['continue']
            decision['progress_from'] = latest['outcome_sha256']
        elif latest.get('step') == 'integrate' and (state['haltEquivalent'] or resumed):
            found = rejection()
            if found:
                # A new authorized round can correct a rejected integration on the same pin.
                start = 0
                if reset:
                    start = next(i + 1 for i, a in enumerate(attempts) if
                                 (a['assignment'], a['attempt']) == (reset['assignment'], reset['attempt']))
                used = any(a.get('rejected_by') and a.get('approved_tests') == latest.get('approved_tests')
                           for a in attempts[start:])
                if not used:
                    actions = ['repair']
                    decision.update(rejected_by=found, restartSteps=[s['id'] for s in latest['steps']],
                                    progress_from=latest['outcome_sha256'])
                elif state['exhausted']:
                    decision['canBlock'] = exhaustion_demonstrated(state['records'], attempts)
                    actions = ['exhausted'] if decision['canBlock'] else ['reconcile']
                else:
                    actions = state['actions']
    elif (disposition == 'PARTIAL' and settlement['disposition'] == 'resolved'
          and not partial_consumed(attempts) and current_partial()):
        actions = ['continue']
        if latest['step'] != latest['steps'][0]['id']:
            actions.append('repair')
        decision['progress_from'] = latest['outcome_sha256']
    elif state['exhausted']:
        decision['canBlock'] = exhaustion_demonstrated(state['records'], attempts)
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


def close_objectives(objectives):
    """A closed ticket's objectives: nothing is left to do until a new round reopens it (ADR-008)."""
    return [dict(o, actions=[], canBlock=False) for o in objectives]


def check_blockable(objectives, holds, reviews, decision=None):
    """Refuse to block the ticket unless every objective and review recovery has reached a safe stop.

    reviews() lists the review recovery actions; a block that rests on them or on an objective's
    escalation must name the missing decision.
    """
    if effects_unknown(holds):
        return  # ADR-005: a safe stop; the hold itself records why.
    reviews = reviews()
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
