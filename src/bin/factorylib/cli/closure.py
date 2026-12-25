"""Revalidate current decisions, delivery bytes and the orchestrator's retained report."""

import hashlib
import json
from pathlib import Path
import re

from .._layout import layout
from ._final_commit import committed, git, require_final_commit
from .artifact import check_report_fields, current_report
from .binding import checkout_entry
from ..core import component, result
from ..delivery.gate import read_round
from ..delivery.ticket import (
    approved_matrix, check_closure_checks, check_renewal_flags, check_slice_proofs, closure_failure,
    closure_manifest, closure_requirements, effects_unknown, final_decisions,
    parse_closure_manifest, read_brief, require_baseline_classification, require_closure_report, require_narrative,
    required_checks, reuses_report, verified_rounds,
)
from . import _last_look as last_look
from .gate import final_approvals, matches_baseline, renewed, verify
from .hold import holds_at
from .leftover import require_closable
from .review import check_round
from .round import accepted_inputs, validate_history
from .ticket import check_planning


def fail(message):
    raise closure_failure(message)


def _git(root, *args):
    return git(root, *args)


def _commit(root, revision):
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40}', revision):
        fail('Expected a full commit SHA')
    _git(root, 'cat-file', '-e', revision + '^{commit}')


def _head(root):
    return _git(root, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()


def _delivery(root, inputs, revision, final=None):
    """Refuse a checkout that does not hold the reviewed content at `revision`.

    `final` is (delivery root, current decisions) for the final implementation decision, whose commit
    may be a test checkpoint over the reviewed revision (ADR-026); other commits must be the reviewed one.
    """
    reviewed = inputs['revision']
    head = _head(root)
    if 'snapshot' not in inputs:
        if final is None:
            if revision != reviewed or revision != head:
                fail('Final commit does not match review and checkout HEAD')
            _git(root, 'diff', '--quiet', 'HEAD', '--')
            return
        require_final_commit(root, *final, reviewed, revision, head)
        return
    if revision not in (reviewed, head):
        fail('Expected the approved snapshot or its content-preserving checkpoint')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    for name, entry in inputs['snapshot'].items():
        expected = None if entry is None else (entry['mode'], artifacts[entry['artifact']])
        if checkout_entry(root, name) != expected:
            fail(f'Checkout differs from approved snapshot: {name}')
        if revision == head and committed(root, head, name) != expected:
            fail(f'Checkpoint differs from approved snapshot: {name}')


def inspect_manifest(path, root, ticket=None, ticket_path=None):
    path = Path(path).absolute()
    if path.resolve() != path:
        fail('Closure manifest must not contain symlink aliases')
    try:
        raw = path.read_bytes()
        data = parse_closure_manifest(raw)
    except (OSError, UnicodeError, ValueError):
        fail('Cannot read closure manifest JSON')
    if not isinstance(data, dict):
        fail('Closure manifest must be an object')
    identifier = component(data.get('ticket'))
    record = data.get('record')
    if not isinstance(record, str) or not Path(record).is_absolute():
        fail('An absolute pinned delivery record is required')
    opened = layout('open', record)
    if opened['ticket'] != identifier or (ticket is not None and identifier != ticket):
        fail('Ticket differs from pinned delivery')
    if root != Path(opened['planning_root']) and (ticket is not None or root != Path(opened['worktree'])):
        fail('Checkout is not associated with this delivery')
    root = Path(opened['worktree'])
    delivery = Path(opened['delivery_root'])
    if effects_unknown(holds_at(delivery)):
        fail('Unresolved external effect hold')
    brief, _ = read_brief(Path(opened['ticket_run']))
    validate_history(brief)
    check_planning(opened, brief, ticket_path)
    report = current_report(opened, brief)
    revision, checks = data.get('revision'), data.get('checks')
    require_closure_report(report, revision, checks, hashlib.sha256(raw).hexdigest())
    check_report_fields(report, brief)
    verified = _validate(data, opened, brief)
    if ticket_path and opened['factory_run']:
        _retain(delivery, report['closure_sha256'], raw)
    return {'ticket': identifier, 'record': record, 'revision': revision, 'mode': data['mode'],
            'report_sha256': brief['reports'][-1]['sha256'],
            'rounds': verified, 'checks': checks, 'replay_required': data['replay_required']}


def _validate(data, opened, brief, current=None, reports=None):
    root, delivery = Path(opened['worktree']), Path(opened['delivery_root'])
    revision, checks = data.get('revision'), data.get('checks')
    mode = data.get('mode')
    review_mode = closure_requirements(data, brief.get('routes'))
    docs = data.get('docs_required', False)
    baseline = data.get('baseline_revision')
    required = required_checks(data)
    if mode != 'checklist':
        _commit(root, baseline)
        require_baseline_classification(data)
    rounds = data.get('rounds')
    if not isinstance(rounds, list) or not rounds:
        fail('Current bound rounds are required')
    final, last = final_decisions(mode, data['staged'], docs)
    selected = {}
    for entry in rounds:
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str):
            fail('Invalid round entry')
        link = Path(entry['path'])
        if not link.is_relative_to(delivery) or link.resolve() != link:
            fail('Expected canonical in-run round path')
        fields, _ = read_round(link)
        key = fields.get('gate'), fields.get('scope')
        if not all(isinstance(k, str) for k in key) or key in selected:
            fail('Invalid or duplicate selected decision')
        selected[key] = entry
    if last not in selected:
        fail('Missing final decision')
    if current is None:
        current = verify(opened, mode, review_mode, last, selected[last]['path'], selected[last].get('binding'))
    verified = verified_rounds(selected, current, final)
    inputs = current[final]['inspection']['inputs']
    matrix = approved_matrix(data, current, final, baseline)
    _delivery(root, inputs, revision, (delivery, current))
    if docs:
        documentation = current[last]['inspection']['inputs']
        _delivery(root, documentation, documentation['revision'])
    evidence = {item['path']: item['sha256'] for item in inputs['evidence']}
    check_closure_checks(checks, baseline=baseline, revision=revision, evidence=evidence, final=final, current=current,
                         matrix=matrix, required=required,
                         matches_baseline=lambda digest: matches_baseline(current[final], digest, baseline))
    if data['staged']:
        check_slice_proofs(data, current, baseline)
    if require_closable(opened, brief, current, reports) != data.get('last_look'):
        fail('Closure must bind the last look that counts now')
    correction = current[final]['light_correction']
    if correction and 'decisions' not in correction['event']:
        if (not renewed(correction['original'], current[final], correction['event'], checks)
                or inputs['proof']['baseline'] != data['baseline']):
            fail('Corrected light tests require matching fresh baseline and verification checks')
    renewals = brief['renewals']
    check_renewal_flags(data, renewals)
    expected = []
    for event in renewals:
        for original in event['decisions']:
            link = original['path']
            if link not in brief['rounds'][:event['after_rounds']]:
                fail('Prior decision is not linked before the renewal')
            old = check_round(Path(link), original['binding'], reports=reports)
            key = old['gate'], old['scope']
            replacement = current.get(key)
            if replacement is None:
                for route in brief['routes']:
                    ref = route.get('replacements', {}).get(link)
                    if not ref:
                        continue
                    if ref['path'] not in brief['rounds'][event['after_rounds']:route['after_rounds']]:
                        fail('Correction was not completed before escalation')
                    replacement = check_round(Path(ref['path']), ref['binding'], reports=reports)
                    if ((replacement['gate'], replacement['scope']) != key or
                            ref != {'path': ref['path'], **accepted_inputs(replacement)}):
                        fail('Historical replacement approval changed')
                    break
            if not replacement or not renewed(old, replacement, event, checks if key == final else ()):
                fail('Expected a renewed decision for the recorded approval')
            if key == final and mode == 'light' and inputs['proof']['baseline'] != data['baseline']:
                fail('Corrected light baseline differs from final verification')
            expected.append({'path': link, 'binding': old['binding']})
    if data.get('decisions', []) != _decisions(opened, brief, selected[last]['path'], current, final, last, revision):
        fail('Closure must bind the decisions in force with their reviewed ADRs')
    if data.get('superseded_rounds', []) != expected:
        fail('Superseded decisions must match the recorded approved originals in order')
    return verified


