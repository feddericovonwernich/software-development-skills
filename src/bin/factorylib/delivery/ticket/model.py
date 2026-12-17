"""Ticket-wide rules. Pure: records and observations in, decisions out.

Some decisions rest on observations a command makes only when the decision reaches them, such as
the current product bytes or a review ledger. They take those as callables, called only on the
branch that needs them, so the command reads no more than before.
"""
import hashlib
import re
from uuid import UUID

from ...core import Failure, component
from ..assignment import SAFE_STOPS, implementation, incomplete, orchestrated
from ..retry import attempt_settlement, partial_consumed


def effects_unknown(holds):
    """Whether an external effect of this delivery may have happened unobserved (ADR-005).

    The ticket must reconcile it before work continues, and may be blocked meanwhile: like an
    uncertain_effects impediment, it is a safe stop that needs no separate --decision.
    """
    return any(hold['state'] == 'unknown' for hold in holds)


def closed(report, links, rounds):
    """Whether verification closed the ticket (ADR-008).

    The current report is a closure (COMPLETE with a closure manifest) published after the last
    round. A later round reopens the ticket, and its objectives answer again.
    """
    return bool(report and report.get('status') == 'COMPLETE' and report.get('closure_sha256')
                and links and links[-1].get('after_rounds') == len(rounds))


# Moved from cli/artifact.py: the final verification report revisions.

def report_owner(history, number):
    """The ticket orchestrator that owned the delivery when report revision `number` was published."""
    return next(entry['owner'] for entry in reversed(history) if entry['after_reports'] < number)


def ticket_owner(brief):
    """The ticket orchestrator that owns the delivery now: the latest ownership entry, or the original owner."""
    return brief['ownership'][-1]['owner'] if brief.get('ownership') else brief['owner']


def report_index_valid(brief, opened):
    """Whether the brief's report index is a list and the brief is the pinned record, run and ticket's."""
    return isinstance(brief.get('reports', []), list) and not any(
        brief.get(k) != opened[k] for k in ('record', 'run', 'ticket'))


def report_link_valid(link, name):
    """Whether a report index entry links the expected revision file with a digest."""
    return isinstance(link, dict) and link.get('path') == name and isinstance(link.get('sha256'), str)


def report_valid(report, body, opened, owner):
    """Whether a report revision is the pinned delivery's, has a body, its owner as writer and a final status."""
    return not (any(report.get(k) != opened[k] for k in ('record', 'run', 'ticket')) or not body.strip()
                or report.get('writer') != owner or report.get('status') not in ('COMPLETE', 'BLOCKED'))


def report_final(fields, body):
    """Whether a submitted report has a body and a COMPLETE or BLOCKED status."""
    return bool(body.strip()) and fields.get('status') in ('COMPLETE', 'BLOCKED')


def report_closes(fields):
    """Whether a submitted report is BLOCKED, or COMPLETE with revision, checks and a closure manifest SHA-256."""
    closure = str(fields.get('closure_sha256', ''))
    return fields['status'] != 'COMPLETE' or bool(
        len(closure) == 64 and all(c in '0123456789abcdef' for c in closure)
        and fields.get('checks') and fields.get('revision'))


def report_attempt_valid(fields, brief):
    """Whether a COMPLETE report's attempt, if given, is the registered ticket owner's."""
    return fields.get('status') != 'COMPLETE' or not (
        'attempt' in fields and (type(fields['attempt']) is not int or not brief.get('ownership')
                                 or fields['attempt'] != brief['ownership'][-1]['attempt']))


def report_omits_handoff(fields):
    """Whether a COMPLETE report omits the ticket handoff fields submit-ticket derives."""
    return fields.get('status') != 'COMPLETE' or not fields.keys() & {
        'assignment', 'dispatch', 'dispatch_sha256', 'claim_sha256', 'outcome', 'report', 'report_sha256'}
