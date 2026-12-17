"""Select and validate current decisions in the pinned brief, in delivery order."""

from pathlib import Path
import re

from .._layout import validation_pass
from ..core import Failure, result
from ..delivery.gate import read_round
from ..delivery.ticket import read_brief
from ..integrations.git import revision as commit_revision
from ..handoffs.handoff import _round, contributes, retained_inputs, validate_one, writer_ledger
from ..delivery.dispatch import launch_status
from ..delivery.run import _retry_status
from .review import approved_seats, check_round, technical_digest
from ..planning.ticket import check_planning
from ..delivery.round import accepted_inputs, check_ordinal, record_decision, renewal_boundary, validate_history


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
    superseded = {ref['path']: event for event in brief['renewals'] for ref in event['decisions']}
    renewals = {}
    if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket')) or
            not isinstance(brief.get('rounds'), list)):
        fail('Invalid pinned ticket brief')
    latest = {}
    for index, link in enumerate(brief['rounds']):
        if not isinstance(link, str) or not Path(link).is_absolute() or Path(link).resolve() != Path(link):
            fail('Noncanonical round link')
        fields, _, _, _ = _round(link, opened['worktree'])
        key = fields['gate'], fields['scope']
        if fields['record'] != opened['record']:
            fail('Round does not belong to this run')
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
    if not producing and (any(state['held'] for state in _retry_status(Path(opened['delivery_root']), [], violations)) or violations):
        fail('Unresolved or invalid retry ledger')
    if not brief.get('routes'):
        fail('Missing active delivery route')
    active = brief['routes'][-1]
    if (('documentation', 'ticket') in latest and not active['docs_required'] or
            any(scope != 'ticket' for _, scope in latest) and not active['staged'] or
            any(gate not in ('inputs', 'final') for gate, _ in latest) and
            (active['mode'] != 'full' or active['checklist'])):
        fail('Recorded route omits an opened requirement')
    return latest, active, renewals


def _proof(inputs, baseline, staged=False):
    proof = inputs.get('proof')
    names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
    expected = {name + suffix for name in names for suffix in ('_status', '_evidence')}
    if baseline:
        expected.add('baseline')
    evidence = {item['path'] for item in inputs['evidence']}
    if (not isinstance(proof, dict) or set(proof) != expected or any(
            proof[name + '_status'] != 'passed' or not isinstance(proof[name + '_evidence'], str)
            or proof[name + '_evidence'] not in evidence for name in names)):
        fail('Require successful setup and bound observations for the reviewed decision')
    if baseline and proof['baseline'] not in (('red', 'existing', 'not_applicable') if staged else ('red', 'existing')):
        fail('Invalid reviewed baseline classification')


def matches_baseline(fields, digest, revision):
    # An explicit baseline check can share a log with candidate checks.
    revisions = fields['baselines'].get(digest, fields['revisions'].get(digest, ()))
    return all(value == revision for value in revisions)


def renewed(old, replacement, event, checks=()):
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
        _proof(current, baseline, scope.startswith('slice-'))
        names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
        if any(current['proof'][name + '_evidence'] not in fresh for name in names):
            return False
    if gate == 'final' and checks:
        correction = replacement.get('light_correction')
        return (correction is not None and
                all(c['evidence'] == current['proof']['baseline_evidence'] for c in checks if c['name'] == 'baseline'))
    return bool(fresh) and all(c['evidence'] in fresh for c in checks if c['name'] in ('setup', 'behavior'))


def sequence(latest, mode, target, verified, staged=False, docs=False):
    if mode in ('light', 'checklist'):
        return [('final', 'ticket')]
    keys = [('architecture', 'ticket')]
    if staged and target != keys[0]:
        keys.append(('tests', 'plan'))
        if keys[-1] not in latest:
            fail('Missing staged plan')
        _, path, _, binding = latest[keys[-1]]
        plan = check_round(Path(path), binding)
        verified[keys[-1]] = plan
        slices = plan['inspection']['inputs'].get('slices')
        if (not isinstance(slices, list) or not slices or
                any(not isinstance(s, str) or not re.fullmatch(r'slice-[0-9]{2,6}', s) for s in slices) or
                len(set(slices)) != len(slices)):
            fail('Reviewed plan needs ordered unique slice IDs')
        if any(scope.startswith('slice-') and scope not in slices for _, scope in latest):
            fail('Reviewed plan omits an opened slice')
        keys.extend((gate, scope) for scope in slices for gate in ('tests', 'code'))
        keys.append(('code', 'cumulative'))
    else:
        keys.extend([('tests', 'ticket'), ('code', 'ticket')])
    if docs:
        keys.append(('documentation', 'ticket'))
    return keys


