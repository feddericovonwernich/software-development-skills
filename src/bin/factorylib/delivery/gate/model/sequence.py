"""The gate sequence, staged proof and renewals."""
import re

from ....core import Failure
from .bindings import technical_digest
from .rounds import accepted_inputs, renewal_boundary


def _fail(message):
    raise Failure('invalid_gate', message)


def check_brief_pin(brief, opened):
    """Refuse a ticket brief that differs from the delivery pin or lacks its round list."""
    if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket')) or
            not isinstance(brief.get('rounds'), list)):
        _fail('Invalid pinned ticket brief')


def check_round_record(fields, record):
    """Refuse a round in the brief that belongs to another delivery record."""
    if fields['record'] != record:
        _fail('Round does not belong to this run')


def superseded_decisions(brief):
    """The renewal event that supersedes each frozen decision, by round link."""
    return {ref['path']: event for event in brief['renewals'] for ref in event['decisions']}


def check_history_settled(states, violations):
    """Verifying a gate sequence: is this history settled? (ADR-012)

    Any held retry, including one whose outcome is unknown, and any retry ledger violation, including
    retry_unknown, leaves it unsettled: refused. Producing asks a different question,
    check_lane_may_proceed.
    """
    if any(state['held'] for state in states) or violations:
        _fail('Unresolved or invalid retry ledger')


def active_route(brief, latest):
    """The brief's active delivery route, refused if missing or if it omits a gate or scope already opened."""
    if not brief.get('routes'):
        _fail('Missing active delivery route')
    active = brief['routes'][-1]
    if (('documentation', 'ticket') in latest and not active['docs_required'] or
            any(scope != 'ticket' for _, scope in latest) and not active['staged'] or
            any(gate not in ('inputs', 'final') for gate, _ in latest) and
            (active['mode'] != 'full' or active['checklist'])):
        _fail('Recorded route omits an opened requirement')
    return active


def check_proof(inputs, baseline, staged=False):
    """Refuse a reviewed decision without successful setup and bound observations, or with an invalid baseline."""
    proof = inputs.get('proof')
    names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
    expected = {name + suffix for name in names for suffix in ('_status', '_evidence')}
    if baseline:
        expected.add('baseline')
    evidence = {item['path'] for item in inputs['evidence']}
    if (not isinstance(proof, dict) or set(proof) != expected or any(
            proof[name + '_status'] != 'passed' or not isinstance(proof[name + '_evidence'], str)
            or proof[name + '_evidence'] not in evidence for name in names)):
        _fail('Require successful setup and bound observations for the reviewed decision')
    if baseline and proof['baseline'] not in (('red', 'existing', 'not_applicable') if staged else ('red', 'existing')):
        _fail('Invalid reviewed baseline classification')


def matches_baseline(fields, digest, revision):
    """Whether every revision associated with an evidence digest is the given baseline revision."""
    # An explicit baseline check can share a log with candidate checks.
    revisions = fields['baselines'].get(digest, fields['revisions'].get(digest, ()))
    return all(value == revision for value in revisions)


def renewed(old, replacement, event, checks=()):
    """Whether a replacement decision renews a superseded approval: corrected inputs, new production and new evidence."""
    gate, scope = old['gate'], old['scope']
    if replacement['round'] <= old['round']:
        return False
    if gate == 'documentation' or scope == 'plan' and old['binding'] == replacement['binding']:
        return True
    prior = old['inspection']['inputs']
    current = replacement['inspection']['inputs']
    direct = gate in ('architecture', 'final') or (gate == 'tests' and scope == event['correction_scope'])
    if direct:
        original = technical_digest(prior)
        changed = technical_digest(current)
        if not changed or (not original and 'decisions' in event) or any(a['sha256'] == original for a in current['artifact']):
            return False
        if any(changed == a['sha256'] for group in ('artifact', 'requirements', 'evidence', 'producers')
               for a in prior.get(group, [])):
            return False
        if gate in ('tests', 'final') and scope != 'plan':
            baseline = 'revision' if scope.startswith('slice-') else 'baseline_revision'
            if not current.get(baseline) or baseline in prior and current[baseline] != prior[baseline]:
                return False
    # A new producer record or a renamed log is not a new observation.
    start = renewal_boundary(event)
    predecessor = current.get('revision' if scope.startswith('slice-') else 'baseline_revision')
    fresh = {e['path']: e['sha256'] for e in current['evidence']
             if replacement['first_seen'][e['sha256']] >= start and
             (gate not in ('tests', 'final') or matches_baseline(replacement, e['sha256'], predecessor))}
    if scope != 'cumulative':
        production = replacement['production_evidence']
        if gate == 'final' and replacement.get('light_correction'):
            production = production[:replacement['light_correction']['baseline_count']]
        producers = [evidence for index, role, evidence in production
                     if index >= event['after_rounds'] and (not direct or role == 'fixer')]
        if not producers:
            return False
        if gate == 'architecture' or scope == 'plan':
            return True
        if gate != 'code':
            fresh = {e['path'] for e in producers[-1] if fresh.get(e['path']) == e['sha256']}
    if gate == 'code':
        fresh = fresh.keys() & set(replacement['green'])
    if gate in ('tests', 'final') or scope.startswith('slice-'):
        baseline = gate != 'code'
        check_proof(current, baseline, scope.startswith('slice-'))
        names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
        if any(current['proof'][name + '_evidence'] not in fresh for name in names):
            return False
    if gate == 'final' and checks:
        correction = replacement.get('light_correction')
        return (correction is not None and
                all(c['evidence'] == current['proof']['baseline_evidence'] for c in checks if c['name'] == 'baseline'))
    return bool(fresh) and all(c['evidence'] in fresh for c in checks if c['name'] in ('setup', 'behavior'))


