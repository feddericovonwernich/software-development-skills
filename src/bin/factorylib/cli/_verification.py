"""Verifying a retained candidate (ADR-022): gather what the objective's admission rests on, and ask it.

`dispatch prepare ... --verify-retained --check FILE` binds what TicketDelivery's `admit_verification`
admits as `verify_retained`. `dispatch reserve` and `handoff accept` ask the same decision against that
binding, and `objective inspect` projects it, with the retry budget's route, as `verifyRetained`
(`verification_route`). This module observes and acts only: the approved rounds, the worktree, the
current review of the scope, the holds and the objective's attempts.
"""

from pathlib import Path

from ..core import Failure
from ..delivery.gate import REVIEWERS, latest_seats, retained_candidate
from ..delivery.ticket import (
    admit_verification, check_verification_request, require_verification, unverifiable, verification_route,
)
from ..runtime import git
from .handoff import writer_ledger
from .hold import holds_at


def request(metadata, args, *, planned):
    """Refuse a --verify-retained request that no admission could bind."""
    check_verification_request(metadata, check=args.check, steps=args.steps, milestones=args.milestones,
                               restart_step=args.restart_step, write_scope=args.write_scope, planned=planned)


def _source(opened, fields, rounds=None):
    """GateRound's retained candidate; `rounds`, when given, receives the verified rounds it read."""
    from .gate import verify

    def verified():
        found = verify(opened, 'full', 'full', ('tests', fields['scope']), None, None, producing=True,
                       slot=fields.get('prerequisite'))
        if rounds is not None:
            rounds.update(found)
        return found
    return retained_candidate(fields['scope'], verified)


def _drift(tree, revision, fields):
    """The product paths that differ from the retained revision: committed since, uncommitted or untracked.

    The approved tests the dispatch protects and the bound check's report are not product.
    """
    from ._progress import _candidates
    if not revision or git(tree, 'rev-parse', '--verify', '--quiet', revision + '^{commit}', check=False).returncode:
        return [f'{revision} (not in this checkout)']
    excluded = set(fields['progress_baseline']['protected'])
    if fields.get('check'):
        excluded.add(fields['check']['report']['path'])
    return sorted(_candidates(tree, revision, []) - excluded)


def _rejection(opened, brief, fields):
    """GateRound's route for the current rejection of the latest review of this code scope, or None (ADR-017)."""
    from ._review_status import _prerequisite, _rejection as route, seat
    root = Path(opened['delivery_root'])
    rounds = [(link, ledger) for link in brief['rounds'] for ledger in [writer_ledger(link, root, opened['record'])]
              if (ledger['gate'], ledger['scope']) == (fields['gate'], fields['scope'])]
    reviewed = [(link, ledger) for link, ledger in rounds if 'manifest' in ledger]
    if not reviewed:
        return None
    link, ledger = reviewed[-1]
    seats = {role: seat(link, item) for role, item in latest_seats(ledger['assignments']).items() if role in REVIEWERS}
    return route(opened, brief, link, ledger, rounds, seats, {role: _prerequisite(rounds, {role}) for role in REVIEWERS})[1]


def _objective(opened, brief, fields):
    """The objective's other launched attempts, and their objective decision (None without any)."""
    from . import objective, retry
    attempts = [a for a in objective._history(opened, brief, target=(fields['gate'], fields['scope']))
                if a['prerequisite'] == fields['prerequisite'] and a['dispatch'] != fields.get('dispatch')
                and a['launch'] not in ('not_started', 'unclaimed')]
    if not attempts:
        return attempts, None
    state = retry.project(Path(opened['delivery_root']), fields['prerequisite'])
    return attempts, objective._decision(attempts, state, opened, brief)


def _decide(opened, brief, fields, *, bound=None, reserved=True):
    source = _source(opened, fields)
    attempts, decision = _objective(opened, brief, fields)
    return admit_verification(
        source, drift=_drift(Path(opened['worktree']), source['revision'], fields) if source['eligible'] else [],
        rejection=_rejection(opened, brief, fields), holds=holds_at(Path(opened['delivery_root'])),
        attempts=attempts, decision=decision, bound=bound, reserved=reserved)


def admit(opened, brief, metadata):
    """At preparation: bind what the objective admits as the dispatch's verify_retained, or refuse with its cause."""
    decision = _decide(opened, brief, metadata)
    require_verification(decision)
    metadata['verify_retained'] = dict(decision['binding'])
    return decision


def bind_candidate(metadata, tree):
    """Bind the digest of the retained candidate the bound check must observe (ADR-023's candidate digest)."""
    from ._observed_check import candidate
    metadata['verify_retained']['candidate'] = candidate(Path(tree), metadata)


def readmit(opened, brief, fields, *, reserved=True):
    """At reservation and acceptance: refuse with dispatch_stale unless the bound verification is still admitted."""
    bound = fields['verify_retained']
    if not isinstance(bound, dict) or not bound.get('candidate'):
        raise Failure('dispatch_stale', 'The dispatch binds no retained candidate', {'cause': 'stale_source'})
    require_verification(_decide(opened, brief, fields, bound=bound, reserved=reserved), stale=True)


def route(opened, brief, objective, attempts, decision, budget):
    """The objective's verifyRetained for objective inspect, or None where no verification can be requested.

    Only a code objective without checkpoints verifies. The facts are those preparation would gather for
    the objective's next attempt: its approved tests protected, no dispatch bound yet.
    """
    from ._progress import _approved
    from .round import accepted_inputs
    if objective['gate'] != 'code' or any('steps' in a for a in attempts):
        return None
    fields = {'record': opened['record'], 'gate': 'code', 'scope': objective['scope'],
              'prerequisite': objective['prerequisite']}
    rounds = {}
    try:
        source = _source(opened, fields, rounds)
        if source['eligible']:
            tests = rounds[('tests', fields['scope'])]
            fields['approved_tests'] = {'path': tests['path'], **accepted_inputs(tests)}
            fields['progress_baseline'] = {'protected': _approved(Path(opened['worktree']), fields)}
    except Failure as exc:
        return unverifiable(str(exc))  # Preparation would refuse with the same failure.
    launched = [a for a in attempts if a['launch'] not in ('not_started', 'unclaimed')]
    return verification_route(
        source, drift=_drift(Path(opened['worktree']), source['revision'], fields) if source['eligible'] else [],
        rejection=_rejection(opened, brief, fields), holds=holds_at(Path(opened['delivery_root'])),
        attempts=launched, decision=decision, budget=budget)
