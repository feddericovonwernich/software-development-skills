"""Check explicit, revision-bound closure evidence without changing the run."""

import json
from pathlib import Path
import re
import subprocess

from ._layout import layout
from .core import Failure, component, load_note, result


def fail(message):
    raise Failure('invalid_closure', message)


def inspect_manifest(path, root, ticket=None):
    from .binding import inspect_binding
    from .review import check_round

    path = Path(path).absolute()
    if path.resolve() != path:
        fail('Closure manifest must not contain symlink aliases')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        fail('Cannot read closure manifest JSON')
    if not isinstance(data, dict):
        fail('Closure manifest must be an object')
    identifier = data.get('ticket')
    component(identifier)
    if ticket is not None and identifier != ticket:
        fail('Closure ticket does not match the requested ticket')
    record = data.get('record')
    if not isinstance(record, str) or not Path(record).is_absolute():
        fail('An absolute pinned delivery record is required')
    opened = layout('open', record, '--worktree', str(root))
    if opened['ticket'] != identifier:
        fail('Closure ticket does not match the pinned run')
    mode = data.get('mode')
    if mode not in ('light', 'full', 'checklist'):
        fail('Mode must be light, full or checklist')
    review_mode = data.get('review_mode') if mode == 'checklist' else mode
    if review_mode not in ('light', 'full'):
        fail('Checklist requires light or full review_mode')
    revision = data.get('revision')
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40}', revision):
        fail('Exact final commit revision is required')
    try:
        head = subprocess.run(['git', '--no-optional-locks', 'rev-parse', '--verify', 'HEAD^{commit}'],
                              cwd=root, capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        fail('Cannot verify the final checkout revision')
    if head != revision:
        fail('Final revision does not match the delivery checkout HEAD')
    for flag in ('replay_required', 'staged', 'architecture_drift', 'test_correction'):
        if type(data.get(flag)) is not bool:
            fail(f'{flag} must be explicitly true or false')
    if 'docs_required' in data and type(data['docs_required']) is not bool:
        fail('docs_required must be true or false')
    baseline_revision = data.get('baseline_revision')
    if mode != 'checklist':
        if not isinstance(baseline_revision, str) or not re.fullmatch(r'[0-9a-f]{40}', baseline_revision):
            fail('Implementation requires the exact baseline revision')
        try:
            subprocess.run(['git', '--no-optional-locks', 'cat-file', '-e', baseline_revision + '^{commit}'],
                           cwd=root, capture_output=True, check=True, timeout=10)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            fail('Baseline revision is unavailable in the delivery checkout')
    checks = data.get('checks')
    if not isinstance(checks, list) or not checks:
        fail('Checks must be a nonempty list')
    names = set()
    for check in checks:
        if (not isinstance(check, dict) or not isinstance(check.get('name'), str) or not check['name'].strip() or
                check.get('status') != 'passed' or
                check.get('revision') != (baseline_revision if check['name'] == 'baseline' else revision) or
                not isinstance(check.get('evidence'), str) or not check['evidence'].strip()):
            fail('Each check must pass on its specified revision and identify retained evidence')
        names.add(check['name'])
    if not {'setup', 'behavior'} <= names:
        fail('Passing setup and behavior checks are required')
    if data['replay_required'] and 'replay' not in names:
        fail('Required replay must pass on the final revision')
    if mode != 'checklist' and (data.get('baseline') not in ('red', 'existing', 'not_applicable') or 'baseline' not in names):
        fail('Implementation requires an explicit baseline classification and retained baseline check')
    if data.get('baseline') == 'not_applicable' and (mode != 'full' or not data['staged']):
        fail('Not Applicable baseline requires a full staged gate')
    if data['staged'] and mode != 'full':
        fail('Staged gates require full mode')
    required = {('final', 'ticket')} if mode in ('light', 'checklist') else {
        ('architecture', 'ticket'), ('tests', 'ticket'), ('code', 'ticket')}
    if data['staged']:
        slices = data.get('slices')
        if (not isinstance(slices, list) or not slices or
                any(not isinstance(s, str) or not re.fullmatch(r'slice-[0-9]{2,6}', s) for s in slices) or
                len(set(slices)) != len(slices)):
            fail('Staged work requires unique slice IDs')
        required = {('architecture', 'ticket'), ('tests', 'plan'), ('code', 'cumulative')}
        required |= {(gate, scope) for scope in slices for gate in ('tests', 'code')}
    if data['architecture_drift'] and mode != 'full':
        fail('Architecture drift requires a full architecture gate')
    if data.get('docs_required'):
        if review_mode != 'full':
            fail('A separate documentation decision requires full review')
        required.add(('documentation', 'ticket'))
    brief_path = Path(opened['ticket_run'])
    if brief_path.resolve() != brief_path or not brief_path.is_file():
        fail('Pinned ticket brief is unavailable or contains symlinks')
    brief, _ = load_note(brief_path)
    if (brief.get('record') != record or brief.get('ticket') != identifier or
            brief.get('run') != opened['run'] or not isinstance(brief.get('rounds'), list)):
        fail('Ticket brief does not match the pinned run')
    latest = {}
    for item in brief['rounds']:
        if not isinstance(item, str):
            fail('Malformed linked round')
        linked = Path(item)
        if not linked.is_absolute() or linked.resolve() != linked:
            fail('Linked round must be a canonical path')
        metadata, _ = load_note(linked)
        gate, scope, number = metadata.get('gate'), metadata.get('scope'), metadata.get('round')
        if (metadata.get('record') != record or metadata.get('ticket') != identifier or
                metadata.get('run') != opened['run'] or not isinstance(gate, str) or
                not isinstance(scope, str) or type(number) is not int or number < 1):
            fail('Linked round identity is invalid')
        options = ['paths', record, gate, str(number)]
        if scope not in ('ticket', 'cumulative'):
            options += ['--scope', scope]
        expected = layout(*options, '--worktree', str(root))
        if expected['round'] != item:
            fail('Linked round path does not match its pinned identity')
        key = (gate, scope)
        if key in latest and latest[key][0] == number:
            fail('Duplicate linked round ordinal')
        if key not in latest or number > latest[key][0]:
            latest[key] = (number, item)
    rounds = data.get('rounds')
    if not isinstance(rounds, list) or not rounds:
        fail('Current bound rounds are required')
    found = set()
    verified = []
    final_evidence = set()
    scoped = {}
    current_fields = {}
    for entry in rounds:
        if not isinstance(entry, dict):
            fail('Round entry must be an object')
        round_path, binding, manifest = entry.get('path'), entry.get('binding'), entry.get('manifest')
        if (not isinstance(round_path, str) or not Path(round_path).is_absolute() or
                not isinstance(manifest, str) or not Path(manifest).is_absolute() or
                not isinstance(binding, str) or not re.fullmatch(r'[0-9a-f]{64}', binding)):
            fail('Each round needs absolute path, binding and binding manifest')
        current = check_round(Path(round_path), binding)
        if (current.get('ticket') != identifier or current.get('record') != record or
                current.get('mode') != review_mode):
            fail('Round identity does not match the pinned closure')
        key = (current.get('gate'), current.get('scope'))
        if latest.get(key) != (current.get('round'), round_path):
            fail('Selected round is not the latest linked round for its gate and scope')
        if key in found:
            fail('Multiple current rounds for the same gate and scope')
        found.add(key)
        current_fields[key] = current
        inspection = inspect_binding(record, manifest, binding)
        inputs = inspection.get('inputs', {})
        if any(not inputs.get(category) for category in ('requirements', 'artifact', 'evidence')):
            fail('Each gate binding requires retained requirements, artifact and evidence')
        if key[0] in ('code', 'final'):
            reviewed_revision = inputs.get('revision')
            if (not isinstance(reviewed_revision, str) or not re.fullmatch(r'[0-9a-f]{40}', reviewed_revision) or
                    reviewed_revision != entry.get('revision')):
                fail('Code and final reviews require the exact revision in their verified binding')
        if (mode != 'checklist' and not data['staged'] and
                key == (('final', 'ticket') if mode == 'light' else ('code', 'ticket')) and
                inputs.get('baseline_revision') != baseline_revision):
            fail('Final review binding must include the exact baseline revision')
        scoped[key] = (entry, {item['path'] for item in inputs['evidence']}, inputs)
        if key in (('final', 'ticket'), ('code', 'ticket'), ('code', 'cumulative')):
            if entry.get('revision') != revision:
                fail('Final review must bind the exact final revision')
            final_evidence.update(item['path'] for item in inputs['evidence'])
        verified.append({'path': round_path, 'binding': binding, 'gate': key[0], 'scope': key[1],
                         'manifest': manifest, 'inspection': inspection})
    if not required <= found:
        fail('Missing required current gate or scoped slice review')
    if any(check['evidence'] not in final_evidence for check in checks):
        fail('Every check must reference evidence in the current final review binding')
    if data['staged']:
        proofs = data.get('slice_proofs')
        if not isinstance(proofs, dict) or set(proofs) != set(slices):
            fail('Every staged slice requires its own proof')
        predecessor = baseline_revision
        for scope in slices:
            proof = proofs[scope]
            if not isinstance(proof, dict) or proof.get('baseline') not in ('red', 'existing', 'not_applicable'):
                fail('Each slice needs a baseline classification')
            for name in ('baseline_revision', 'revision'):
                if not isinstance(proof.get(name), str) or not re.fullmatch(r'[0-9a-f]{40}', proof[name]):
                    fail('Each slice needs exact baseline and candidate revisions')
                try:
                    subprocess.run(['git', '--no-optional-locks', 'cat-file', '-e', proof[name] + '^{commit}'],
                                   cwd=root, capture_output=True, check=True, timeout=10)
                except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    fail('Slice revision is unavailable')
            if proof['baseline_revision'] != predecessor:
                fail('Slice baseline must equal the preceding approved candidate')
            if scoped[('tests', scope)][2].get('revision') != proof['baseline_revision']:
                fail('Slice test review binding must include the exact baseline revision')
            predecessor = proof['revision']
            if (proof.get('baseline_status') != 'passed' or proof.get('baseline_setup_status') != 'passed' or
                    proof.get('setup_status') != 'passed' or proof.get('behavior_status') != 'passed' or
                    any(not isinstance(proof.get(key), str) for key in
                        ('baseline_evidence', 'baseline_setup_evidence', 'setup_evidence', 'behavior_evidence')) or
                    proof.get('baseline_evidence') not in scoped[('tests', scope)][1] or
                    proof.get('baseline_setup_evidence') not in scoped[('tests', scope)][1] or
                    proof.get('setup_evidence') not in scoped[('code', scope)][1] or
                    proof.get('behavior_evidence') not in scoped[('code', scope)][1] or
                    scoped[('code', scope)][0].get('revision') != proof['revision']):
                fail('Slice needs reviewed baseline, successful setup and behavioral proof')
        if predecessor != revision:
            fail('Final staged candidate must equal the final revision')
    renewed = set()
    if data['architecture_drift']:
        renewed.add(('architecture', 'ticket'))
    if data['test_correction']:
        renewed |= {key for key in required if key[0] in (('final',) if review_mode == 'light' else ('tests', 'code'))}
    if renewed:
        previous_rounds = data.get('superseded_rounds')
        if not isinstance(previous_rounds, list):
            fail('Drift and correction require superseded round references')
        superseded = set()
        for previous in previous_rounds:
            if not isinstance(previous, dict) or not isinstance(previous.get('path'), str):
                fail('Invalid superseded round reference')
            old_path = Path(previous['path'])
            if not old_path.is_absolute() or old_path.resolve() != old_path:
                fail('Superseded round path must be canonical')
            old, _ = load_note(old_path)
            key = (old.get('gate'), old.get('scope'))
            current = current_fields.get(key)
            if (current is None or old.get('record') != record or old.get('ticket') != identifier or
                    old.get('binding') != previous.get('binding') or
                    not isinstance(old.get('binding'), str) or not re.fullmatch(r'[0-9a-f]{64}', old['binding']) or
                    type(old.get('round')) is not int or type(current.get('round')) is not int or
                    old['round'] >= current['round']):
                fail('Superseded round does not precede the current approved round')
            superseded.add(key)
        if not renewed <= superseded:
            fail('Affected drift or correction reviews must be renewed')
    return {'ticket': identifier, 'record': record, 'revision': revision, 'mode': mode,
            'rounds': verified, 'checks': checks, 'replay_required': data['replay_required']}


def check(args):
    data = inspect_manifest(args.manifest, args.root)
    return result(data, judgment_required=('Assess evidence completeness, baseline, approvals, current correction and drift bindings, replay authority and semantic coverage.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('manifest')
    action.set_defaults(handler=check)