# Objectives: one implementation prerequisite's checkpoints, recovery and next action.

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
    if not fields.get('progress_from') and not fields.get('recheck'):
        return
    attempts = attempts()
    if (fields.get('recheck') and fields.get('persistence')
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


# Holds: durable unknown-effect records and their evidence-backed resolutions.

def hold_effects(values):
    """The effects a hold records: nonblank single lines, unique per attempt."""
    effects = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
            raise Failure("invalid_effect", "Effect name must be a non-empty single line")
        effects.append(value.strip())
    if len(set(effects)) != len(effects):
        raise Failure("duplicate_effect", "Effect names must be unique per attempt")
    return effects


def validate_hold_events(events):
    """Refuse a hold ledger whose sequence, records or resolutions are inconsistent."""
    recorded, resolved = set(), {}
    for sequence, fields in enumerate(events, 1):
        attempt, action = fields.get("attempt"), fields.get("action")
        try:
            component(attempt)
        except Failure:
            raise Failure("hold_invalid", "Hold ledger contains an invalid attempt") from None
        if fields.get("sequence") != sequence or action not in ("record", "resolve"):
            raise Failure("hold_invalid", "Hold ledger sequence or action is inconsistent")
        if action == "record":
            effects = fields.get("effects")
            if (attempt in recorded or not isinstance(effects, list) or not effects or
                    any(not isinstance(value, str) or not value.strip() for value in effects) or
                    len(set(effects)) != len(effects)):
                raise Failure("hold_invalid", "Hold ledger contains an invalid or reused attempt")
            recorded.add(attempt)
        else:
            if (attempt not in recorded or fields.get("replaces") != resolved.get(attempt) or
                    fields.get("authorized") is not True or
                    not isinstance(fields.get("evidence"), str) or
                    not re.fullmatch(r"[0-9a-f]{64}", str(fields.get("sha256", "")))):
                raise Failure("hold_invalid", "Hold resolution record is malformed")
            resolved[attempt] = sequence


def hold_evidence_path(relative, digest):
    """The run-relative evidence a resolution may cite: independent retained evidence, never the hold ledger."""
    if not isinstance(relative, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Failure("invalid_digest", "Digest must be a lowercase SHA-256")
    parts = relative.split("/")
    if (relative.startswith("/") or not relative or any(part in ("", ".", "..") for part in parts)
            or "evidence" not in parts[:-1] or parts[0] == "holds"):
        raise Failure("invalid_path", "Resolution requires independent retained evidence under an evidence directory")
    return relative


def project_holds(events, verified):
    """Each attempt's hold: unknown until a resolution's evidence still verifies. verified(event) checks it."""
    holds = {}
    for event in events:
        attempt = event["attempt"]
        if event["action"] == "record":
            holds[attempt] = {"attempt": attempt, "effects": list(event["effects"]), "state": "unknown"}
        else:
            holds[attempt]["state"] = "resolved" if verified(event) else "unknown"
    return [holds[key] for key in sorted(holds)]


def require_new_hold(events, attempt):
    """Refuse a second hold record for the same replay attempt."""
    if any(event["attempt"] == attempt for event in events):
        raise Failure("attempt_used", "Replay attempt already has an immutable hold record")


def require_hold_authorization(authorized):
    """Refuse to resolve a hold without an explicit authorization."""
    if not authorized:
        raise Failure("authorization_required", "An explicit authorization is required to resolve a hold")


def hold_resolution(holds, events, attempt):
    """The open hold a resolution settles and the earlier resolution it replaces, if any."""
    current = holds.get(attempt)
    if current is None or current["state"] != "unknown":
        raise Failure("hold_not_open", "Attempt has no unresolved effect hold")
    previous = next((event["sequence"] for event in reversed(events)
                     if event["attempt"] == attempt and event["action"] == "resolve"), None)
    return current, previous


# Journal: the coordinator's dispatch pins and accepted ticket handoffs.

LEGACY_JOURNALS = (b'# Factory run', b'round-first-v1', b'Layout: round-first-v1')


def legacy_journal(raw):
    """Whether a factory index predates managed journals: its first line names the older layout."""
    return raw.partition(b'\n')[0].strip() in LEGACY_JOURNALS


def journal_histories(fields, body, run, path):
    """Each ticket's dispatch pins in this run's managed journal, checked to form one consistent history."""
    if (fields.get('journal') != 'factory-v1' or fields.get('run') != run
            or fields.get('factory_run') != path or not body.strip() or not isinstance(fields.get('attempts'), list)):
        raise Failure('invalid_journal', 'Not this run’s managed journal; preserve prior indexes unchanged')
    histories = {}
    for entry in fields['attempts']:
        if not isinstance(entry, dict):
            raise Failure('invalid_journal', 'Expected a dispatch pin')
        ticket = component(entry.get('ticket'))
        history = histories.setdefault(ticket, [])
        if (type(entry.get('attempt')) is not int or entry['attempt'] != len(history) + 1
                or not entry.get('dispatch_sha256') or not isinstance(entry.get('handoff', {}), dict)
                or 'handoff' in entry and not entry['handoff'].get('outcome_sha256')
                or history and history[-1].get('handoff', {}).get('outcome_status') != 'BLOCKED'):
            raise Failure('invalid_journal', 'Conflicting or incomplete attempt history')
        history.append(entry)
    return histories


def saved_attempt(saved):
    """The data of a saved successful factory result for one attempt, the only input a journal accepts."""
    if (not isinstance(saved, dict) or saved.get('ok') is not True or saved.get('violations') != []
            or not isinstance(saved.get('data'), dict) or type(saved['data'].get('attempt')) is not int):
        raise Failure('invalid_journal_input', 'Expected a saved successful factory result for one attempt')
    return saved['data']


def attempt_number(value):
    """A ticket attempt number: an integer from 1 to 999999."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise Failure('invalid_attempt', 'Attempt must be a positive integer') from None
    if number < 1 or number > 999999:
        raise Failure('invalid_attempt', 'Attempt must be between 1 and 999999')
    return number


def journal_attempt(history, requested):
    """The attempt a journal operation acts on: the requested one, or the latest pinned."""
    attempt = len(history) if requested is None else attempt_number(requested)
    if not attempt:
        raise Failure('journal_conflict', 'No retained dispatch for this ticket')
    return attempt


def require_next_attempt(attempt, history):
    """Refuse a pin that is neither the next attempt nor an exact retry of the latest."""
    if attempt not in (len(history), len(history) + 1):
        raise Failure('journal_conflict', 'Expected the next attempt or an exact retry')


def require_replacement_resume(previous, ticket, resume_digest):
    """Refuse a replacement pin unless it is a distinct owner resuming the accepted BLOCKED original.

    resume_digest() reads the outcome digest the replacement dispatch resumes.
    """
    prior = previous.get('handoff', {})
    if (prior.get('outcome_status') != 'BLOCKED' or previous.get('orchestrator') == ticket['orchestrator']
            or resume_digest() != prior['outcome_sha256']):
        raise Failure('invalid_resume', 'Replacement requires the next attempt on the accepted BLOCKED original')
    return prior


def pin_appends(history, attempt, pin):
    """Whether a pin is new; an exact retry of the latest pin changes nothing, and any other is refused."""
    if len(history) == attempt:
        if history[-1] != pin:
            raise Failure('journal_conflict', 'Cannot replace a dispatch pin')
        return False
    return True


def check_pin(ticket, entry):
    """Refuse a ticket dispatch that differs from its journal pin."""
    pin = dict(ticket)
    pin['dispatch_sha256'] = pin.pop('sha256')
    if pin != {key: value for key, value in entry.items() if key != 'handoff'}:
        raise Failure('dispatch_digest', 'Dispatch differs from the journal pin')


def require_current_pin(history, attempt):
    """Refuse a launch that is not the current, unsettled pin of its ticket."""
    if len(history) != attempt or 'handoff' in history[-1]:
        raise Failure('journal_conflict', 'Launch requires the current unsettled dispatch pin')


def handoff_digest(action, history, attempt, saved):
    """The pinned entry a handoff operation acts on and the outcome digest it expects, if any."""
    if len(history) != attempt:
        raise Failure('journal_conflict', 'Expected the current pinned attempt')
    entry = history[-1]
    digest = entry.get('handoff', {}).get('outcome_sha256')
    if action == 'accept':
        if not saved.get('outcome_sha256'):
            raise Failure('invalid_journal_input', 'Supply the saved independent inspection')
        digest = saved['outcome_sha256']
    elif action == 'reconcile' and not digest:
        raise Failure('journal_conflict', 'No accepted outcome to reconcile')
    return entry, digest


def require_claimed_handoff(data, entry, digest):
    """Refuse a reconciliation that is not the claimed handoff of the pinned assignment."""
    if (not digest or data['status'] != 'matched_outcome' or not data['launch_claim_present']
            or data['writer'] != entry.get('orchestrator') or data['delivery_record'] != entry.get('record')
            or any(data[key] != entry.get(key) for key in ('assignment', 'dispatch', 'outcome'))):
        raise Failure('journal_conflict', 'Expected the claimed handoff for the pinned assignment')


def require_owner_report(report, owner, attempt, entry, brief, status, narrative):
    """Refuse a ticket handoff not backed by its active owner's current linked verification report."""
    if (not report or owner.get('attempt') != attempt or owner.get('sha256') != entry['dispatch_sha256']
            or len(brief['reports']) <= owner['after_reports'] or report['status'] != status
            or brief['reports'][-1].get('after_rounds') != len(brief['rounds']) or not narrative.strip()):
        raise Failure('invalid_report', 'Expected the active owner’s current linked verification report')


def require_same_handoff(entry, links):
    """Refuse a handoff that differs from the one the journal already accepted."""
    if 'handoff' in entry and entry['handoff'] != links:
        raise Failure('journal_conflict', 'Accepted handoff changed')


# Ownership: ticket dispatches, their owners and the ticket's ownership history.

ORCHESTRATOR_NAME = re.compile(r'[a-z][a-z0-9_-]{0,31}')
TICKET_DISPATCH = re.compile(r'ticket-dispatch(?:-([0-9]{2,}))?\.md')


def orchestrator(fields):
    """The ticket orchestrator a dispatch names, distinct from the dispatch's author."""
    writer = component(fields.get('writer'))
    owner = component(fields.get('orchestrator'))
    if writer == owner:
        raise Failure('dispatch_identity', 'Dispatch author and ticket orchestrator must be distinct')
    return owner


def ticket_dispatch_attempt(name):
    """The attempt a ticket dispatch file name records, or None when it is no ticket dispatch."""
    match = TICKET_DISPATCH.fullmatch(name)
    return int(match.group(1) or 1) if match else None


def require_dispatch_pin(fields, run, ticket, attempt):
    """Refuse a ticket dispatch whose identity differs from its pinned path."""
    if fields.get('run') != run or fields.get('ticket') != ticket or fields.get('attempt') != attempt:
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its pinned path')


def ticket_claim(ticket, name, digest):
    """The launch claim of a ticket attempt: its dispatch identity, attempt and feedback, its owner and digest (ADR-013).

    The first reservation writes it; submission, blocking, continuity and reconciliation expect exactly it.
    """
    claim = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'feedback')}
    claim.update(name=name, dispatch_sha256=digest)
    return claim


def launch_claim(data, expected=None):
    """Whether a parsed launch claim is uncertain, or differs from the expected claim when one is given."""
    if not isinstance(data, dict) or data.get('state') == 'unknown' or data.get('status') == 'unknown':
        return True
    if expected is None:
        return False
    return bool(data.keys() - expected.keys() - {'feedback', 'execution_id', 'generation'}) or any(
        data.get(k) != v or type(data[k]) is not type(v) for k, v in expected.items()
        if k not in ('assignment', 'attempt', 'dispatch_sha256', 'feedback') or k in data)


def require_orchestrator_name(name):
    """Refuse a ticket orchestrator that is not a valid Herdr name."""
    if not ORCHESTRATOR_NAME.fullmatch(name):
        raise Failure('dispatch_identity', 'Expected a valid Herdr orchestrator name')


def require_markdown(body, message, code='invalid_body'):
    """A note body: nonempty Markdown without frontmatter or control characters (ADR-014).

    The one rule for every note a ticket owner writes: the brief, the handoff, the verification
    narrative and the blocked report. Each surface keeps its own failure code and message.
    """
    content = body.lstrip('\ufeff \t\n')
    if not content.strip() or content.splitlines()[0].strip() == '---' or re.search(r'[\x00-\x08\x0b-\x1f\x7f]', body):
        raise Failure(code, message)
    return body


def blocked_reconciliation(saved):
    """The reconciled claimed BLOCKED handoff a replacement must start from."""
    prior = saved.get('data') if isinstance(saved, dict) else None
    if (not isinstance(prior, dict) or saved.get('ok') is not True or saved.get('violations') != []
            or prior.get('status') != 'matched_outcome' or prior.get('outcome_status') != 'BLOCKED'
            or prior.get('launch_claim_present') is not True or type(prior.get('attempt')) is not int
            or not prior.get('dispatch_sha256') or not prior.get('outcome_sha256')):
        raise Failure('invalid_resume', 'Expected saved reconciliation of a claimed BLOCKED handoff')
    return prior


def require_reconciled_ticket(prior, run, ticket, record):
    """Refuse a reconciliation of another factory ticket."""
    if (prior.get('run'), prior.get('ticket'), prior.get('delivery_record')) != (run, ticket, record):
        raise Failure('invalid_resume', 'Reconciliation differs from this factory ticket')


