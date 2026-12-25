"""The owner-approved renewal of an exhausted budget: its request, its binding, and the reset event."""
import re

from ...core import Failure
from ...planning import attributed
from ..assignment import REVIEW_LANES
from .model import contextual_lane


RESET_BINDING = ('prerequisite', 'assignment', 'attempt', 'round', 'blocked_outcome_sha256')


def check_request_key(key):
    """Whether key has the form of a reset request digest."""
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise Failure('reset_invalid', 'Use the digest returned by reset-request')


def check_request_digest(digest, key):
    """Whether a stored reset request still has the digest it is filed under."""
    if digest != key:
        raise Failure('reset_invalid', 'Retry request changed')


# What a reset of a review lane also binds (#185): the lane, and capability when its capability slot cannot reach its
# continuing original reviewer.
LANE_BINDING = ('lane', 'capability')


def reset_binding(data):
    """The fields of a reset request that its reset record must repeat."""
    return {key: data[key] for key in (*RESET_BINDING, *LANE_BINDING) if key in RESET_BINDING or key in data}


def check_reset_event(event, request, ledger, delivery_root):
    """Whether a reset record matches its request, the digest of the ledger before it and its delivery root."""
    approval = event.get('approval')
    if (request['ledger'] != ledger or request['delivery_root'] != delivery_root
            or any(event.get(k) != v for k, v in reset_binding(request).items())
            or any(event.get(k) != request.get(k) for k in LANE_BINDING)
            or not isinstance(approval, dict) or approval.get('session') != request['session']
            or not attributed(approval, request)
            or not approval.get('call') or not re.fullmatch('[a-f0-9]{64}', str(approval.get('result')))):
        raise Failure('retry_invalid', 'Reset does not match its request and prior ledger')


def check_reset_scope(opened, owner, planning_root):
    """Whether the opened delivery is the scheduled one, opened from its planning checkout."""
    if opened['factory_run'] != owner['factory_run'] or opened['planning_root'] != planning_root:
        raise Failure('reset_held', 'Use the current scheduled delivery in its planning checkout')


def applied_reset(records, request):
    """The reset record already applied for this request, or None."""
    for event in records:
        if event.get('disposition') == 'reset' and event['request'] == request:
            return event
    return None


def reset_pin(history):
    """The current journal entry of the ticket a reset renews."""
    if not history:
        raise Failure('reset_held', 'No current journal pin')
    return history[-1]


def check_reset_handoff(entry):
    """Whether the pinned journal entry has accepted a blocked handoff, which a reset requires."""
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED':
        raise Failure('reset_held', 'Accept and reconcile the current blocked handoff first')


_HELD = 'Only a single demonstrated exhausted objective or review lane may be renewed'


def reset_scope(lanes, lane=None):
    """Whether a reset of a prerequisite renews only what it is for (ADR-035, #185). lanes: the (gate, scope, role)
    lanes the prerequisite governs. An objective's reset: no review lane shares the prerequisite. A review lane's: the
    prerequisite governs that lane alone. Inspection offers a reset, and a reset request is admitted, by this."""
    if lane is None:
        return not any(role in REVIEW_LANES for _, _, role in lanes)
    return set(lanes) == {tuple(lane)}


def reset_target(objectives, key, lanes):
    """The one objective of prerequisite key that a reset may renew: the one that offers it. Producers of several
    decisions may share a budget, and the others have nothing to renew. lanes: the lanes key governs (reset_scope)."""
    matches = [o for o in objectives if o['prerequisite'] == key and o.get('resetAvailable')]
    if len(matches) != 1 or not reset_scope(lanes):
        raise Failure('reset_held', _HELD)
    return matches[0]


def reset_lane(statuses, key, lanes):
    """The review status whose lane under prerequisite key a reset may renew (#185): its review stops on that lane's
    budget for the owner (lane_stop), and the prerequisite governs no other lane. lanes: the (gate, scope, role) lanes
    key governs."""
    matches = [s for s in statuses if (s['next'].get('lane') or {}).get('prerequisite') == key]
    if len(matches) != 1 or not reset_scope(lanes, (matches[0]['gate'], matches[0]['scope'],
                                                    matches[0]['next']['lane']['role'])):
        raise Failure('reset_held', _HELD)
    return matches[0]


def lane_subject(key, status, state):
    """What a reset of a review lane binds: its last attempt, the next round, the stalls so far, and the review it
    renews, which must still be the same (#185)."""
    lane = status['next']['lane']
    last = next((r for r in reversed(state['records']) if r['disposition'] != 'reset'), None)
    if last is None:
        raise Failure('reset_held', _HELD)
    subject = dict(prerequisite=key, step=f"{status['gate']}/{status['scope']} {lane['role']}",
                   assignment=last['assignment'], attempt=last['attempt'], round=state['round'] + 1,
                   stalls=state['totalStalls'], lane=dict(gate=status['gate'], scope=status['scope'], role=lane['role']),
                   review=dict(round=status['round'], binding=status['binding']))
    if lane['stop'] == 'unreachable':
        if not contextual_lane(subject['lane']):
            raise Failure('reset_held', _HELD)
        subject['capability'] = 'unreachable'
    return subject


def reset_subject(key, target):
    """What a reset of the target objective binds: its last attempt, the next round and the stalls so far."""
    state = target['retry']
    last = target['attempts'][-1]
    return dict(prerequisite=key, step=last.get('step', target['gate']), assignment=last['assignment'],
                attempt=last['attempt'], round=state['round'] + 1, stalls=state['totalStalls'])


def reset_text(body):
    """The reason or recovery plan of a reset request: short plain text."""
    text = body.strip()
    if not text or len(text) > 600 or any(not char.isprintable() and char != '\n' for char in text):
        raise Failure('reset_invalid', 'Provide a short plain-text reason and recovery plan (1–600 characters each)')
    return text


def check_reset_fresh(request, state):
    """Whether the execution state a reset request was made in is still the current one."""
    if any(request.get(k) != v for k, v in state.items()):
        raise Failure('reset_stale', 'Execution state changed; reconcile before requesting a new decision')


def reset_event(state, sequence, request, approval):
    """The reset record that applies an approved request at this ledger sequence."""
    return dict(reset_binding(state), disposition='reset', sequence=sequence,
                objective_history=True, request=request, approval=approval)