def _test_approval(opened, key, renewals):
    """Find the approval protecting these bytes, not an approval for the latest implementation."""
    brief, _ = read_brief(Path(opened['ticket_run']))
    start = max((event['after_rounds'] for _, event in renewals.get(key, ())), default=0)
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
        if approved_seats(link, fields):
            return fields['round'], link, index, fields['binding']
    fail('No approved decision to renew; distinguish initial production from correction')


def affected_decisions(opened, active, drift, scope, correction):
    if active['checklist'] or (drift and active['mode'] != 'full'):
        fail('Correction and drift require applicable implementation decisions')
    latest, _, renewals = current_rounds(opened)
    keys = [('architecture', 'ticket')] if drift else []
    if correction:
        ordered = sequence(latest, active['mode'], None, {}, active['staged'], active['docs_required'])
        target = ('tests' if active['mode'] == 'full' else 'final', scope)
        if target not in ordered:
            fail('Specify --correction-scope with the affected reviewed plan, slice or ticket')
        keys.extend(ordered[ordered.index(target):])
        if scope != 'plan':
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
        try:
            decision = check_round(Path(link), binding)
        except Failure as exc:
            if exc.code in ('review_not_approved', 'review_seats', 'missing_outcome'):
                continue
            raise
        affected.append({'path': link, **accepted_inputs(decision)})
        approved.add(key)
        last = key
    if (drift and ('architecture', 'ticket') not in approved or correction and target not in approved):
        fail('No approved decision to renew; distinguish initial production from correction')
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
            if key not in ({('final', 'ticket')} if active['mode'] == 'light' else
                           {('tests', 'ticket'), ('code', 'ticket')}):
                continue
            _, link, index, binding = latest[key]
            if index < event['after_rounds']:
                fail('Complete the correction before changing routes')
            decision = verify(opened, active['mode'], active['mode'], key, link, binding)[key]
            replacements[old['path']] = {'path': link, **accepted_inputs(decision)}
    return replacements


def _check_dependencies(opened, keys, review=None, slot=None):
    """A pending retry holds consumers of its decision, not unrelated lanes."""
    root = Path(opened['delivery_root'])
    violations = []
    states = _retry_status(root, [], violations)
    if any(v['code'] != 'retry_unknown' for v in violations):
        fail('Invalid retry ledger')
    # dispatch_slot separately requires the exact non-ambiguous upgrade for this slot.
    held = {s['prerequisite'] for s in states if s['held'] and (s['unknown'] or s['prerequisite'] != slot)}
    if not held:
        return
    brief, _ = read_brief(Path(opened['ticket_run']))
    decisions = [{'gate': gate, 'scope': scope} for gate, scope in keys]
    if review:
        decisions.append(review)
    for link in brief['rounds']:
        prior = writer_ledger(link, root, opened['record'])
        if 'manifest' in prior:
            relevant = (prior['gate'], prior['scope']) in keys
        else:
            relevant = any(contributes(prior, decision) for decision in decisions)
        if relevant and any(item.get('prerequisite') in held for item in prior['assignments']):
            fail('Resolve the upstream retry before dependent work')


def verify_predecessors(opened, fields, slot=None):
    """Check the active prefix without requiring verdicts for the review being staffed."""
    target = fields['gate'], fields['scope']
    if fields['gate'] in ('architecture', 'final'):
        _check_dependencies(opened, (), fields, slot)
        return {}
    latest, active, renewals = current_rounds(opened, producing=True)
    if active['mode'] != 'full' or active['checklist']:
        fail('Not the active delivery path')
    verified = {}
    if target == ('tests', 'plan'):
        keys = [('architecture', 'ticket')]
    else:
        keys = sequence(latest, 'full', target, verified, active['staged'], active['docs_required'])
        if target not in keys:
            fail('Review is outside the active delivery sequence')
        keys = keys[:keys.index(target)]
    _check_dependencies(opened, keys, fields, slot)
    _verify_sequence(opened, latest, renewals, keys, verified, 'full', 'full')
    previous = verified[keys[-1]]
    if fields['prerequisites'].get(previous['path']) != accepted_inputs(previous):
        fail('Review requires current predecessor approvals')
    return verified