def require_distinct_replacement(name, previous, assignment, attempt, dispatches):
    """Refuse a replacement that reuses the previous orchestrator or another attempt's assignment.

    dispatches() lists the ticket's dispatches as (attempt, path, fields, assignment, ...) rows.
    """
    if (name == previous['orchestrator'] or
            any(row[3] == assignment and row[0] != attempt for row in dispatches())):
        raise Failure('dispatch_identity', 'Expected a distinct replacement assignment and orchestrator')


def check_dispatch_refs(fields):
    """Refuse a ticket dispatch without a valid branch and base."""
    for key in ('branch', 'base'):
        value = fields.get(key)
        if (not isinstance(value, str) or not value.strip() or value != value.strip() or
                any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise Failure('dispatch_identity', f'Ticket dispatch requires a valid {key}')


def require_dispatch_identity(fields, identity, dispatch):
    """Refuse a ticket dispatch whose identity differs from its factory paths."""
    if (type(fields.get('attempt')) is not int or
            any(fields.get(key) != value for key, value in identity.items()) or
            ('dispatch' in fields and fields['dispatch'] != dispatch)):
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its factory paths')


def require_preserved_refs(fields, original):
    """Refuse a replacement that changes the original repository, branch or base."""
    if any(fields[key] != original.get(key) for key in ('repository', 'branch', 'base')):
        raise Failure('dispatch_identity', 'Replacement must preserve the original repository, branch and base')


def require_no_answer_binding(fields):
    """Refuse an answer binding on a first ticket dispatch: only a replacement can bind one."""
    if 'answer_binding' in fields:
        raise Failure('dispatch_identity', 'Only a replacement dispatch can bind an answer')


def recorded_ownership(brief):
    """The brief's ownership history and whether it is standalone, owned by its original owner alone."""
    history = brief.get('ownership', [])
    reports = brief.get('reports', [])
    if not isinstance(history, list) or not isinstance(reports, list) or not brief.get('owner'):
        raise Failure('invalid_brief', 'Invalid ownership or report history')
    if not history:
        return [{'owner': brief['owner'], 'after_reports': 0}], True
    return history, False


def ownership_step(entry, attempt, boundary, reports, factory_run):
    """The attempt and report boundary of the next ownership entry, which must advance both in order."""
    if (not factory_run or not isinstance(entry, dict) or type(entry.get('attempt')) is not int
            or entry['attempt'] <= attempt or type(entry.get('after_reports')) is not int
            or not boundary <= entry['after_reports'] <= len(reports)):
        raise Failure('invalid_brief', 'Invalid ownership sequence')
    return entry['attempt'], entry['after_reports']


def require_owner_dispatch(entry, fields, attempt, opened, outcome):
    """Refuse an ownership entry that conflicts with its ticket dispatch."""
    if (entry.get('owner') != orchestrator(fields) or fields.get('attempt') != attempt
            or any(fields.get(k) != opened[k] for k in ('run', 'ticket', 'factory_run', 'record'))
            or fields.get('outcome') != outcome):
        raise Failure('dispatch_identity', 'Ticket ownership conflicts with its assignment')
    if 'answer_binding' in fields and attempt == 1:
        raise Failure('dispatch_identity', 'Only a replacement dispatch can bind an answer')


def require_original_owner(history, brief):
    """Refuse an ownership history whose first owner is not the brief's original owner."""
    if history[0]['owner'] != brief['owner'] or history[0]['after_reports'] != 0:
        raise Failure('invalid_brief', 'Original ticket owner changed')


def require_pinned_ticket_dispatch(fields, run, ticket, attempt, factory_run, record, outcome):
    """Refuse a retained ticket dispatch whose identity differs from its pinned path."""
    if (fields.get('run') != run or fields.get('ticket') != ticket or
            type(fields.get('attempt')) is not int or fields['attempt'] != attempt or
            fields.get('factory_run') != factory_run or
            fields.get('record') != record or fields.get('outcome') != outcome):
        raise Failure('dispatch_identity', 'Ticket dispatch identity does not match its pinned path')


def ticket_outcome_matches(fields, identity, record, writer):
    """Whether a ticket outcome is a COMPLETE or BLOCKED original of its dispatch's writer."""
    outcome_writer = component(fields.get('writer'))
    return not (type(fields.get('attempt')) is not int or fields.get('status') not in ('COMPLETE', 'BLOCKED')
                or fields.get('record', record) != record
                or any(fields.get(key) != value for key, value in identity.items()) or outcome_writer != writer)


def require_current_scope(attempts, owner, replacement, claims, outcomes):
    """Refuse a stale or ambiguous ticket assignment: the latest dispatch must be this owner's or its replacement's.

    claims and outcomes are the launch claim and outcome file names found beside the dispatches.
    """
    latest = owner['attempt']
    if replacement:
        latest += 1
        if replacement['attempt'] != latest or replacement['orchestrator'] == owner['owner']:
            raise Failure('invalid_resume', 'Expected a distinct replacement on the next attempt')
    expected_claims = {row[1].name + '.launch.json' for row in attempts}
    expected_outcomes = {row[5]['outcome'].rpartition('/')[2] for row in attempts if row[0] <= owner['attempt']}
    if (max((row[0] for row in attempts), default=0) != latest or len({row[3] for row in attempts}) != len(attempts)
            or any(name not in expected_claims for name in claims)
            or any(name not in expected_outcomes for name in outcomes)):
        raise Failure('invalid_resume', 'Stale or ambiguous ticket assignment')


def require_active_ticket(ticket, owner, outcome_exists):
    """Refuse a ticket that is not the owner's current, unpublished dispatch."""
    if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner'] or outcome_exists:
        raise Failure('dispatch_identity', 'Reconcile the original ticket outcome and settle outstanding dispatches')


def require_blocked_run(ok, data, brief):
    """Refuse to resume a run that is not reconciled with a current owner and BLOCKED report."""
    owner = data['ownership'][-1]
    report = data['report']
    if (not ok or not data['planning'] or not report or report['status'] != 'BLOCKED'
            or report['writer'] != owner['owner'] or 'attempt' not in owner
            or len(brief['reports']) <= owner['after_reports']
            or brief['reports'][-1].get('after_rounds') != len(data['rounds'])
            or any(a['launchState'] not in ('accepted', 'settled')
                   for r in data['rounds'] for a in r['assignments'])):
        raise Failure('invalid_resume', 'Expected a reconciled run with a current owner and BLOCKED report')
    return owner, report


def require_resumable_status(status, expected_status, report, ticket_sha256, inputs_only):
    """Refuse to resume unless the planning ticket is Blocked, or Ready and blocked before production.

    inputs_only() says whether every linked round is an inputs round.
    """
    if expected_status is not None and status != expected_status:
        raise Failure('invalid_resume', 'Scheduling status differs from the pinned planning ticket')
    if status == 'Ready':
        if (report.get('preflight_ticket_sha256') != ticket_sha256
                or not report.get('outcome') or not inputs_only()):
            raise Failure('invalid_resume', 'Expected an unchanged Ready ticket blocked before production')
    elif status != 'Blocked' or 'preflight_ticket_sha256' in report:
        raise Failure('invalid_resume', 'Planning status differs from the blocked handoff')


def require_matched_blocked(matched, reconciliation, report):
    """Refuse a resume whose original launch and BLOCKED outcome no longer match the reconciled handoff."""
    if (not matched['ok'] or not matched['data']['launch_claim_present']
            or matched['data'].get('outcome_status') != 'BLOCKED'):
        raise Failure('invalid_resume', 'Expected the original launch claim and matched BLOCKED outcome')
    if reconciliation is not None and (matched['data'] != reconciliation or 'outcome' not in report):
        raise Failure('invalid_resume', 'Expected the same reconciled handoff and linked blocked report')


def require_completed_report(report, owner, links, rounds):
    """Refuse a ticket submission without settled work and the owner's current COMPLETE closure report."""
    if (not report or report['status'] != 'COMPLETE' or report['writer'] != owner['owner']
            or len(links) <= owner['after_reports'] or links[-1].get('after_rounds') != len(rounds)
            or not re.fullmatch(r'[0-9a-f]{64}', str(report.get('closure_sha256', '')))
            or any(a['launchState'] not in ('accepted', 'settled')
                   for r in rounds for a in r['assignments'])):
        raise Failure('invalid_report', 'Expected settled work and a current COMPLETE report; use block-ticket for blockers')


def require_done_ticket(ticket, link):
    """Refuse a submission before the authorized Done transition on this exact report."""
    if ticket.get('status') != 'Done':
        raise Failure('invalid_ticket', 'Complete the authorized planning ticket transition before submitting')
    if ticket.get('verificationReportSha256') != link['sha256']:
        raise Failure('invalid_report', 'The current report differs from the report that authorized Done')


def require_assigned_closure(verified, record, link):
    """Refuse a closure that does not match the assigned record and report."""
    if verified['record'] != record or verified['report_sha256'] != link['sha256']:
        raise Failure('invalid_report', 'Closure does not match the assigned report')


def require_owner_process(env, owner, ticket):
    """Refuse a process that is not the active ticket owner (ADR-014).

    The owner is the ticket orchestrator launched under the owner's name for the ticket's
    assignment, the owner's attempt and the ticket's dispatch. A process launched for another
    dispatch is not the owner; one whose environment names no dispatch is judged by the rest.
    """
    if (env.get('SOFTWARE_FACTORY_COMPONENT') != 'ticket_orchestrator'
            or env.get('SOFTWARE_FACTORY_WORKER_NAME') != owner['owner']
            or env.get('SOFTWARE_FACTORY_ASSIGNMENT_ID') != ticket['assignment']
            or env.get('SOFTWARE_FACTORY_ATTEMPT', '1') != str(owner['attempt'])
            or env.get('SOFTWARE_FACTORY_DISPATCH', ticket['dispatch']) != ticket['dispatch']):
        raise Failure('dispatch_identity', 'Expected the active ticket owner, assignment and attempt')


def require_ticket_owner(ticket, owner, env):
    """Refuse a submission unless the ticket is the owner's and the caller is its owner process."""
    if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']:
        raise Failure('dispatch_identity', 'Expected the active ticket owner, assignment and attempt')
    require_owner_process(env, owner, ticket)


def require_report_fields(report, fields):
    """Refuse a report that conflicts with the ticket outcome it backs."""
    if any(key in report and (type(report[key]) is not type(value) or report[key] != value)
           for key, value in fields.items()):
        raise Failure('invalid_report', 'Report conflicts with the assigned ticket outcome')


# Blocking: the blocked report and outcome of a factory ticket.

def blocked_fields(ticket, evidence, claim_sha256):
    """The fields a blocked report and its ticket outcome share."""
    fields = {key: ticket[key] for key in ('record', 'run', 'ticket', 'dispatch', 'assignment', 'attempt', 'outcome')}
    fields.update(writer=ticket['orchestrator'], dispatch_sha256=ticket['sha256'],
                  claim_sha256=claim_sha256, status='BLOCKED', evidence=evidence)
    return fields


def require_current_blocked(number, links, boundary, rounds):
    """Refuse to republish a blocked report that is no longer the current one."""
    if number != len(links) or boundary != len(rounds):
        raise Failure('invalid_report', 'The blocked report is no longer current')


def require_owner_attempt(owner, attempt):
    """Refuse to block an attempt that is not the current registered one."""
    if owner.get('attempt') != attempt:
        raise Failure('dispatch_identity', 'Expected the current registered ticket attempt')


def require_owner_ticket(ticket, owner):
    """Refuse a ticket dispatch that differs from the active owner record."""
    if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']:
        raise Failure('dispatch_digest', 'Ticket dispatch differs from the active owner record')


def check_blocked_link(report, outcome, body, *, expected, path, link_sha256, report_body):
    """Refuse a ticket outcome that does not match its current blocked report and launch.

    expected() gives the fields both must carry; report_body() reads the linked report's narrative.
    """
    if 'outcome' not in report and 'report_sha256' not in outcome:
        return
    expected = expected()
    if (any(report.get(k) != v or outcome.get(k) != v for k, v in expected.items())
            or report.get('preflight_ticket_sha256') != outcome.get('preflight_ticket_sha256')
            or report.get('decision') != outcome.get('decision')
            or outcome.get('report') != path or outcome.get('report_sha256') != link_sha256
            or body != report_body()):
        raise Failure('invalid_resume', 'Ticket outcome does not match the current blocked report and launch')


# Run: the pin, its brief and who may write to them.

PLANNING_OPERATIONS = ('project inspect', 'intake validate', 'ticket validate', 'ticket transition')
DELIVERY_OPERATIONS = ('run', 'round', 'dispatch', 'artifact', 'binding', 'evidence', 'handoff', 'review', 'gate',
                       'retry', 'objective', 'continuity', 'hold', 'closure', 'assignment reconcile')


def assigned_attempt(role, assigned, attempt):
    """The ticket attempt a caller acts for: a ticket orchestrator always acts for its assigned attempt."""
    if role == 'ticket_orchestrator':
        if attempt and attempt != assigned:
            raise Failure('dispatch_identity', 'Attempt differs from the ticket dispatch')
        return assigned
    return attempt


def delivery_access(data, planning, paths=None):
    """The roots, operations and writes a delivery permits; paths are a factory assignment's own records."""
    writes = {'ticket': planning['path'] if planning else None}
    access = {
        'planning': {'root': data['planning_root'], 'operations': list(PLANNING_OPERATIONS), 'writes': writes},
        'delivery': {'root': data['worktree'], 'operations': list(DELIVERY_OPERATIONS)},
    }
    if paths is not None:
        access['planning']['operations'] += ['assignment inspect-ticket', 'question create']
        access['delivery']['operations'].append('assignment block-ticket')
        access['dispatch'] = paths['dispatch']
        access['feedback_root'] = paths['feedback']
        writes.update(outcome=paths['outcome'], question='question create', feedback=None)
    return access


def require_assigned_record(role, assigned, record):
    """Refuse to initialize a run other than the delivery record a ticket orchestrator was assigned."""
    if (role == 'ticket_orchestrator' or assigned) and (not record or record != assigned):
        raise Failure('dispatch_identity', 'Use run init --record with the assigned delivery record')


def require_pinned_run(data, run, ticket, factory_run):
    """Refuse a pin whose run, ticket or factory run differs from the request."""
    if data['run'] != run or data['ticket'] != ticket:
        raise Failure('invalid_layout', 'Pinned run and ticket must match')
    if factory_run and data['factory_run'] != factory_run:
        raise Failure('invalid_layout', 'Pinned factory run must match')


def require_assigned_owner(assigned, owner):
    """Refuse an owner other than the assigned ticket orchestrator."""
    if assigned != owner:
        raise Failure('dispatch_identity', 'Use the assigned ticket orchestrator as owner')


def initial_ownership(latest):
    """The (attempt, historical) owner records a factory run starts from: the original and, if replaced, the latest."""
    owners = [(1, latest > 1)]
    if latest > 1:
        owners.append((latest, False))
    return owners


def require_successor_pin(adoption, history):
    """Refuse to start an adopted successor without a pinned factory assignment."""
    if adoption and not history:
        raise Failure('invalid_recovery', 'Successor requires a pinned factory assignment')


def require_latest_assignment(attempt, latest):
    """Refuse a handover to any but the latest ticket assignment."""
    if attempt != latest:
        raise Failure('dispatch_identity', 'Use the latest ticket assignment')


def require_advancing(attempt, history):
    """Refuse a handover that does not advance current ownership."""
    if attempt <= history[-1]['attempt']:
        raise Failure('dispatch_identity', 'Replacement attempt must advance current ownership')


def require_replacement_owner(entry, owner, digest):
    """Refuse a handover whose owner or dispatch digest differs from the replacement assignment."""
    if entry['owner'] != owner or entry['sha256'] != digest:
        raise Failure('dispatch_identity', 'Replacement identity, digest or attempt mismatch')


def require_independent(writer, owner, never_launched):
    """Refuse a ticket owner that wrote a launched handoff of its own delivery."""
    if writer == owner and not never_launched():
        raise Failure('review_independence', 'Replacement conflicts with an existing assignment')


def require_brief_writer(opened, name, owner, env, ticket=None):
    """Refuse a brief writer other than the run's owner: the active ticket owner, or the standalone owner.

    ticket is the active ticket on a factory run, whose owner process `require_owner_process` decides.
    """
    role = env.get('SOFTWARE_FACTORY_COMPONENT')
    if opened['factory_run']:
        require_owner_process(env, dict(owner, owner=name), ticket)
    elif (role not in (None, 'factory_orchestrator')
          or env.get('SOFTWARE_FACTORY_WORKER_NAME') not in (None, '', name)
          or any(env.get('SOFTWARE_FACTORY_' + key) not in (None, '', opened[field])
                 for key, field in (('DELIVERY_RECORD', 'record'), ('RUN_ID', 'run'), ('TICKET_ID', 'ticket')))):
        raise Failure('dispatch_identity', 'Expected the standalone run owner')


def require_pinned_brief(brief, opened, body=None):
    """Refuse a brief that does not match the delivery pin, or, when given, has an empty body."""
    if (body is not None and not body.strip()) or any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Brief does not match the delivery pin')


def correction_scope(test_correction, scope, staged):
    """The scope a test correction renews: the named one, or the whole ticket on an unstaged route."""
    if scope is not None and not test_correction:
        raise Failure('invalid_route', 'Use --correction-scope only with --test-correction')
    if test_correction and scope is None and not staged:
        return 'ticket'
    return scope


def require_resumable_brief(fields, record, opened):
    """Refuse a ticket brief that does not match the pinned run."""
    if (fields.get('record') != record or fields.get('run') != opened['run'] or
            fields.get('ticket') != opened['ticket'] or not isinstance(fields.get('rounds'), list)):
        raise Failure('brief_invalid', 'Ticket brief does not match the pinned run')


def assignment_identity(item, dispatch, outcome):
    """Whether a round assignment names its pinned paths, identity and a dispatch digest."""
    assignment, attempt, writer, digest = (item.get(key) for key in ('assignment', 'attempt', 'writer', 'sha256'))
    return not (not isinstance(assignment, str) or not isinstance(writer, str) or type(attempt) is not int or
                item.get('dispatch') != dispatch or item.get('outcome') != outcome or
                not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest))


