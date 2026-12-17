"""Verifying a retained candidate: may this objective prove, without an edit, a candidate an earlier slice left? (ADR-022)

The objective owns the answer. It composes GateRound's `retained_candidate` fact with what the ticket
holds: the current review of the scope, its effect holds, the objective's attempts and the worktree.
Preparation binds what it admits as the dispatch's `verify_retained`; reservation and acceptance ask
the same decision again against that binding, and publication checks the observed run's candidate
against it (Assignment's progress decision).
"""
from ....core import Failure
from ...assignment import implementation
from .holds import effects_unknown

# cause: (action, reason)
VERIFICATION_CAUSES = {
    'no_retained_candidate': ('implement', None),
    'contradictory_source': ('implement', None),
    'stale_source': ('prepare', 'The approvals the retained candidate rests on changed since preparation. Settle '
                                'this dispatch and prepare the verification again on the current approvals.'),
    'candidate_drift': ('restore', 'The worktree is not the retained candidate: product differs from {revision}. '
                                   'Restore it exactly, untracked files included, or implement instead.'),
    'change_requested': ('implement', 'The current review of this scope rejected it, and no recorded disposition '
                                      'disputes that rejection. Address it through implementation, or record its '
                                      'disposition with review dispose.'),
    'objective_held': ('reconcile', 'The objective is held: reconcile its effects or its latest attempt first.'),
    'verification_refuted': ('implement', 'An observed run of this check failed on this retained candidate. '
                                          'Implement the behaviour instead of verifying it again.'),
    'reservation_required': ('settle', 'This verification was never reserved, so its admission was not checked '
                                       'before it ran. Settle it and dispatch a reserved verification.'),
}
# What a verification binds besides the candidate digest, which the bound check's scope decides.
_IDENTITY = ('revision', 'tests', 'source')


def check_verification_request(metadata, *, check, steps, milestones, restart_step, write_scope, planned):
    """Refuse a request to verify a retained candidate that no admission could bind.

    Only a code author or fixer verifies, through a bound check, on an objective without checkpoints,
    and the retained candidate fixes its scope: it takes no plan, milestones, restart or write scope.
    """
    if metadata['gate'] != 'code' or not implementation(metadata):
        raise Failure('invalid_verification', 'Only a code author or fixer verifies a retained candidate')
    if not check:
        raise Failure('invalid_verification', 'Bind the check that proves the retained candidate with --check')
    if steps or milestones or restart_step or write_scope:
        raise Failure('invalid_verification', 'A verification writes nothing: it takes no --steps, --milestones, '
                                              '--restart-step or --write-scope')
    if planned:
        raise Failure('invalid_verification', 'This objective has checkpoints; continue them instead')


def _refused(cause, reason=None, **values):
    action, default = VERIFICATION_CAUSES[cause]
    return {'eligible': False, 'cause': cause, 'action': action,
            'reason': reason or default.format(**values), 'binding': None}


def _refuted(attempts, binding):
    """Whether an observed run already failed this same verification of this objective."""
    return any(a.get('disposition') == 'NO_PROGRESS' and isinstance(a.get('verify_retained'), dict)
               and {k: a['verify_retained'].get(k) for k in _IDENTITY} == binding for a in attempts)


def admit_verification(source, *, drift, rejection, holds, attempts, decision, bound=None, reserved=True):
    """May this objective verify the retained candidate now? The one answer preparation, reservation and
    acceptance ask.

    `source` is GateRound's retained_candidate; `drift` the product paths that differ from its revision
    (untracked included, the approved tests excluded); `rejection` GateRound's rejection_route for the
    current rejection of the scope's latest review, or None; `holds` the ticket's effect holds; `attempts`
    the objective's other launched attempts and `decision` their objective_decision, or None. `bound` is the dispatch's verify_retained once
    prepared; `reserved` whether its launch was reserved.

    Returns {eligible, cause, action, reason, binding}; binding is what a dispatch binds as
    verify_retained, less the candidate digest.
    """
    if not source['eligible']:
        return _refused(source['cause'], source['reason'])
    binding = {key: source[key] for key in _IDENTITY}
    if bound is not None and {key: bound.get(key) for key in _IDENTITY} != binding:
        return _refused('stale_source')
    if rejection is not None and not rejection['disputed']:
        # ADR-017: only a rejection whose recorded disposition disputes its timing or scope leaves the candidate
        # standing. An untriaged rejection, or any other disposition, blocks verification.
        return _refused('change_requested')
    if effects_unknown(holds) or decision is not None and (
            decision['canBlock'] or decision['actions'] in (['reconcile'], ['settle'], ['exhausted'])):
        return _refused('objective_held')
    if _refuted(attempts, binding):
        return _refused('verification_refuted')
    if drift:
        return _refused('candidate_drift', revision=source['revision'])
    if not reserved:
        return _refused('reservation_required')
    return {'eligible': True, 'cause': None, 'action': 'verify', 'reason': source['reason'], 'binding': binding}


def require_verification(decision, *, stale=False):
    """Refuse what admit_verification refused: with its cause, or as `dispatch_stale` once prepared."""
    if not decision['eligible']:
        code = 'dispatch_stale' if stale else decision['cause']
        raise Failure(code, decision['reason'], {'cause': decision['cause'], 'action': decision['action']})
