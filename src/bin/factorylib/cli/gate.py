"""Select and validate current decisions in the pinned brief, in delivery order."""

from pathlib import Path

from .._layout import validation_pass
from ..core import Failure, result
# dispatch and closure ask matches_baseline and renewed through this command.
from ..delivery.gate import (
    active_route, affected_keys, check_active_path, check_brief_pin, check_correctable,
    check_correction_complete, check_history_settled, check_lane_may_proceed, check_predecessor_approvals,
    check_renewable, check_review_ready, check_round_record, current_target, frozen_keys, gate_sequence,
    matches_baseline, path_mode, production_prefix, read_round, renewal_start, renewed, review_preflight,
    sequence_prefix, slice_predecessor, superseded_decisions, unsatisfied_predecessor, verify_sequence,
)
from ..delivery.ticket import closure_route_mode, final_decisions, read_brief
from ..runtime import revision as commit_revision
from .handoff import _round, contributes, retained_inputs, validate_one, writer_ledger
from .dispatch import launch_status
from .run import _retry_status
from .review import approval, check_round, review_candidate, technical_digest
from .ticket import check_planning
from .round import accepted_inputs, check_ordinal, record_decision, validate_history


def fail(message):
    raise Failure('invalid_gate', message)


def current_rounds(opened, *, producing=False):
    brief_path = Path(opened['ticket_run'])
    if brief_path.resolve() != brief_path:
        fail('Unsafe ticket brief')
    brief, _ = read_brief(brief_path)
    frozen = validate_history(brief)
    check_planning(opened, brief)
    ordinals, prior = {}, {}
    superseded = superseded_decisions(brief)
    renewals = {}
    check_brief_pin(brief, opened)
    latest = {}
    for index, link in enumerate(brief['rounds']):
        if not isinstance(link, str) or not Path(link).is_absolute() or Path(link).resolve() != Path(link):
            fail('Noncanonical round link')
        fields, _, _, _ = _round(link, opened['worktree'])
        key = fields['gate'], fields['scope']
        check_round_record(fields, opened['record'])
        check_ordinal(ordinals, fields)
        record_decision(prior, frozen, link, fields)
        inspection = retained_inputs(fields, Path(opened['delivery_root']))
        if link in superseded:
            fields['inspection'] = inspection
            renewals.setdefault(key, []).append((fields, superseded[link]))
        for item in fields['assignments']:
            if producing and isinstance(item, dict) and 'outcome_sha256' not in item:
                continue
            if launch_status(item) == 'accepted':
                validate_one(Path(link), item['assignment'], item.get('attempt'))
        latest[key] = fields['round'], link, index, fields['binding']
    violations = []
    if not producing:
        check_history_settled(_retry_status(Path(opened['delivery_root']), [], violations), violations)
    active = active_route(brief, latest)
    return latest, active, renewals


def _plan(latest, verified):
    """The staged plan's reviewed round, checked once and kept in verified, as the gate sequence orders slices by it."""
    def plan(key):
        if key not in verified:
            _, path, _, binding = latest[key]
            verified[key] = check_round(Path(path), binding)
        return verified[key]
    return plan


def sequence(latest, mode, target, verified, staged=False, docs=False):
    return gate_sequence(latest, mode, target, staged, docs, _plan(latest, verified))


def delivery_route(opened, brief, reviews):
    """What awaited_review reads of the active route (#185), or None without one: for each decision with a round,
    the first decision its producer's admission refuses on, and whether approving a pending review can satisfy it.

    GateRound's unsatisfied_predecessor walks the producer's prefix (production_prefix, with the decisions known to come
    first while the staged plan cannot order the slices) over the brief's latest rounds. Admission's own checks confirm
    a pending review it stops at (_awaitable), and that no pending retry holds the producer (_lane_check). Where a
    record cannot be read, nothing waits: the reviews report its reconciliation, and admission refuses as before.
    reviews: the pending review statuses. A decision off the route has no entry.
    """
    if not brief.get('routes'):
        return None
    try:
        return _delivery_route(opened, brief, reviews)
    except (Failure, *_INVALID):
        return None


_INVALID = (OSError, ValueError, TypeError, KeyError, IndexError)