def owner_assigned(writer, history, never_launched):
    """Refuse a launched handoff assigned to one of the ticket's orchestrators."""
    if orchestrated(history, writer) and not never_launched():
        raise Failure('review_independence', 'Ticket orchestrator assigned to a handoff')


RECOGNIZED_OUTCOMES = ('COMPLETE', 'BLOCKED', 'APPROVED', 'REQUEST_CHANGES')


def accepts_outcome(expected, actual, status, role):
    """Whether a bound original is an accepted producer that later reviews may reference."""
    return expected == actual and status == 'COMPLETE' and role in ('author', 'fixer', 'verifier')


def retry_findings(prerequisite, state):
    """The violation and judgment a resumed run owes a prerequisite's retry budget."""
    violation = judgment = None
    if state['unknown']:
        violation = {'code': 'retry_unknown', 'message': f'Unresolved unknown retry state: {prerequisite}'}
    if state['haltEquivalent']:
        judgment = f'Confirm a materially different action or resolution for {prerequisite}'
    return violation, judgment


# Transfer: whether the writers of a delivery are closed before its ownership moves.

def obstructed(runtime, session):
    """Whether a writer's runtime may still be acting."""
    return runtime in ('working', 'blocked') or (runtime == 'unknown' and bool(session))


def classify_writer(state, runtime, session, settled, *, never_launched=False, instance=None):
    """How a writer stands for transfer: held, released, retired, observed inactive, attested-capable or not launched.

    settled names the runtime states of an agent that finished its turn.
    """
    if never_launched and state == 'legacy':
        return 'not_launched'
    if obstructed(runtime, session):
        return 'held'
    if instance is not None:
        if not (instance == 'live' and runtime in settled
                or instance in ('gone', 'different_boot') and runtime == 'missing'):
            return 'held'
    if state in ('released', 'retired'):
        return state
    if state != 'legacy':
        return 'held'
    if runtime in settled or instance == 'gone':
        return 'observed_inactive'
    if runtime == 'missing' or runtime == 'unknown' and not session:
        return 'legacy_unknown'
    return 'held'