def gate_sequence(latest, mode, target, staged=False, docs=False, plan=None):
    """The (gate, scope) decisions a delivery path requires, in order.

    On a staged path, plan(key) checks the reviewed plan round and returns it; its slices order the
    test and code decisions.
    """
    if mode in ('light', 'checklist'):
        return [('final', 'ticket')]
    keys = [('architecture', 'ticket')]
    if staged and target != keys[0]:
        keys.append(('tests', 'plan'))
        if keys[-1] not in latest:
            _fail('Missing staged plan')
        slices = plan(keys[-1])['inspection']['inputs'].get('slices')
        if (not isinstance(slices, list) or not slices or
                any(not isinstance(s, str) or not re.fullmatch(r'slice-[0-9]{2,6}', s) for s in slices) or
                len(set(slices)) != len(slices)):
            _fail('Reviewed plan needs ordered unique slice IDs')
        if any(scope.startswith('slice-') and scope not in slices for _, scope in latest):
            _fail('Reviewed plan omits an opened slice')
        keys.extend((gate, scope) for scope in slices for gate in ('tests', 'code'))
        keys.append(('code', 'cumulative'))
    else:
        keys.extend([('tests', 'ticket'), ('code', 'ticket')])
    if docs:
        keys.append(('documentation', 'ticket'))
    return keys


def renewal_start(renewals, key):
    """The first round after the last renewal of a decision: approvals before it are superseded."""
    return max((event['after_rounds'] for _, event in renewals.get(key, ())), default=0)


def check_correctable(active, drift):
    """Refuse a correction or drift renewal on a route without applicable implementation decisions."""
    if active['checklist'] or (drift and active['mode'] != 'full'):
        _fail('Correction and drift require applicable implementation decisions')


def affected_keys(drift, ordered, mode, scope):
    """The decisions a drift or correction renews, in order, and the corrected decision (None without a correction).

    ordered is the active gate sequence when correcting tests, else None.
    """
    keys = [('architecture', 'ticket')] if drift else []
    target = None
    if ordered is not None:
        target = ('tests' if mode == 'full' else 'final', scope)
        if target not in ordered:
            _fail('Specify --correction-scope with the affected reviewed plan, slice or ticket')
        keys.extend(ordered[ordered.index(target):])
    return keys, target


def check_renewable(drift, correction, target, approved):
    """Refuse a renewal whose drifted architecture or corrected decision has no approval to renew."""
    if (drift and ('architecture', 'ticket') not in approved or correction and target not in approved):
        _fail('No approved decision to renew; distinguish initial production from correction')


def frozen_keys(mode):
    """The decisions whose corrected approvals disappear when the route escalates from this mode."""
    return {('final', 'ticket')} if mode == 'light' else {('tests', 'ticket'), ('code', 'ticket')}


def check_correction_complete(index, event):
    """Refuse a route change while a correction's replacement predates its renewal."""
    if index < event['after_rounds']:
        _fail('Complete the correction before changing routes')


def held_prerequisites(states, violations, slot=None):
    """The prerequisites whose pending retry holds dependent work, refused if the retry ledger is invalid.

    retry_unknown is tolerated: its prerequisite is held instead. The retry of slot itself holds only
    while its outcome is unknown; dispatch_slot separately requires the exact non-ambiguous upgrade for
    this slot.
    """
    if any(v['code'] != 'retry_unknown' for v in violations):
        _fail('Invalid retry ledger')
    return {s['prerequisite'] for s in states if s['held'] and (s['unknown'] or s['prerequisite'] != slot)}


def check_lane_may_proceed(states, violations, dependencies, slot=None):
    """Producing in a gate sequence: may this lane proceed? (ADR-012)

    Only its own dependencies matter. A held retry blocks the lane only if a round it depends on has
    an assignment for that held prerequisite; an unknown retry outcome holds its prerequisite rather
    than the whole sequence. A ledger violation other than retry_unknown is refused. Verifying asks a
    different question, check_history_settled.

    dependencies() yields the prerequisites of the assignments in the rounds the lane depends on; it is
    asked only when some prerequisite is held, and only until one of them is.
    """
    held = held_prerequisites(states, violations, slot)
    if held and any(prerequisite in held for prerequisite in dependencies()):
        _fail('Resolve the upstream retry before dependent work')