def _delivery_route(opened, brief, reviews):
    root = Path(opened['delivery_root'])
    superseded = superseded_decisions(brief)
    latest, renewals = {}, {}
    for index, link in enumerate(brief['rounds']):
        fields = writer_ledger(link, root, opened['record'])
        key = fields['gate'], fields['scope']
        if link in superseded:
            renewals.setdefault(key, []).append((fields, superseded[link]))
        latest[key] = dict(fields, index=index)
    active = brief['routes'][-1]
    mode = 'checklist' if active['checklist'] else active['mode']
    plans = {}

    def plan(key):
        if key not in plans:
            try:
                plans[key] = retained_inputs(latest[key], root)
            except (Failure, OSError, ValueError) as exc:
                fail(f'The staged plan cannot be read: {exc}')
        if plans[key] is None:
            fail('The staged plan has no review round yet')
        return {'inspection': plans[key]}
    rounds = {key: dict(index=fields['index'], review='manifest' in fields,
                        superseded=fields['index'] < renewal_start(renewals, key)) for key, fields in latest.items()}
    pending = {(review['gate'], review['scope']) for review in reviews}
    route, prefixes = {}, {}
    for key in latest:
        try:
            prefixes[key] = production_prefix(latest, mode, key, active['staged'], active['docs_required'], plan,
                                              known=True)
        except Failure as exc:
            if exc.code != 'invalid_gate':
                raise
            continue
        route[key] = unsatisfied_predecessor(prefixes[key], rounds, pending)
    awaited = {found[0] for found in route.values() if found and found[1]}
    if not awaited:
        return route
    current, _, renewed_rounds = current_rounds(opened, producing=True)
    verified = {}
    refused = {key for key in awaited
               if not _awaitable(opened, (current, renewed_rounds, active, mode), key, latest[key], verified)}
    check = _lane_check(opened)
    for key, found in route.items():
        if found and found[1] and (found[0] in refused or not _proceeds(check, prefixes[key])):
            route[key] = found[0], False
    return route


def _awaitable(opened, rounds, key, fields, verified):
    """Whether approving the pending review of a decision can satisfy admission (#185): the decisions before it verify
    as admission verifies them (verify_sequence), and its round binds their current accepted verdicts, as staffing the
    review requires (verify_predecessors). Where they do not, an earlier decision comes first, and its own work."""
    latest, renewals, active, mode = rounds
    try:
        keys = production_prefix(latest, mode, key, active['staged'], active['docs_required'], _plan(latest, verified))
        _verify_sequence(opened, latest, renewals, keys, verified, mode, active['mode'])
        if keys:
            check_predecessor_approvals(fields, verified[keys[-1]])
    except (Failure, *_INVALID):
        return False
    return True


def _proceeds(check, keys):
    """Whether no pending retry holds a producer on these decisions, as its admission checks (_check_dependencies). A
    waiting objective's own retry holds nothing: its budget holds no attempt."""
    try:
        check(keys)
    except Failure:
        return False
    return True


def _test_approval(opened, key, renewals):
    """Find the approval protecting these bytes, not an approval for the latest implementation."""
    brief, _ = read_brief(Path(opened['ticket_run']))
    start = renewal_start(renewals, key)
    digest = None
    for index in reversed(range(start, len(brief['rounds']))):
        link = brief['rounds'][index]
        fields, _ = read_round(Path(link))
        if (fields['gate'], fields['scope']) != key or not fields.get('manifest'):
            continue
        current = technical_digest(retained_inputs(fields, Path(opened['delivery_root']))['inputs'])
        if not current or digest and current != digest:
            break
        digest = current
        if approval(link, fields['binding'])['approved']:
            return fields['round'], link, index, fields['binding']
    fail('No approved decision to renew; distinguish initial production from correction')


def affected_decisions(opened, active, drift, scope, correction):
    check_correctable(active, drift)
    latest, _, renewals = current_rounds(opened)
    ordered = sequence(latest, active['mode'], None, {}, active['staged'], active['docs_required']) if correction else None
    keys, target = affected_keys(drift, ordered, active['mode'], scope)
    if correction and scope != 'plan':
        latest[target] = _test_approval(opened, target, renewals)
    affected = []
    approved = set()
    for key in keys:
        if key not in latest:
            continue
        _, link, _, binding = latest[key]
        fields, _ = read_round(Path(link))
        if not fields.get('manifest'):
            continue
        decision = approval(link, binding)
        if not decision['approved']:
            if decision['invalid']:
                raise decision['failure']
            continue
        affected.append({'path': link, **accepted_inputs(decision['round'])})
        approved.add(key)
        last = key
    check_renewable(drift, correction, target, approved)
    verified = {}
    mode = active['mode']
    sequence_keys = sequence(latest, mode, last, verified, active['staged'], active['docs_required'])
    _verify_sequence(opened, latest, renewals, sequence_keys[:sequence_keys.index(last) + 1], verified, mode, mode)
    return affected