def writers_closed(writers, review_approvals):
    """Whether no writer is held; a review restart can resolve only its approved predecessor, never transfer."""
    return all(state != 'held' and (state != 'legacy_unknown' or dispatch in review_approvals)
               for dispatch, state in writers.items())


def require_blocked_handoff(entry, questions):
    """Refuse a transfer without an accepted BLOCKED handoff and with unresolved questions. questions() lists them."""
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED' or questions():
        raise Failure('execution_held', 'Expected accepted BLOCKED handoff and no unresolved questions')


def require_transferable_delivery(delivery):
    """Refuse a transfer while originals, retries, effects or worker publications are unresolved."""
    if (delivery.get('report_status') != 'BLOCKED' or delivery['violations'] or delivery['pending_retries']):
        raise Failure('execution_held', 'Reconcile all originals, pending retries and external effects')
    for row in delivery['workers']:
        if row['publication'] not in ('accepted', 'retired'):
            raise Failure('execution_held', 'Unresolved worker publication')


def transfer_action(writers):
    """Whether a transfer may proceed, must hold, or needs an owner's legacy attestation."""
    action = 'hold' if 'held' in writers.values() else 'proceed'
    if action == 'proceed' and 'legacy_unknown' in writers.values():
        action = 'request_legacy'
    return action


def handoff_entry(history, attempt):
    """The journal pin of the handoff an attempt transfers."""
    if not 1 <= attempt <= len(history):
        raise Failure('execution_held', 'No current handoff for this attempt')
    return history[attempt - 1]


def owner_entry(history, attempt):
    """The journal pin of the current managed delivery owner."""
    if not history or not attempt or len(history) not in (attempt, attempt + 1):
        raise Failure('execution_held', 'No matching managed delivery owner')
    return history[attempt - 1]


# Legacy attestation: an owner's confirmation that historical writers are inactive.

def require_historical_closure(digests, fields):
    """Refuse a historical launch with neither a settlement nor a verified publication."""
    if 'settlement' not in digests and ('outcome' not in digests or 'orchestrator' not in fields and 'receipt' not in digests):
        raise Failure('legacy_invalid', 'No historical settlement or verified publication')


def legacy_writers(decision):
    """The writers an owner must attest, when a transfer waits only on historical inactivity gaps."""
    if decision['action'] != 'request_legacy':
        raise Failure('legacy_held', 'Only verified historical inactivity gaps can be attested')
    return [d for d, state in decision['writers'].items() if state == 'legacy_unknown']


def require_scheduled_delivery(opened, owner, root):
    """Refuse a legacy decision outside the scheduled delivery and planning owner."""
    if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != root:
        raise Failure('legacy_invalid', 'Use the scheduled delivery and planning owner')


def require_unchanged_request(request, state):
    """Refuse a legacy decision whose inventory or delivery changed since it was requested."""
    if any(request.get(k) != v for k, v in state.items()):
        raise Failure('legacy_stale', 'Historical inventory or delivery changed; request a new decision')


def check_session_header(header, planning, kind, name):
    """Refuse an owner session whose header is not the scheduling owner's original planning session."""
    if (not isinstance(header, dict) or header.get('type') != 'session' or header.get('cwd') != planning
            or not header.get('id') or kind == 'id' and header['id'] != name):
        raise Failure('reset_held', 'Owner session identity changed')


def owner_approval(entries, form, *, field, label, session):
    """The owner's affirmative answer to this exact native ask form, or why there is none.

    Trusts only the native ask call and its matching result in the owner session: a tool argument,
    chat message, copied response or environment flag is not a decision. entries yields
    (raw line, entry) pairs of the session.
    """
    call = approval = None
    for raw, entry in entries:
        try:
            message = entry.get('message', {})  # None: the line is not JSON
        except AttributeError as exc:
            raise Failure('reset_held', 'Reconcile incomplete coordinator session') from exc
        if message.get('role') == 'assistant':
            for part in message.get('content', []):
                if (part.get('type') == 'toolCall' and part.get('name') == 'ask'
                        and part.get('arguments', {}).get('html') == form):
                    if call:
                        raise Failure('reset_held', 'Multiple approval submissions; request a fresh decision')
                    call = part.get('id')
        if not call or message.get('role') != 'toolResult' or message.get('toolCallId') != call:
            continue
        if approval:
            raise Failure('reset_held', 'Conflicting approval results; request a fresh decision')
        answers = (message.get('details') or {}).get('answers') or []
        if (message.get('toolName') != 'ask' or message.get('isError') is not False or len(answers) != 1
                or answers[0].get('name') != field or answers[0].get('answer') != label
                or not any(part.get('type') == 'text' and re.fullmatch(
                    r'User answers:\s*\{\s*"' + field + r'"\s*:\s*"approve"\s*\}\s*', part.get('text', ''))
                           for part in message.get('content', []))):
            raise Failure('reset_denied', 'No affirmative owner decision; keep blocked')
        approval = dict(session=session, call=call, result=hashlib.sha256(raw.rstrip(b'\n')).hexdigest())
    if approval is None:
        raise Failure('approval_required', 'Use the exact returned form in the scheduling owner’s native ask tool')
    return approval


# Continuity: the observed state of a delivery and its ticket.

def delivery_state(pending, violations, coordinator, workers, settled):
    """A delivery's state from its questions, violations, coordinator and workers."""
    if pending or 'effect_unknown' in violations or coordinator == 'blocked' or any(w['state'] == 'blocked' for w in workers):
        return 'blocked'
    if violations - {'outcome_missing', 'incomplete_publication'} or any(w['state'] == 'unknown' for w in workers):
        return 'unknown'
    if any(w.get('action') for w in workers):
        return 'attention'
    if any(w['state'] == 'working' for w in workers):
        return 'waiting'
    if coordinator == 'working':
        return 'working'
    return 'idle' if coordinator in settled else coordinator


def offers_wakes(state, coordinator, workers, settled):
    """Whether workers may keep their wake offers: a settled coordinator's attention, with no worker interrupted or missing."""
    return not (state != 'attention' or coordinator not in settled
                or any(w['state'] in ('interrupted', 'missing') for w in workers))