def _decisions(opened, brief, link, current, final, last, revision):
    """The delegated decisions this closure binds, each judged by its last review (ADR-045)."""
    if not brief.get('decisions'):
        return []
    from . import decision
    root = Path(opened['worktree'])
    inputs = {key: current[key]['inspection']['inputs'] for key in (final, last)}
    snapshots = [found for found in inputs.values() if 'snapshot' in found]

    def delivered(adr):
        for found in snapshots:
            if found['snapshot'].get(adr):
                return {item['path']: item['sha256'] for item in found['artifact']}[found['snapshot'][adr]['artifact']]
        if 'snapshot' in inputs[final]:
            return None
        state = committed(root, revision, adr)
        return state and state[1]
    return decision.closed_over(opened, brief, last=link, inputs=inputs[last], delivered=delivered)


def _retain(delivery, digest, raw):
    from .._records import publish
    snapshot = delivery / f'closure-{digest}.json'
    try:
        publish(snapshot, raw.decode('utf-8'))
    except FileExistsError:
        if snapshot.is_symlink() or not snapshot.is_file() or snapshot.read_bytes() != raw:
            fail('Conflicting retained closure manifest')
    except UnicodeError:
        fail('Expected a UTF-8 closure manifest')
    return snapshot


def _prepare(args, opened, brief, reports):
    if not brief.get('routes'):
        fail('Record the delivery route before closure')
    approved = final_approvals(opened, brief, reports=reports)
    if approved is None:
        fail('Missing final decision')
    current = approved['current']
    data = closure_manifest(opened['record'], opened['ticket'], brief['routes'][-1], brief['renewals'], current, args.passed,
                            args.baseline, _head(Path(opened['worktree'])))
    look = last_look.counting(opened, brief, last_look.checked_rows(opened, brief, reports), current)
    if look:
        data['last_look'] = last_look.binding(look)
    decisions = _decisions(opened, brief, approved['link'], current, approved['final'], approved['last'], data['revision'])
    if decisions:
        data['decisions'] = decisions
    _validate(data, opened, brief, current, reports)
    return data


