"""Blockage: may this ticket be blocked now, and otherwise what is its next action."""
from ....core import Failure
from .holds import effects_unknown


def bears_on_blockage(review, *, closure=False):
    """Whether a pending review decides blockage: a contextual route, a rejection, a dispute bound reached on the
    decision, an exhausted review budget or an attempt held from an earlier round (ADR-035).

    A review that only waits for its seats is ordinary progress, as before ADR-017. A closure report never
    requires a disposition, so there an ordinary untriaged rejection does not decide it; a dispute bound or a held
    attempt still does.
    """
    stale = any(((budget or {}).get('retry') or {}).get('staleAttempt') for budget in (review.get('budgets') or {}).values())
    if closure and review.get('rejected') and review.get('disposition') is None and not review.get('route') \
            and not review.get('disputeBound') and not stale:
        return False
    # A ruling that asks for changes or for the owner, and a decision at its limit, stop their review (ADR-051).
    ruled = (review.get('rejection') or {}).get('ruled')
    return bool(review.get('route') or review.get('rejected') or ruled or review.get('disputeBound') or stale
                or review['next']['action'] == 'exhausted')


def awaited_review(objective, reviews, route):
    """The pending review an objective waits on before it can dispatch again, or None (#185).

    An objective whose every next action starts another producer dispatch, or asks the owner instead (dispatches, as
    objective_decision decides it), and whose budget holds no attempt, can run only once dispatch admission admits it.
    route says, for its decision, the first earlier decision admission refuses on and whether a pending review can
    satisfy it (GateRound's unsatisfied_predecessor); the objective waits on that review. Nothing waits when route is
    None, nor on a decision no review can satisfy now: its own work comes first.

    reviews: one status per decision whose latest round is a review round that is not approved.
    """
    if (not route or objective['canBlock'] or not objective.get('dispatches')
            or (objective.get('retry') or {}).get('held')):
        return None
    found = route.get((objective['gate'], objective['scope']))
    if not found or not found[1]:
        return None
    return next((review for review in reviews if (review['gate'], review['scope']) == found[0]), None)


def waiting_objectives(objectives, reviews, route):
    """The objectives with waitsFor: the decision each waits on (awaited_review), or None. objective inspect reports
    it, and blockage_rows decides by the same answer."""
    return [dict(objective, waitsFor=_decision(awaited_review(objective, reviews, route))) for objective in objectives]


def _decision(review):
    return review and {key: review[key] for key in ('gate', 'scope', 'round')}


def blockage_rows(objectives, reviews, *, closure=False, route=None):
    """Every objective and deciding review, with its next action and whether it permits blocking the ticket.

    An objective whose only action is review waits for a review: the review's own row decides it. One that waits on
    an earlier decision's review (awaited_review) takes that review's next action and whether it permits blocking:
    it can do nothing before that decision is approved.
    """
    rows = []
    for review in reviews:
        if not bears_on_blockage(review, closure=closure):
            continue
        step = review['next']
        rows.append(dict(kind='review', target=f"{review['gate']}/{review['scope']} {review['round']}",
                         action=step['action'], actor=step['actor'], canBlock=step['canBlock'],
                         reason=step['reason'], command=step['command']))
    for objective in objectives:
        if objective['actions'] == ['review'] and not objective['canBlock']:
            continue
        awaited = awaited_review(objective, reviews, route)
        if awaited:
            rows.append(_waiting_row(objective['prerequisite'], awaited))
            continue
        verify = objective.get('verifyRetained')
        if verify and verify['eligible']:
            rows.append(_verification_row(objective['prerequisite'], verify))
            continue
        rows.append(dict(kind='objective', target=objective['prerequisite'], action=', '.join(objective['actions']),
                         actor='owner' if objective['canBlock'] else 'coordinator', canBlock=objective['canBlock'],
                         reason=f"Objective {objective['prerequisite']} offers {', '.join(objective['actions'])}",
                         command=['objective', 'inspect', 'RECORD', objective['prerequisite']]))
    return rows


def _waiting_row(prerequisite, review):
    """An objective that waits on an earlier decision's review stops where that review stops (#185)."""
    step, decision = review['next'], f"{review['gate']}/{review['scope']}"
    return dict(kind='objective', target=prerequisite, action=f'waits for {decision}', actor=step['actor'],
                canBlock=step['canBlock'], command=step['command'],
                reason=f"Objective {prerequisite} dispatches nothing until {decision} is approved on its latest round "
                       f"{review['round']}: {step['reason']}")


def _verification_row(prerequisite, verify):
    """An objective that may verify its retained candidate is not stopped: its row names the route (#71 EP-048).

    An admitted verification is never exhausted (admit_verification holds an exhausted objective), so the
    row never permits blocking.
    """
    if verify['requires'] == 'strategy':
        action = 'strategy, verify_retained'
        command = ['retry', 'record', 'RECORD', prerequisite, '--assignment', 'ASSIGNMENT', '--attempt', 'N',
                   '--disposition', 'strategy', '--reason', 'REASON', '--expected', 'EXPECTED']
    else:
        action = 'verify_retained'
        command = ['dispatch', 'prepare', 'ROUND', 'author', '--prerequisite', prerequisite, '--assignment',
                   'ASSIGNMENT', '--attempt', 'N', '--body', 'BODY', '--verify-retained',
                   '--check', 'FILE']
    return dict(kind='objective', target=prerequisite, action=action, actor='coordinator', canBlock=False,
                reason=f"Objective {prerequisite} can verify the retained candidate {verify['revision']}: "
                       f"{verify['reason']}", command=command)


def check_blockable(objectives, holds, reviews, decision=None, *, closure=False, route=lambda listed: None):
    """Refuse to block the ticket unless every objective and pending review has reached a safe stop.

    reviews() lists the review statuses (ADR-016), and route(listed) what awaited_review reads of the active route. The
    refusal names every row that does not permit blocking, with its action; a block that rests on an escalation must
    name the missing decision.
    """
    if effects_unknown(holds):
        return  # ADR-005: a safe stop; the hold itself records why.
    listed = reviews()
    # Work a review made necessary again is offered, not owed by this objective: another worker of the decision may take
    # it, or it may wait on a decision that is being corrected. The review and the other objectives decide (ADR-049).
    objectives = [o for o in objectives if not o.get('resolvedProgress')]
    rows = blockage_rows(objectives, listed, closure=closure, route=route(listed))
    held = [row for row in rows if not row['canBlock']]
    if held:
        code = 'review_recovery' if any(row['kind'] == 'review' for row in held) else 'recovery_required'
        names = '; '.join(f"{row['kind']} {row['target']}: {row['action']}" for row in held)
        raise Failure(code, f'Worker stop is not ticket blockage; pursue the next action of each: {names}',
                      {'rows': held})
    if rows and (not isinstance(decision, str) or not decision.strip()):
        names = '; '.join(f"{row['kind']} {row['target']}: {row['action']}" for row in rows)
        raise Failure('decision_required', f'Name the missing decision or condition for safe resumption with --decision ({names})',
                      {'rows': rows})


def delivery_next(objectives, reviews):
    """The delivery's next action: the first pending review's, else the first objective's, else None."""
    if reviews:
        return {key: reviews[0]['next'][key] for key in ('action', 'actor', 'canBlock', 'reason', 'command')}
    rows = blockage_rows(objectives, ())
    if not rows:
        return None
    return {key: rows[0][key] for key in ('action', 'actor', 'canBlock', 'reason', 'command')}