def ticket_handoff_state(accepted, status):
    """A ticket's state and next action once its outcome is published."""
    if accepted:
        return ('done' if status == 'COMPLETE' else 'blocked'), None
    return 'handoff_ready', 'inspect_ticket_handoff'


def ticket_state(state, coordinator, settled):
    """A ticket's state and next action from its unpublished delivery's state and its coordinator."""
    if state in ('blocked', 'waiting', 'unknown') or coordinator in ('blocked', 'working', 'unknown'):
        return (state if state in ('blocked', 'waiting', 'unknown') else coordinator), None
    if coordinator in (*settled, 'missing'):
        return ('interrupted' if coordinator == 'missing' else 'idle'), 'reconcile_same_pin'
    return 'unknown', None


# Coordination history: the private, append-only archive of a run's coordination originals.

COORDINATION_SCHEMA = 'factory-coordination-v1'


def check_coordination_names(names):
    """Refuse a coordination history with unknown or interrupted event names."""
    for number, name in enumerate(names, 1):
        if not name.startswith(f'{number:08}-') or not re.fullmatch(r'[0-9]{8}-[a-f0-9]{64}\.json', name):
            raise Failure('invalid_archive', 'Unknown or interrupted coordination history')
    return names


def check_coordination_event(event, run):
    """Refuse a coordination event of another schema or run, or with malformed files."""
    if (not isinstance(event, dict) or event.get('schema') != COORDINATION_SCHEMA or event.get('run') != run
            or not isinstance(event.get('action'), str) or not isinstance(event.get('planning_root'), str)
            or not event['planning_root'].startswith('/') or not isinstance(event.get('files'), list)
            or any(not isinstance(item, dict) or not isinstance(item.get('path'), str)
                   or not item['path'].startswith('/') or not isinstance(item.get('sha256'), str)
                   or not re.fullmatch('[0-9a-f]{64}', item['sha256']) for item in event['files'])):
        raise Failure('invalid_archive', 'Unknown or malformed coordination event')
    return event


def require_coordinator(env):
    """Refuse coordination history to anyone but the coordinator or workspace owner."""
    if (env.get('SOFTWARE_FACTORY_COMPONENT') not in (None, '', 'factory_orchestrator')
            or env.get('SOFTWARE_FACTORY_WORKER_NAME') or env.get('SOFTWARE_FACTORY_DELIVERY_RECORD')):
        raise Failure('dispatch_identity', 'Only the coordinator or workspace owner may inspect coordination history')


# Recovery: retiring an orphaned attempt and adopting its successor.

RECOVERY_STEPS = {'hold': 'held', 'refresh': 'held', 'preserve': 'preserved', 'retire': 'retired',
                  'adopt': 'adopted', 'reauthorize': 'adopted'}
NEXT_RECOVERY = {None: 'held', 'held': 'preserved', 'preserved': 'retired', 'retired': 'adopted', 'adopted': 'held'}


def recovery_event_valid(event, state, previous, name, digest, number, ticket):
    """Whether a recovery event legally follows the state before it in the immutable ledger."""
    stage = event['state']
    refresh = event.get('refresh_of')
    renewed = event.get('reauthorizes')
    return not (name != f'{number:06}-{digest}.json' or event['previous'] != previous
                or event['source']['ticket'] != ticket
                or refresh and (stage != 'held' or refresh != previous or state['state'] == 'adopted'
                                or event['source']['run'] != state['source']['run'])
                or renewed and (stage != 'adopted' or renewed != previous or state['state'] != 'adopted'
                                or event['successor'] != state['successor'])
                or not refresh and not renewed and stage != NEXT_RECOVERY[state and state['state']]
                or not refresh and stage == 'held' and state and event['source']['run'] != state['successor']
                or stage != 'held' and event['source'] != state['source']
                or stage in ('retired', 'adopted') and event['snapshot'] != state['snapshot'])


def successor_eligible(state, root, run):
    """Whether a run is the adopted successor of an orphan in this planning checkout."""
    return (state['state'] == 'adopted' and state['successor'] == run
            and state['planning_root'] == root)


def require_successor(state, root, run, *, standalone, reuses_worktree):
    """Refuse delivery of a recovered ticket to anyone but its authorized successor in a new worktree.

    reuses_worktree() says whether the delivery checkout is the orphan's own.
    """
    if standalone or not successor_eligible(state, root, run) or reuses_worktree():
        raise Failure('recovery_hold', 'Only the authorized successor may deliver in a new worktree')


def recovery_authorization(authorized_by, reason):
    """The authorizer and basis a recovery decision records."""
    if not authorized_by.strip() or not reason.strip():
        raise Failure('authorization_required', 'Identify the authorizer and the basis for this decision')
    return dict(authorized_by=authorized_by, reason=reason)


def require_ready_successor(facts):
    """Refuse a successor without a committed Ready ticket and a confirmed intake."""
    if facts['status'] != 'Ready' or not facts['confirmed'] or not facts['planning_verified']:
        raise Failure('invalid_recovery', 'Successor needs a committed Ready ticket and confirmed intake')


def require_initial_successor(fields, run, ticket):
    """Refuse a successor start without its initial assignment."""
    if (fields.get('run'), fields.get('ticket'), fields.get('attempt')) != (run, ticket, 1):
        raise Failure('invalid_recovery', 'Missing initial successor assignment')


def holds_extend(prior, live, hashes, holds):
    """Whether the live hold ledger extends the recorded one and keeps every recorded attempt's effects."""
    if hashes[:len(prior)] != prior:
        return False
    effects = {item.get('attempt'): item.get('effects') for item in live}
    return all(old.get('attempt') and effects.get(old['attempt']) == old.get('effects')
               for old in holds)


def require_resolved_holds(source):
    """Refuse to retire an orphan with unresolved external effects."""
    if any(item['state'] != 'resolved' for item in source['holds']):
        raise Failure('recovery_hold', 'Unresolved external effects cannot be cleared by retirement')


def require_orphan_pin(pin, delivery, source):
    """Refuse an archived delivery locator that conflicts with the orphan's worktree."""
    if (pin.get('delivery_root') != delivery or pin.get('run') != source['run']
            or pin.get('ticket') != source['ticket']):
        raise Failure('invalid_recovery', 'Archived delivery locator conflicts with this worktree')


def require_bound_adoption(fields, state):
    """Refuse a dispatch that does not bind the ticket's current adoption decision."""
    if fields.get('recovery') != (state and state.get('adoption', state['digest'])):
        raise Failure('invalid_recovery', 'Dispatch must bind the original adoption decision')


def require_new_run(successor, orphan):
    """Refuse a successor that reuses the orphan's run ID."""
    if successor == orphan:
        raise Failure('invalid_recovery', 'Do not reuse the orphan run ID')


def recovery_step(action, state, source, *, orphan, successor, root, previous=None, authorized_by=None, reason=None,
                  snapshot=None, writers_inactive=False, effects_cleared=False, extends):
    """The next recovery decision's fields and whether it retries the recorded one, or why it is refused.

    extends() says whether the source's hold ledger extends the recorded one.
    """
    target = RECOVERY_STEPS[action]
    if not source or source['run'] != orphan:
        raise Failure('invalid_recovery', 'Expected this ticket’s current orphan run')
    retry = state and state['state'] == target
    fields = dict(state=target, source=source)
    if action == 'refresh':
        fields.update(recovery_authorization(authorized_by, reason), refresh_of=previous)
        retry = retry and state.get('refresh_of') == previous
        if not retry and (not state or state['digest'] != previous or state['state'] == 'adopted'
                          or any(source[k] != state['source'][k] for k in ('run', 'record', 'worktree'))
                          or not extends()):
            raise Failure('invalid_recovery', 'Refresh must retain the current orphan identity and effect history')
    elif action == 'reauthorize':
        if state['state'] != 'adopted' or not successor_eligible(state, root, successor):
            raise Failure('invalid_recovery', 'Only the same successor can renew planning authority')
        retry = state.get('reauthorizes') == previous
        if not retry and state['digest'] != previous:
            raise Failure('invalid_recovery', 'Renew the current planning decision only')
        fields.update(reauthorizes=previous, adoption=state.get('adoption', state['digest']))
    elif target == 'held' and not retry:
        if state and (state['state'] != 'adopted' or state['successor'] != orphan):
            raise Failure('recovery_hold', 'Resolve the previously recorded orphan first')
    elif (not state or state['source'] != source or not retry and NEXT_RECOVERY[state['state']] != target):
        raise Failure('invalid_recovery', 'Unexpected recovery step or changed source; inspect the retained state')
    if target in ('retired', 'adopted'):
        if snapshot != state['snapshot']:
            raise Failure('invalid_recovery', 'Decision must name the exact preserved snapshot')
        fields.update(recovery_authorization(authorized_by, reason), archive=state['archive'], snapshot=snapshot)
        if target == 'retired':
            if not writers_inactive or not effects_cleared:
                raise Failure('authorization_required', 'Confirm writer inactivity and independently reconciled effects')
            fields.update(writers_inactive=True, effects_cleared=True)
        else:
            fields.update(successor=successor, planning_root=root)
    return fields, retry