def prepare(args):
    from contextlib import nullcontext
    from .artifact import _publish_report, _read_body, _report_name
    from .._records import render
    from .round import locked, publish_or_recover
    from .run import _brief_owner

    opened = layout('open', args.record, '--worktree', args.root)
    root = Path(opened['delivery_root'])
    body = _read_body(args.body)
    require_narrative(body)
    assignment_lock = locked(Path(opened['record']).parent) if opened['factory_run'] else nullcontext()
    with assignment_lock, locked(root):
        brief, _ = read_brief(Path(opened['ticket_run']))
        validate_history(brief)
        owner = _brief_owner(opened, brief)
        if effects_unknown(holds_at(root)):
            fail('Unresolved external effect hold')
        # Replay only linked observations. Publication below requires an exact match
        # for an original left between report creation and the brief update.
        reports = []
        previous = current_report(opened, brief, publishing=True, observations=reports)
        data = _prepare(args, opened, brief, reports)
        raw = json.dumps(data, sort_keys=True, ensure_ascii=False).encode() + b'\n'
        digest = hashlib.sha256(raw).hexdigest()
        manifest = _retain(root, digest, raw)
        fields = {key: data[key] for key in ('record', 'ticket', 'revision', 'checks')}
        fields.update(run=opened['run'], writer=owner['owner'], status='COMPLETE', closure_sha256=digest)
        if 'decisions' in data:
            fields['decisions'] = data['decisions']
        links = brief['reports']
        if reuses_report(previous, digest, owner, links, len(brief['rounds'])):
            link = links[-1]
            publish_or_recover(root / link['path'], render(fields, body))
        else:
            link = _publish_report(opened, _report_name(len(links) + 1), fields, body)
    return {'manifest': str(manifest), 'report': str(root / link['path']), 'report_sha256': link['sha256']}


def check(args):
    data = inspect_manifest(args.manifest, args.root)
    return result(data, judgment_required=('Assess evidence completeness, baseline, approvals, current correction and drift bindings, replay authority and semantic coverage.',))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('prepare')
    action.add_argument('record', type=Path)
    action.add_argument('--body', type=Path, required=True)
    action.add_argument('--passed', nargs=2, action='append', required=True, metavar=('CHECK', 'EVIDENCE'))
    action.add_argument('--baseline', choices=('red', 'existing', 'not_applicable'))
    action.set_defaults(handler=prepare)
    action = actions.add_parser('check')
    action.add_argument('manifest')
    action.set_defaults(handler=check)
