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
    return bool(review.get('route') or review.get('rejected') or review.get('disputeBound') or stale
                or review['next']['action'] == 'exhausted')


def blockage_rows(objectives, reviews, *, closure=False):
    """Every objective and deciding review, with its next action and whether it permits blocking the ticket.

    An objective whose only action is review waits for a review: the review's own row decides it.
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
        verify = objective.get('verifyRetained')
        if verify and verify['eligible']:
            rows.append(_verification_row(objective['prerequisite'], verify))
            continue
        rows.append(dict(kind='objective', target=objective['prerequisite'], action=', '.join(objective['actions']),
                         actor='owner' if objective['canBlock'] else 'coordinator', canBlock=objective['canBlock'],
                         reason=f"Objective {objective['prerequisite']} offers {', '.join(objective['actions'])}",
                         command=['objective', 'inspect', 'RECORD', objective['prerequisite']]))
    return rows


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
                   'ASSIGNMENT', '--attempt', 'N', '--writer', 'WRITER', '--body', 'BODY', '--verify-retained',
                   '--check', 'FILE']
    return dict(kind='objective', target=prerequisite, action=action, actor='coordinator', canBlock=False,
                reason=f"Objective {prerequisite} can verify the retained candidate {verify['revision']}: "
                       f"{verify['reason']}", command=command)


def check_blockable(objectives, holds, reviews, decision=None, *, closure=False):
    """Refuse to block the ticket unless every objective and pending review has reached a safe stop.

    reviews() lists the review statuses (ADR-016). The refusal names every row that does not permit
    blocking, with its action; a block that rests on an escalation must name the missing decision.
    """
    if effects_unknown(holds):
        return  # ADR-005: a safe stop; the hold itself records why.
    rows = blockage_rows(objectives, reviews(), closure=closure)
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