def require_same_retry(state, fields):
    """Refuse a retried recovery decision that conflicts with the recorded one."""
    if any(state.get(k) != value for k, value in fields.items()):
        raise Failure('invalid_recovery', 'Conflicting retry of a recorded decision')


SECRET_NAMES = frozenset({'.git', '.sdlc', '.software-factory', '.omp', '.agents', '.aws', '.ssh', '.npmrc', '.netrc',
                          '.pypirc', '.git-credentials', 'id_rsa', 'id_ed25519'})


def excluded(parts):
    """Whether a path, by its parts, is factory state or a likely secret that preservation never copies."""
    for part in parts:
        name = part.lower()
        if (name in SECRET_NAMES or
                name.startswith(('.env', 'secret', 'credential')) or
                name.endswith(('.env', '.pem', '.key', '.p12', '.pfx'))):
            return True
    return False


# Closure: the manifest that binds the final decisions, revision and checks.

def closure_failure(message):
    """The Failure a closure that does not bind its delivery raises."""
    return Failure('invalid_closure', message)


def closure_route_mode(route):
    """The closure mode a route selects: checklist, or its review mode."""
    return 'checklist' if route['checklist'] else route['mode']


def final_decisions(mode, staged, docs):
    """The final implementation decision a closure binds and the last decision it requires."""
    final = ('code', 'cumulative' if staged else 'ticket') if mode == 'full' else ('final', 'ticket')
    last = ('documentation', 'ticket') if docs else final
    return final, last


def closure_requirements(data, routes):
    """The review mode a closure binds, once its flags fit its mode and the active route."""
    mode = data.get('mode')
    review_mode = data.get('review_mode') if mode == 'checklist' else mode
    if review_mode not in ('light', 'full'):
        raise closure_failure('Expected light, full or checklist with review_mode')
    for flag in ('replay_required', 'staged', 'architecture_drift', 'test_correction'):
        if type(data.get(flag)) is not bool:
            raise closure_failure(f'{flag} must be explicitly true or false')
    docs = data.get('docs_required', False)
    if type(docs) is not bool or (mode != 'full' and (docs or data['staged'] or data['architecture_drift'])):
        raise closure_failure('Staging, architecture drift and separate documentation require full delivery')
    active = routes[-1] if routes else {}
    if (active.get('docs_required') is not docs or active.get('staged') is not data['staged'] or
            active.get('replay_required') is not data['replay_required']):
        raise closure_failure('Closure requirements differ from the active route')
    return review_mode


def required_checks(data):
    """The verification checks a closure must pass."""
    required = {'setup', 'behavior'}
    if data['replay_required']:
        required.add('replay')
    if data.get('mode') != 'checklist':
        required.add('baseline')
    return required


def require_baseline_classification(data):
    """Refuse an implementation baseline that is neither red nor existing (or not applicable when staged)."""
    if data.get('baseline') not in ('red', 'existing') and not (data['staged'] and data.get('baseline') == 'not_applicable'):
        raise closure_failure('Invalid implementation baseline classification')


def verified_rounds(selected, current, final):
    """The selected rounds, each checked to be the current reviewed original of its decision."""
    if selected.keys() != current.keys() or final not in current:
        raise closure_failure('Expected exactly the current required decisions')
    verified = []
    for key, fields in current.items():
        entry = selected[key]
        inspection = fields['inspection']
        inputs = inspection['inputs']
        if (entry['path'] != fields['path'] or entry.get('manifest') != fields['manifest'] or
                entry.get('binding') != fields['binding']):
            raise closure_failure('Selected round is not the current reviewed original')
        if key[0] in ('code', 'final') and entry.get('revision') != inputs['revision']:
            raise closure_failure('Round revision differs from the reviewed content')
        verified.append({**entry, 'gate': key[0], 'scope': key[1], 'inspection': inspection})
    return verified


def approved_matrix(data, current, final, baseline):
    """The approved test matrix of an unstaged full delivery, once the final review binds the baseline."""
    mode = data.get('mode')
    inputs = current[final]['inspection']['inputs']
    if mode != 'checklist' and inputs.get('baseline_revision') != baseline:
        raise closure_failure('Final review must bind the implementation baseline')
    if mode == 'full' and not data['staged']:
        matrix = current['tests', 'ticket']['inspection']['inputs']
        if matrix['baseline_revision'] != baseline or matrix['proof']['baseline'] != data['baseline']:
            raise closure_failure('Approved test baseline differs from final verification')
        return matrix
    return None


def check_closure_checks(checks, *, baseline, revision, evidence, final, current, matrix, required, matches_baseline):
    """Refuse checks that did not pass on their revision with the current candidate's reviewed evidence.

    matches_baseline(digest) says whether baseline evidence belongs to the baseline revision.
    """
    names = set()
    if not isinstance(checks, list):
        raise closure_failure('Expected final verification checks')
    for check in checks:
        if (not isinstance(check, dict) or not isinstance(check.get('name'), str) or not check['name'].strip() or
                check.get('status') != 'passed' or check.get('revision') != (baseline if check['name'] == 'baseline' else revision)
                or not isinstance(check.get('evidence'), str) or check['evidence'] not in evidence):
            raise closure_failure('Each check must pass on the specified revision with reviewed evidence')
        if check['name'] == 'baseline':
            if not matches_baseline(evidence[check['evidence']]):
                raise closure_failure('Baseline evidence belongs to a different revision')
        else:
            eligible = 'green' if check['name'] in ('setup', 'behavior') else 'candidate_evidence'
            if check['evidence'] not in current[final][eligible]:
                raise closure_failure(f"{check['name']} must cite the current candidate’s verification evidence")
        if (check['name'] == 'baseline' and final == ('code', 'ticket') and current[final]['test_boundary']
                and check['evidence'] != matrix['proof']['baseline_evidence']
                and check['evidence'] not in current[final]['green']):
            raise closure_failure('Use the corrected matrix baseline or a current combined verification observation')
        names.add(check['name'])
    if not required <= names:
        raise closure_failure('Missing required verification checks')


def check_slice_proofs(data, current, baseline):
    """Refuse a staged closure whose slice proofs differ from the reviewed baseline and GREEN observations."""
    slices = current[('tests', 'plan')]['inspection']['inputs']['slices']
    proofs = data.get('slice_proofs')
    if data.get('slices') != slices or not isinstance(proofs, dict) or set(proofs) != set(slices):
        raise closure_failure('Closure must cover the approved slice plan')
    previous = baseline
    for scope in slices:
        tests = current[('tests', scope)]['inspection']['inputs']
        code = current[('code', scope)]['inspection']['inputs']
        if tests['revision'] != previous or proofs[scope] != {**tests['proof'], **code['proof'],
                                                            'baseline_revision': previous, 'revision': code['revision']}:
            raise closure_failure('Slice proof differs from the reviewed baseline and GREEN observations')
        previous = code['revision']


def check_renewal_flags(data, renewals):
    """Refuse drift and correction flags that differ from the recorded renewal history."""
    for flag in ('architecture_drift', 'test_correction'):
        if data[flag] != any(event[flag] for event in renewals):
            raise closure_failure('Drift and correction must match the recorded renewal history')


def closure_manifest(record, ticket, route, renewals, current, passed, baseline):
    """The closure manifest that binds the current decisions, revision, route and passed checks."""
    mode = closure_route_mode(route)
    final, _ = final_decisions(mode, route['staged'], route['docs_required'])
    inputs = {key: entry['inspection']['inputs'] for key, entry in current.items()}
    revision = inputs[final]['revision']
    rounds = []
    for key, entry in current.items():
        item = {name: entry[name] for name in ('path', 'manifest', 'binding')}
        if key[0] in ('code', 'final'):
            item['revision'] = inputs[key]['revision']
        rounds.append(item)
    data = dict(record=record, ticket=ticket, revision=revision, mode=mode, rounds=rounds)
    for key in ('staged', 'replay_required', 'docs_required'):
        data[key] = route[key]
    for key in ('architecture_drift', 'test_correction'):
        data[key] = any(event[key] for event in renewals)
    data['superseded_rounds'] = [{'path': ref['path'], 'binding': ref['binding']}
                                 for event in renewals for ref in event['decisions']]
    if mode == 'checklist':
        data['review_mode'] = route['mode']
    else:
        data['baseline_revision'] = inputs[final].get('baseline_revision')
        if route['staged']:
            slices = data['slices'] = inputs['tests', 'plan']['slices']
            data['slice_proofs'] = {}
            for scope in slices:
                tests, code = inputs['tests', scope], inputs['code', scope]
                data['slice_proofs'][scope] = {**tests['proof'], **code['proof'],
                                               'baseline_revision': tests['revision'], 'revision': code['revision']}
            data['baseline'] = inputs['tests', slices[0]]['proof']['baseline']
        elif mode == 'full':
            data['baseline'] = inputs['tests', 'ticket']['proof']['baseline']
        else:
            data['baseline'] = inputs[final].get('proof', {}).get('baseline') or baseline
    if baseline and data.get('baseline') != baseline:
        raise closure_failure('Baseline differs from the approved decision')
    data['checks'] = [dict(name=name, evidence=path, status='passed',
                           revision=data.get('baseline_revision') if name == 'baseline' else revision)
                      for name, path in passed]
    return data


