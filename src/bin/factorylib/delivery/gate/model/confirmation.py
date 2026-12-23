"""Owner confirmation that a historical reviewer is inactive."""
import re

from ....core import Failure

# The decision fields an owner's confirmation binds.
APPROVAL_FIELDS = ('restart_from', 'preceding_verdict_digest', 'preceding_reservation_digest',
                   'host_digest', 'settlement_digest', 'previous_dispatch', 'session', 'audit_digest')


def approval_state(decision):
    """The part of a request-for-decision route an owner's confirmation binds; a lost settlement is bound as None."""
    return {k: decision.get(k) if k == 'settlement_digest' else decision[k] for k in APPROVAL_FIELDS}


def check_request_key(key):
    """Refuse a reviewer request key that is not a request digest."""
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise Failure('review_invalid', 'Expected the original reviewer request digest')


def check_request(request, binding, session=None):
    """Refuse a reviewer request whose binding, or owner session when given, has changed."""
    if request['binding'] != binding or session is not None and request['session'] != session:
        raise Failure('review_stale', 'Reviewer evidence or owner changed; reconcile before requesting again')


def check_decider(opened, owner, root):
    """Refuse an inactivity decision from other than the current planning owner and delivery."""
    if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != root:
        raise Failure('review_invalid', 'Use the current planning owner and delivery')


def check_inactivity_eligible(decision):
    """Refuse an inactivity decision unless the route awaits confirmation of a settled historical reviewer."""
    if decision['action'] != 'request_decision':
        raise Failure('review_held', 'Only a settled historical reviewer awaiting confirmation is eligible')