def check_active_path(active, mode, review_mode):
    """Refuse a review whose mode or checklist ownership is not the active route's."""
    if active['mode'] != review_mode or bool(active['checklist']) != (mode == 'checklist'):
        _fail('Not the active delivery path')


def sequence_prefix(keys, target):
    """The decisions that precede a review in the active sequence, refused if it is not in the sequence."""
    if target not in keys:
        _fail('Review is outside the active delivery sequence')
    return keys[:keys.index(target)]


def check_predecessor_approvals(fields, previous):
    """Refuse a review not bound to its predecessor's current accepted inputs."""
    if fields['prerequisites'].get(previous['path']) != accepted_inputs(previous):
        _fail('Review requires current predecessor approvals')


def current_target(keys, latest, target, path, binding, *, producing=False):
    """The decisions up to and including the target, refused unless it is the current round and binding of the path."""
    if target not in keys or target not in latest or (not producing and (latest[target][1], latest[target][3]) != (path, binding)):
        _fail('Not the current round and binding for this delivery path')
    return keys[:keys.index(target) + 1]


def verify_sequence(latest, renewals, keys, verified, mode, review_mode, *, review, commit):
    """Verify each decision of a delivery path in order; return the verified rounds by (gate, scope).

    review(link, binding) checks one round and returns it; commit(revision) resolves a revision to the
    exact commit, or not. verified holds rounds already checked and is updated.
    """
    previous_index = -1
    previous = None
    predecessor = None
    slice_writers = set()
    for key in keys:
        if key not in latest:
            _fail(f'Missing predecessor {key}')
        _, link, index, digest = latest[key]
        if index <= previous_index:
            _fail('Dependent review predates a current prerequisite')
        previous_index = index
        current = verified.get(key) or review(link, digest)
        current['path'] = link
        if previous and current['prerequisites'].get(previous['path']) != accepted_inputs(previous):
            _fail('Dependent review was not bound to current accepted prerequisite verdicts')
        previous = current
        if any(not renewed(old, current, event) for old, event in renewals.get(key, ())):
            _fail('Affected approval requires corrected inputs, post-renewal production and applicable new evidence')
        if current['mode'] != review_mode or bool(current.get('checklist')) != (mode == 'checklist'):
            _fail('Review path does not match delivery mode')
        inputs = current['inspection']['inputs']
        gate, scope = key
        revision = inputs.get('revision')
        if gate in ('code', 'final', 'documentation') and 'snapshot' not in inputs:
            if not revision or len(revision) != 40 or commit(revision) != revision:
                _fail('Delivery decisions require an exact commit or immutable snapshot')
        if gate in ('final', 'code') and not current['green']:
            _fail('Require setup and behavior evidence from the current candidate')
        if gate == 'tests' and scope != 'plan':
            staged = scope.startswith('slice-')
            check_proof(inputs, True, staged)
            baseline = revision if staged else inputs.get('baseline_revision')
            proof = inputs['proof']
            for entry in inputs['evidence']:
                if (entry['path'] in (proof['baseline_setup_evidence'], proof['baseline_evidence'])
                        and not matches_baseline(current, entry['sha256'], baseline)):
                    _fail('Baseline evidence belongs to a different revision')
            if predecessor:
                if baseline != predecessor:
                    _fail('Slice test baseline must follow the previous approved GREEN candidate')
            elif not baseline or len(baseline) != 40 or commit(baseline) != baseline:
                _fail('Expected the exact pre-change commit')
        if gate == 'code':
            scope_key = verified[('tests', 'plan')]['inspection']['inputs']['slices'][0] if scope == 'cumulative' else scope
            tests = verified[('tests', scope_key)]['inspection']['inputs']
            if inputs.get('baseline_revision') != tests['baseline_revision' if scope == 'ticket' else 'revision']:
                _fail('Implementation must bind its approved test baseline')
            if scope.startswith('slice-'):
                check_proof(inputs, False)
                if any(inputs['proof'][name] not in current['green'] for name in ('setup_evidence', 'behavior_evidence')):
                    _fail('Slice GREEN must cite the current implementation observations')
                predecessor = revision
                slice_writers.update(current['producer_writers'])
        if scope == 'cumulative':
            if revision != predecessor or any(item['writer'] in slice_writers for item in current['assignments']):
                _fail('Cumulative review must independently approve the last GREEN candidate')
        verified[key] = current
    return verified


def path_mode(fields):
    """The delivery path a round reviews: checklist, or its review mode."""
    return 'checklist' if fields.get('checklist') else fields['mode']