def require_closure_report(report, revision, checks, digest):
    """Refuse a closure the current COMPLETE verification report does not bind."""
    if (not report or report['status'] != 'COMPLETE' or report.get('revision') != revision or
            report.get('checks') != checks or report.get('closure_sha256') != digest):
        raise closure_failure('Current completed verification report must bind this closure, revision and checks')


def require_narrative(body):
    """Refuse a verification narrative that is not a valid note body (`require_markdown`, ADR-014)."""
    require_markdown(body, 'Supply a verification narrative without frontmatter', 'invalid_closure')


def reuses_report(previous, digest, owner, links, rounds):
    """Whether the current report already is this owner's COMPLETE report for this closure, to republish in place."""
    return bool(previous and previous.get('closure_sha256') == digest and previous['writer'] == owner['owner']
                and previous['status'] == 'COMPLETE' and len(links) > owner['after_reports']
                and links[-1]['after_rounds'] == rounds)


# Upgrade: restarting the original ticket session on a new factory build (cli/upgrade.py).
#
# The upgrade history is a chain of startup reservations, each with an optional startup receipt and,
# last, the one committed prompt. Runtime observations a command makes only on the branch that needs
# them are callables, so it reads no more than before.

def upgrade_held(reason):
    """The Failure an upgrade that cannot proceed raises."""
    return Failure('upgrade_held', reason)


def check_upgrade_reservation(reservation, previous, binding, valid_pane):
    """Refuse a startup reservation that does not follow `previous`, bind the execution, or name a build, session and pane.

    `valid_pane(pane)` says whether a pane id is a Herdr pane.
    """
    if not (reservation.get('previous') == previous and binding.items() <= reservation.items()
            and isinstance(reservation.get('build'), str) and reservation['build'].startswith('sha256:')
            and isinstance(reservation.get('session'), dict) and reservation['session'].get('id')
            and isinstance(reservation.get('pane'), str) and valid_pane(reservation['pane'])):
        raise upgrade_held('Conflicting startup reservation')


def check_upgrade_receipt(receipt, digest, reservation):
    """Refuse a startup receipt that does not acknowledge its reservation's digest, pane, build and session."""
    if not (receipt.get('upgrade_sha256') == digest and receipt.get('pane') == reservation['pane']
            and receipt.get('build') == reservation.get('build') and receipt.get('instance')
            and isinstance(receipt.get('session'), dict) and isinstance(receipt['session'].get('path'), str)
            and reservation['session'].items() <= receipt['session'].items()):
        raise upgrade_held('Conflicting startup receipt')


def check_upgrade_prompt(remaining, receipt, receipt_sha256, prompt):
    """Refuse a prompt that is not the last original, after a receipt, committing exactly that receipt.

    `prompt()` reads the prompt record.
    """
    if not (not remaining and receipt and prompt() == {'started_sha256': receipt_sha256}):
        raise upgrade_held('Conflicting or uncertain upgrade prompt')


def require_current_build(reservation, build):
    """Refuse an upgrade host reserved for another factory build than this one."""
    if reservation['build'] != build:
        raise upgrade_held('Upgrade host belongs to another factory build')


def require_upgrade_host(current, token, instance):
    """Refuse a process other than the acknowledged upgraded host: the prompted reservation and its instance."""
    if (not current or not current.sent or current.digest != token
            or current.receipt.get('instance') != instance):
        raise Failure('execution_stale', 'Only the acknowledged upgraded ticket host may continue')


def require_upgraded_session(pane, located, status, settled):
    """Refuse an upgraded host whose pane is not the unique located session, settled or working."""
    if pane != located or status not in (*settled, 'working'):
        raise Failure('execution_stale', 'Reconcile the unique upgraded ticket session before continuing')


def require_attachable(current, component_name, token, instance, root, worktree, session, *, caller, matches):
    """Refuse attaching a startup host other than the reserved one, or a second time.

    A startup receipt alone is not writer authority: the scheduler must still rediscover the host and
    commit the single prompt. `caller()` is the calling pane; `matches()` whether the transcript is the session's.
    """
    if not (current and not current.receipt and component_name == 'ticket_orchestrator'
            and current.digest == token and instance
            and current.reservation['pane'] == caller() and root == worktree
            and current.reservation['session'].items() <= session.items() and matches()):
        raise upgrade_held('Wrong or duplicate upgraded native host')


def upgrade_receipt(current, session, instance):
    """The startup receipt an attached host publishes for its reservation."""
    return dict(upgrade_sha256=current.digest, pane=current.reservation['pane'], session=session,
                instance=instance, build=current.reservation['build'])


def require_native_owner(owner):
    """Refuse an upgrade scheduled by a pane-only owner rather than the native scheduling session."""
    if not (owner.get('session_id') or owner.get('session')):
        raise upgrade_held('Expected the native scheduling session, not a pane-only owner')


def require_upgrade_pin(history, dispatch):
    """Refuse upgrading a dispatch that is not the ticket's latest unaccepted journal pin."""
    if not (history and history[-1].get('dispatch') == dispatch and 'handoff' not in history[-1]):
        raise upgrade_held('Expected the latest unaccepted scheduling pin')


def require_original_host(session, build, matches):
    """Refuse an upgrade without the original launch host, an identified build and a matching OMP transcript.

    `build()` is this factory's build; `matches()` says whether the session's recorded transcript is still
    the session's.
    """
    if not (session and 'id' in session and build() != 'unknown'):
        raise upgrade_held('Expected the original launch host and an identified factory build')
    try:
        valid = str(UUID(session['id'])) == session['id']
    except ValueError:
        valid = False
    if not (valid and ('path' not in session or matches())):
        raise upgrade_held('Missing or conflicting original OMP transcript')


def upgrade_hold(current, status):
    """What an upgrade does before reconciling the delivery: (action, reason), or None to go on."""
    if current and current.sent:
        return 'reconcile_prompt', 'Prompt committed, delivery uncertain; inspect the original session, never repeat it'
    if status in ('working', 'blocked'):
        return 'wait', 'Original session is still active'
    return None


def require_upgradable_delivery(delivery):
    """Refuse an upgrade while the delivery has questions, or violations other than its missing outcome."""
    if not (not delivery.get('questions') and 'violations' in delivery
            and not any(v['code'] != 'outcome_missing' for v in delivery['violations'])):
        raise upgrade_held('Reconcile the delivery originals, questions and effects')


def upgrade_action(current, status, settled, panes):
    """What an upgrade of a reconciled, inactive delivery does: (action, reason).

    'stop_required' for an idle original never restarted, 'prompt' for an acknowledged startup, and
    'resume' once the previous session and any pending startup are gone. `panes` are the live panes.
    """
    if not current and status in settled:
        return 'stop_required', 'Have the operator stop only this verified idle session, then recheck'
    if current and current.receipt and status in settled:
        return 'prompt', None
    if not (status == 'missing' and (not current or current.reservation['pane'] not in panes)):
        raise upgrade_held('Cannot prove the previous session and any pending startup are gone')
    return 'resume', None


def require_prompt_target(current, pane, status, locate):
    """Refuse prompting unless the acknowledged startup is the located session in its reserved pane.

    `locate()` is the (status, pane) of the receipt's session.
    """
    if not (pane == current.receipt['pane'] and locate() == (status, pane)):
        raise upgrade_held('Reconcile the changed upgraded session before prompting')


def require_startup_pane(pane, panes, agents, shell_only):
    """Refuse a startup pane that is not live, runs an agent, or holds more than a shell.

    `shell_only()` says whether the pane holds only a shell.
    """
    if not (pane in panes and pane not in agents and shell_only()):
        raise upgrade_held('Expected an unused startup pane')


def upgrade_reservation(binding, build, session, pane, current):
    """The next startup reservation and its file suffix: the first has none, later ones count up from 2."""
    reservation = dict(binding, build=build, session=session, pane=pane,
                       previous=current.digest if current else None)
    return (f'.{current.index + 1}' if current else ''), reservation