def completed_renewals(brief, active):
    """Freeze approvals for corrected decisions that disappear on escalation."""
    from .._layout import layout
    opened = layout('open', brief['record'])
    latest, _, _ = current_rounds(opened)
    replacements = {}
    for event in brief['renewals']:
        for old in event['decisions']:
            fields, _ = read_round(Path(old['path']))
            key = fields['gate'], fields['scope']
            if key not in frozen_keys(active['mode']):
                continue
            _, link, index, binding = latest[key]
            check_correction_complete(index, event)
            decision = verify(opened, active['mode'], active['mode'], key, link, binding)[key]
            replacements[old['path']] = {'path': link, **accepted_inputs(decision)}
    return replacements


def _check_dependencies(opened, keys, review=None, slot=None):
    """A pending retry holds consumers of its decision, not unrelated lanes (GateRound's check_lane_may_proceed)."""
    _lane_check(opened)(keys, review, slot)


def _lane_check(opened):
    """GateRound's check_lane_may_proceed over this delivery's retry ledgers, read once: check(keys, review, slot)
    refuses a lane a pending retry of a decision it depends on holds. Round ledgers are read as they are asked for."""
    root = Path(opened['delivery_root'])
    violations = []
    states = _retry_status(root, [], violations)
    ledgers = {}

    def ledger(link):
        if link not in ledgers:
            ledgers[link] = writer_ledger(link, root, opened['record'])
        return ledgers[link]

    def check(keys, review=None, slot=None):
        def dependencies():
            brief, _ = read_brief(Path(opened['ticket_run']))
            decisions = [{'gate': gate, 'scope': scope} for gate, scope in keys]
            if review:
                decisions.append(review)
            for link in brief['rounds']:
                prior = ledger(link)
                if 'manifest' in prior:
                    relevant = (prior['gate'], prior['scope']) in keys
                else:
                    relevant = any(contributes(prior, decision) for decision in decisions)
                if relevant:
                    yield from (item.get('prerequisite') for item in prior['assignments'])

        check_lane_may_proceed(states, violations, dependencies, slot)
    return check


def binds_current_approvals(opened, fields):
    """Whether a review lane could still be staffed on this round, by its predecessors alone: a pending retry only waits."""
    try:
        verify_predecessors(opened, fields, waits=False)
    except (Failure, *_INVALID):
        return False
    return True


def verify_predecessors(opened, fields, slot=None, *, preflight=None, waits=True):
    """Check the active prefix without requiring verdicts for the review being staffed.

    With preflight, the round's binding and producer provenance, GateRound's review_preflight must
    also find the review ready (ADR-018). Without waits, no pending retry is asked about.
    """
    target = fields['gate'], fields['scope']
    if fields['gate'] in ('architecture', 'final'):
        if waits:
            _check_dependencies(opened, (), fields, slot)
        if preflight is not None:
            renewals = current_rounds(opened, producing=True)[2] if _renewing(opened) else {}
            require_review_ready(opened, preflight, renewals.get(target, ()), (), {})
        return {}
    latest, active, renewals = current_rounds(opened, producing=True)
    # The full, non-checklist path.
    check_active_path(active, 'full', 'full')
    verified = {}
    if target == ('tests', 'plan'):
        keys = [('architecture', 'ticket')]
    else:
        keys = sequence_prefix(sequence(latest, 'full', target, verified, active['staged'], active['docs_required']), target)
    if waits:
        _check_dependencies(opened, keys, fields, slot)
    _verify_sequence(opened, latest, renewals, keys, verified, 'full', 'full')
    check_predecessor_approvals(fields, verified[keys[-1]])
    if preflight is not None:
        require_review_ready(opened, preflight, renewals.get(target, ()), keys, verified)
    return verified


def _renewing(opened):
    """Whether the brief records any renewal, so that a superseded approval may need renewing."""
    brief, _ = read_brief(Path(opened['ticket_run']))
    return bool(brief['renewals'])