@validation_pass()
def verify(opened, mode, review_mode, target, path, binding, *, producing=False, slot=None, reports=None):
    latest, active, renewals = current_rounds(opened, producing=producing)
    if active['mode'] != review_mode or active['checklist'] != (mode == 'checklist'):
        fail('Not the active delivery path')
    verified = {}
    keys = sequence(latest, mode, target, verified, active['staged'], active['docs_required'])
    if target not in keys or target not in latest or (not producing and (latest[target][1], latest[target][3]) != (path, binding)):
        fail('Not the current round and binding for this delivery path')
    keys = keys[:keys.index(target) + 1]
    if producing:
        _check_dependencies(opened, keys, slot=slot)
    return _verify_sequence(opened, latest, renewals, keys, verified, mode, review_mode, reports)


def _verify_sequence(opened, latest, renewals, keys, verified, mode, review_mode, reports=None):
    previous_index = -1
    previous = None
    predecessor = None
    slice_writers = set()
    for key in keys:
        if key not in latest:
            fail(f'Missing predecessor {key}')
        _, link, index, digest = latest[key]
        if index <= previous_index:
            fail('Dependent review predates a current prerequisite')
        previous_index = index
        current = verified.get(key) or check_round(Path(link), digest, reports=reports)
        current['path'] = link
        if previous and current['prerequisites'].get(previous['path']) != accepted_inputs(previous):
            fail('Dependent review was not bound to current accepted prerequisite verdicts')
        previous = current
        if any(not renewed(old, current, event) for old, event in renewals.get(key, ())):
            fail('Affected approval requires corrected inputs, post-renewal production and applicable new evidence')
        if current['mode'] != review_mode or bool(current.get('checklist')) != (mode == 'checklist'):
            fail('Review path does not match delivery mode')
        inputs = current['inspection']['inputs']
        gate, scope = key
        revision = inputs.get('revision')
        if gate in ('code', 'final', 'documentation') and 'snapshot' not in inputs:
            if not revision or len(revision) != 40 or commit_revision(opened['worktree'], revision) != revision:
                fail('Delivery decisions require an exact commit or immutable snapshot')
        if gate in ('final', 'code') and not current['green']:
            fail('Require setup and behavior evidence from the current candidate')
        if gate == 'tests' and scope != 'plan':
            staged = scope.startswith('slice-')
            _proof(inputs, True, staged)
            baseline = revision if staged else inputs.get('baseline_revision')
            proof = inputs['proof']
            for entry in inputs['evidence']:
                if (entry['path'] in (proof['baseline_setup_evidence'], proof['baseline_evidence'])
                        and not matches_baseline(current, entry['sha256'], baseline)):
                    fail('Baseline evidence belongs to a different revision')
            if predecessor:
                if baseline != predecessor:
                    fail('Slice test baseline must follow the previous approved GREEN candidate')
            elif not baseline or len(baseline) != 40 or commit_revision(opened['worktree'], baseline) != baseline:
                fail('Expected the exact pre-change commit')
        if gate == 'code':
            scope_key = verified[('tests', 'plan')]['inspection']['inputs']['slices'][0] if scope == 'cumulative' else scope
            tests = verified[('tests', scope_key)]['inspection']['inputs']
            if inputs.get('baseline_revision') != tests['baseline_revision' if scope == 'ticket' else 'revision']:
                fail('Implementation must bind its approved test baseline')
            if scope.startswith('slice-'):
                _proof(inputs, False)
                if any(inputs['proof'][name] not in current['green'] for name in ('setup_evidence', 'behavior_evidence')):
                    fail('Slice GREEN must cite the current implementation observations')
                predecessor = revision
                slice_writers.update(current['producer_writers'])
        if scope == 'cumulative':
            if revision != predecessor or any(item['writer'] in slice_writers for item in current['assignments']):
                fail('Cumulative review must independently approve the last GREEN candidate')
        verified[key] = current
    return verified


def check(args):
    path = Path(args.round_file).absolute()
    fields, _, opened, _ = _round(path, args.root)
    key = fields['gate'], fields['scope']
    mode = 'checklist' if fields.get('checklist') else fields['mode']
    rounds = verify(opened, mode, fields['mode'], key, str(path), args.binding)
    return result(rounds[key], judgment_required=('Determine whether the reviewed decision and scope cover the intended gate.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
