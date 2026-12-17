"""Revalidate current decisions, delivery bytes and the orchestrator's retained report."""

import hashlib
import json
from pathlib import Path
import re
import subprocess

from .._layout import layout
from ..handoffs.artifact import check_report_fields, current_report
from .binding import checkout_entry
from ..core import Failure, component, result
from ..delivery.gate import read_round
from ..delivery.ticket import parse_closure_manifest, read_brief
from .gate import matches_baseline, renewed, verify
from ..recovery.hold import holds_at
from .review import check_round
from ..delivery.round import accepted_inputs, validate_history
from ..planning.ticket import check_planning


def fail(message):
    raise Failure('invalid_closure', message)


def _git(root, *args):
    try:
        return subprocess.check_output(['git', '--no-optional-locks', '--literal-pathspecs', *args], cwd=root,
                                       stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        fail('Cannot verify delivery checkout revision or scoped content')


def _commit(root, revision):
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40}', revision):
        fail('Expected a full commit SHA')
    _git(root, 'cat-file', '-e', revision + '^{commit}')


def _delivery(root, inputs, revision):
    reviewed = inputs['revision']
    head = _git(root, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    if 'snapshot' not in inputs:
        if revision != reviewed or revision != head:
            fail('Final commit does not match review and checkout HEAD')
        _git(root, 'diff', '--quiet', 'HEAD', '--')
        return
    if revision not in (reviewed, head):
        fail('Expected the approved snapshot or its content-preserving checkpoint')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    for name, entry in inputs['snapshot'].items():
        expected = None if entry is None else (entry['mode'], artifacts[entry['artifact']])
        if checkout_entry(root, name) != expected:
            fail(f'Checkout differs from approved snapshot: {name}')
        if revision == head:
            tree = _git(root, 'ls-tree', '-z', head, '--', name)
            committed = None
            if tree:
                mode, kind, oid = tree.split(b'\t', 1)[0].split()
                if kind != b'blob':
                    fail('Checkpoint path is not a blob')
                committed = mode.decode(), hashlib.sha256(_git(root, 'cat-file', 'blob', oid.decode())).hexdigest()
            if committed != expected:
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
    if any(item['state'] == 'unknown' for item in holds_at(delivery)):
        fail('Unresolved external effect hold')
    brief, _ = read_brief(Path(opened['ticket_run']))
    validate_history(brief)
    check_planning(opened, brief, ticket_path)
    report = current_report(opened, brief)
    revision, checks = data.get('revision'), data.get('checks')
    if (not report or report['status'] != 'COMPLETE' or report.get('revision') != revision or
            report.get('checks') != checks or report.get('closure_sha256') != hashlib.sha256(raw).hexdigest()):
        fail('Current completed verification report must bind this closure, revision and checks')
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
    review_mode = data.get('review_mode') if mode == 'checklist' else mode
    if review_mode not in ('light', 'full'):
        fail('Expected light, full or checklist with review_mode')
    for flag in ('replay_required', 'staged', 'architecture_drift', 'test_correction'):
        if type(data.get(flag)) is not bool:
            fail(f'{flag} must be explicitly true or false')
    docs = data.get('docs_required', False)
    if type(docs) is not bool or (mode != 'full' and (docs or data['staged'] or data['architecture_drift'])):
        fail('Staging, architecture drift and separate documentation require full delivery')
    active = brief['routes'][-1] if brief.get('routes') else {}
    if (active.get('docs_required') is not docs or active.get('staged') is not data['staged'] or
            active.get('replay_required') is not data['replay_required']):
        fail('Closure requirements differ from the active route')
    baseline = data.get('baseline_revision')
    required = {'setup', 'behavior'}
    if data['replay_required']:
        required.add('replay')
    if mode != 'checklist':
        _commit(root, baseline)
        required.add('baseline')
        if data.get('baseline') not in ('red', 'existing') and not (data['staged'] and data.get('baseline') == 'not_applicable'):
            fail('Invalid implementation baseline classification')
    rounds = data.get('rounds')
    if not isinstance(rounds, list) or not rounds:
        fail('Current bound rounds are required')
    final = ('code', 'cumulative' if data['staged'] else 'ticket') if mode == 'full' else ('final', 'ticket')
    last = ('documentation', 'ticket') if docs else final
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
    if selected.keys() != current.keys() or final not in current:
        fail('Expected exactly the current required decisions')
    verified = []
    for key, fields in current.items():
        entry = selected[key]
        inspection = fields['inspection']
        inputs = inspection['inputs']
        if (entry['path'] != fields['path'] or entry.get('manifest') != fields['manifest'] or
                entry.get('binding') != fields['binding']):
            fail('Selected round is not the current reviewed original')
        if key[0] in ('code', 'final') and entry.get('revision') != inputs['revision']:
            fail('Round revision differs from the reviewed content')
        verified.append({**entry, 'gate': key[0], 'scope': key[1], 'inspection': inspection})
    inputs = current[final]['inspection']['inputs']
    if mode != 'checklist' and inputs.get('baseline_revision') != baseline:
        fail('Final review must bind the implementation baseline')
    if mode == 'full' and not data['staged']:
        matrix = current['tests', 'ticket']['inspection']['inputs']
        if matrix['baseline_revision'] != baseline or matrix['proof']['baseline'] != data['baseline']:
            fail('Approved test baseline differs from final verification')
    _delivery(root, inputs, revision)
    if docs:
        documentation = current[last]['inspection']['inputs']
        _delivery(root, documentation, documentation['revision'])
    evidence = {item['path']: item['sha256'] for item in inputs['evidence']}
    names = set()
    if not isinstance(checks, list):
        fail('Expected final verification checks')
    for check in checks:
        if (not isinstance(check, dict) or not isinstance(check.get('name'), str) or not check['name'].strip() or
                check.get('status') != 'passed' or check.get('revision') != (baseline if check['name'] == 'baseline' else revision)
                or not isinstance(check.get('evidence'), str) or check['evidence'] not in evidence):
            fail('Each check must pass on the specified revision with reviewed evidence')
        if check['name'] == 'baseline':
            if not matches_baseline(current[final], evidence[check['evidence']], baseline):
                fail('Baseline evidence belongs to a different revision')
        else:
            eligible = 'green' if check['name'] in ('setup', 'behavior') else 'candidate_evidence'
            if check['evidence'] not in current[final][eligible]:
                fail(f"{check['name']} must cite the current candidate’s verification evidence")
        if (check['name'] == 'baseline' and final == ('code', 'ticket') and current[final]['test_boundary']
                and check['evidence'] != matrix['proof']['baseline_evidence']
                and check['evidence'] not in current[final]['green']):
            fail('Use the corrected matrix baseline or a current combined verification observation')
        names.add(check['name'])
    if not required <= names:
        fail('Missing required verification checks')
    if data['staged']:
        slices = current[('tests', 'plan')]['inspection']['inputs']['slices']
        proofs = data.get('slice_proofs')
        if data.get('slices') != slices or not isinstance(proofs, dict) or set(proofs) != set(slices):
            fail('Closure must cover the approved slice plan')
        previous = baseline
        for scope in slices:
            tests = current[('tests', scope)]['inspection']['inputs']
            code = current[('code', scope)]['inspection']['inputs']
            if tests['revision'] != previous or proofs[scope] != {**tests['proof'], **code['proof'],
                                                                'baseline_revision': previous, 'revision': code['revision']}:
                fail('Slice proof differs from the reviewed baseline and GREEN observations')
            previous = code['revision']
    correction = current[final]['light_correction']
    if correction and 'decisions' not in correction['event']:
        if (not renewed(correction['original'], current[final], correction['event'], checks)
                or inputs['proof']['baseline'] != data['baseline']):
            fail('Corrected light tests require matching fresh baseline and verification checks')
    renewals = brief['renewals']
    for flag in ('architecture_drift', 'test_correction'):
        if data[flag] != any(event[flag] for event in renewals):
            fail('Drift and correction must match the recorded renewal history')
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
    if data.get('superseded_rounds', []) != expected:
        fail('Superseded decisions must match the recorded approved originals in order')
    return verified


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
    route = brief['routes'][-1]
    mode = 'checklist' if route['checklist'] else route['mode']
    final = ('code', 'cumulative' if route['staged'] else 'ticket') if mode == 'full' else ('final', 'ticket')
    last = ('documentation', 'ticket') if route['docs_required'] else final
    for link in reversed(brief['rounds']):
        fields, _ = read_round(Path(link))
        if (fields.get('gate'), fields.get('scope')) == last:
            current = verify(opened, mode, route['mode'], last, link, fields.get('binding'), reports=reports)
            break
    else:
        fail('Missing final decision')

    inputs = {key: entry['inspection']['inputs'] for key, entry in current.items()}
    revision = inputs[final]['revision']
    rounds = []
    for key, entry in current.items():
        item = {name: entry[name] for name in ('path', 'manifest', 'binding')}
        if key[0] in ('code', 'final'):
            item['revision'] = inputs[key]['revision']
        rounds.append(item)
    data = dict(record=opened['record'], ticket=opened['ticket'], revision=revision, mode=mode, rounds=rounds)
    for key in ('staged', 'replay_required', 'docs_required'):
        data[key] = route[key]
    for key in ('architecture_drift', 'test_correction'):
        data[key] = any(event[key] for event in brief['renewals'])
    data['superseded_rounds'] = [{'path': ref['path'], 'binding': ref['binding']}
                                 for event in brief['renewals'] for ref in event['decisions']]
    if mode == 'checklist':
        data['review_mode'] = route['mode']
    else:
        data['baseline_revision'] = inputs[final].get('baseline_revision')
        if route['staged']:
            slices = data['slices'] = inputs['tests', 'plan']['slices']
            data['slice_proofs'] = {}
            for scope in slices:
                tests, code = inputs['tests', scope], inputs['code', scope]
                data['slice_proofs'][scope] = {**tests['proof'], **code['proof'],
                                               'baseline_revision': tests['revision'], 'revision': code['revision']}
            data['baseline'] = inputs['tests', slices[0]]['proof']['baseline']
        elif mode == 'full':
            data['baseline'] = inputs['tests', 'ticket']['proof']['baseline']
        else:
            data['baseline'] = inputs[final].get('proof', {}).get('baseline') or args.baseline
    if args.baseline and data.get('baseline') != args.baseline:
        fail('Baseline differs from the approved decision')
    data['checks'] = [dict(name=name, evidence=path, status='passed',
                           revision=data.get('baseline_revision') if name == 'baseline' else revision)
                      for name, path in args.passed]
    _validate(data, opened, brief, current, reports)
    return data


def prepare(args):
    from contextlib import nullcontext
    from ..handoffs.artifact import _publish_report, _read_body, _report_name
    from .._records import render
    from ..delivery.round import locked, publish_or_recover
    from ..delivery.run import _brief_owner

    opened = layout('open', args.record, '--worktree', args.root)
    root = Path(opened['delivery_root'])
    body = _read_body(args.body)
    if not body.strip() or body.lstrip('\ufeff \t\n').splitlines()[:1] == ['---']:
        fail('Supply a verification narrative without frontmatter')
    assignment_lock = locked(Path(opened['record']).parent) if opened['factory_run'] else nullcontext()
    with assignment_lock, locked(root):
        brief, _ = read_brief(Path(opened['ticket_run']))
        validate_history(brief)
        owner = _brief_owner(opened, brief)
        if any(item['state'] == 'unknown' for item in holds_at(root)):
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
        links = brief['reports']
        if (previous and previous.get('closure_sha256') == digest and previous['writer'] == owner['owner']
                and previous['status'] == 'COMPLETE' and len(links) > owner['after_reports']
                and links[-1]['after_rounds'] == len(brief['rounds'])):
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
