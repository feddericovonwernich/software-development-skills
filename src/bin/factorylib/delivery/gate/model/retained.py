"""Retained candidates: which approved candidate a staged slice's tests found already implemented (ADR-022).

A GateRound fact, not a decision to verify: TicketDelivery's `admit_verification` composes it with the
ticket's own facts. The only legal origin is an approved staged `tests/slice-N` (N > 1) that classified its
baseline `existing` on exactly the revision of the approved `code/slice-(N-1)` candidate.
"""


def _none(cause, reason):
    return {'eligible': False, 'cause': cause, 'reason': reason, 'revision': None, 'tests': None, 'source': None}


def retained_candidate(scope, verified):
    """The retained candidate a verification of this code scope would prove, or why there is none.

    verified() returns the verified approved rounds of the active sequence up to `tests/<scope>`, by
    (gate, scope), as gate verification returns them; it is asked only for a slice scope.

    Returns {eligible, cause, reason, revision, tests, source}: `tests` and `source` identify the approved
    tests round and the approved predecessor code round by path and binding, and `source.writers` are
    the writers who produced that candidate. Causes: `no_retained_candidate`, `contradictory_source`.
    """
    if not isinstance(scope, str) or not scope.startswith('slice-'):
        return _none('no_retained_candidate', 'Only a staged slice after the first can verify the candidate an '
                                              'earlier slice left; implement this scope.')
    rounds = verified()
    plan = rounds.get(('tests', 'plan'))
    slices = plan['inspection']['inputs'].get('slices') or [] if plan else []
    if scope not in slices or slices.index(scope) == 0:
        return _none('no_retained_candidate', 'The first slice has no earlier approved candidate; implement it.')
    previous = slices[slices.index(scope) - 1]
    tests, code = rounds.get(('tests', scope)), rounds.get(('code', previous))
    if tests is None or code is None:
        return _none('no_retained_candidate', f'Approve tests/{scope} and code/{previous} first.')
    proof = tests['inspection']['inputs'].get('proof')
    if not isinstance(proof, dict) or proof.get('baseline') != 'existing':
        return _none('no_retained_candidate', f'The approved tests/{scope} did not find the behaviour already present '
                                              f'(baseline existing) on code/{previous}; implement it.')
    inputs = code['inspection']['inputs']
    revision = inputs.get('revision')
    if not revision or 'snapshot' in inputs:
        return _none('no_retained_candidate', f'code/{previous} approved no exact commit to retain.')
    if tests['inspection']['inputs'].get('revision') != revision:
        return _none('contradictory_source', f'tests/{scope} observed its existing baseline on '
                                             f'{tests["inspection"]["inputs"].get("revision")}, not on the approved '
                                             f'code/{previous} candidate {revision}.')
    return {'eligible': True, 'cause': None,
            'reason': f'tests/{scope} found the behaviour already present in the approved code/{previous} candidate.',
            'revision': revision,
            'tests': {'path': tests['path'], 'binding': tests['binding']},
            'source': {'path': code['path'], 'binding': code['binding'], 'scope': previous,
                       'writers': sorted(code.get('producer_writers', ()))}}


def retained_writers(dispatches):
    """The writers who produced a retained candidate these producer dispatches verified.

    They contributed what the verification proves, so a review of it excludes them as it excludes the
    verification's own writer (#71 EP-047).
    """
    return {writer for dispatch in dispatches if isinstance(dispatch.get('verify_retained'), dict)
            for writer in (dispatch['verify_retained'].get('source') or {}).get('writers', ())}