def _readiness(opened, current, renewals, keys, verified):
    def commit(revision):
        # A revision Git cannot resolve is not an exact commit: a finding, not a Git failure.
        try:
            return commit_revision(opened['worktree'], revision)
        except Failure:
            return None
    return review_preflight(current, renewals, slice_predecessor(keys, verified), commit)


def require_review_ready(opened, current, renewals, keys, verified):
    """Refuse to spend a review on a binding GateRound's review_preflight finds incomplete."""
    check_review_ready(_readiness(opened, current, renewals, keys, verified))


def review_readiness(opened, link):
    """GateRound's review_preflight answer for a linked review round, as the surfaces before its verdicts ask it.

    The same predecessors and renewals as verify_predecessors; it returns {ready, findings} instead of refusing.
    """
    current = review_candidate(link)
    target = current['gate'], current['scope']
    if current['gate'] in ('architecture', 'final'):
        renewals = current_rounds(opened, producing=True)[2] if _renewing(opened) else {}
        return _readiness(opened, current, renewals.get(target, ()), (), {})
    latest, active, renewals = current_rounds(opened, producing=True)
    check_active_path(active, 'full', 'full')
    verified = {}
    if target == ('tests', 'plan'):
        keys = [('architecture', 'ticket')]
    else:
        keys = sequence_prefix(sequence(latest, 'full', target, verified, active['staged'], active['docs_required']), target)
    _verify_sequence(opened, latest, renewals, keys, verified, 'full', 'full')
    return _readiness(opened, current, renewals.get(target, ()), keys, verified)


@validation_pass()
def verify(opened, mode, review_mode, target, path, binding, *, producing=False, slot=None, reports=None,
           preflight=False, producer=None):
    """Verify the active sequence up to the target round. With preflight, the target's binding must
    first pass GateRound's review_preflight, as it did before its review (ADR-018). With producer, the decision a
    producer dispatches on, the target is the last decision GateRound's production_prefix requires approved first
    (#185): no decision, nothing to verify."""
    latest, active, renewals = current_rounds(opened, producing=producing)
    check_active_path(active, mode, review_mode)
    verified = {}
    if producer is not None:
        prefix = production_prefix(latest, mode, producer, active['staged'], active['docs_required'],
                                   _plan(latest, verified))
        if not prefix:
            return {}
        target = prefix[-1]
    keys = current_target(sequence(latest, mode, target, verified, active['staged'], active['docs_required']),
                          latest, target, path, binding, producing=producing)
    if producing:
        _check_dependencies(opened, keys, slot=slot)
    if preflight:
        _verify_sequence(opened, latest, renewals, keys[:-1], verified, mode, review_mode, reports)
        require_review_ready(opened, review_candidate(path, reports=reports), renewals.get(target, ()),
                             keys[:-1], verified)
    return _verify_sequence(opened, latest, renewals, keys, verified, mode, review_mode, reports)


def final_approvals(opened, brief, **options):
    """The current approvals that a closure binds now: mode, final, last, link (the last decision's round) and current, or
    None while the last decision has no round. It refuses while one of them is not approved."""
    route = brief['routes'][-1]
    mode = closure_route_mode(route)
    final, last = final_decisions(mode, route['staged'], route['docs_required'])
    for link in reversed(brief['rounds']):
        fields, _ = read_round(Path(link))
        if (fields.get('gate'), fields.get('scope')) == last:
            current = verify(opened, mode, route['mode'], last, link, fields.get('binding'), **options)
            return dict(mode=mode, final=final, last=last, link=link, current=current)
    return None


def _verify_sequence(opened, latest, renewals, keys, verified, mode, review_mode, reports=None):
    return verify_sequence(latest, renewals, keys, verified, mode, review_mode,
                           review=lambda link, digest: check_round(Path(link), digest, reports=reports),
                           commit=lambda revision: commit_revision(opened['worktree'], revision))


def check(args):
    path = Path(args.round_file).absolute()
    fields, _, opened, _ = _round(path, args.root)
    key = fields['gate'], fields['scope']
    mode = path_mode(fields)
    rounds = verify(opened, mode, fields['mode'], key, str(path), args.binding, preflight=True)
    return result(rounds[key], judgment_required=('Determine whether the reviewed decision and scope cover the intended gate.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
