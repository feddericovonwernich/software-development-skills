"""Select and validate current decisions in the pinned brief, in delivery order."""

from pathlib import Path
import re

from .core import Failure, load_note, result
from .handoff import _round
from .review import check_round


def fail(message):
    raise Failure('invalid_gate', message)


def current_rounds(opened):
    brief_path = Path(opened['ticket_run'])
    if brief_path.resolve() != brief_path:
        fail('Unsafe ticket brief')
    brief, _ = load_note(brief_path)
    if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket')) or
            not isinstance(brief.get('rounds'), list)):
        fail('Invalid pinned ticket brief')
    latest = {}
    for index, link in enumerate(brief['rounds']):
        if not isinstance(link, str) or not Path(link).is_absolute() or Path(link).resolve() != Path(link):
            fail('Noncanonical round link')
        fields, _, _, _ = _round(link, opened['worktree'])
        key = fields['gate'], fields['scope']
        if fields['record'] != opened['record'] or (key in latest and latest[key][0] >= fields['round']):
            fail('Round does not belong to this run or ordinals are not increasing')
        latest[key] = fields['round'], link, index, fields['binding']
    return latest


def sequence(latest, mode, target, verified, docs=False):
    if mode in ('light', 'checklist'):
        return [('final', 'ticket')]
    keys = [('architecture', 'ticket')]
    if ('tests', 'plan') in latest and target != keys[0]:
        keys.append(('tests', 'plan'))
        _, path, _, binding = latest[keys[-1]]
        plan = check_round(Path(path), binding)
        verified[keys[-1]] = plan
        slices = plan['inspection']['inputs'].get('slices')
        if (not isinstance(slices, list) or not slices or
                any(not isinstance(s, str) or not re.fullmatch(r'slice-[0-9]{2,6}', s) for s in slices) or
                len(set(slices)) != len(slices)):
            fail('Reviewed plan needs ordered unique slice IDs')
        keys.extend((gate, scope) for scope in slices for gate in ('tests', 'code'))
        keys.append(('code', 'cumulative'))
    else:
        keys.extend([('tests', 'ticket'), ('code', 'ticket')])
    if docs:
        keys.append(('documentation', 'ticket'))
    return keys


def verify(opened, mode, review_mode, target, path, binding):
    latest = current_rounds(opened)
    verified = {}
    keys = sequence(latest, mode, target, verified, target[0] == 'documentation')
    if target not in keys or target not in latest or (latest[target][1], latest[target][3]) != (path, binding):
        fail('Not the current round and binding for this delivery path')
    previous_index = -1
    predecessor = None
    slice_writers = set()
    for key in keys:
        if key not in latest:
            fail(f'Missing predecessor {key}')
        _, link, index, digest = latest[key]
        if index <= previous_index:
            fail('Dependent review predates a current prerequisite')
        previous_index = index
        current = verified.get(key) or check_round(Path(link), digest)
        current['path'] = link
        if current['mode'] != review_mode or bool(current.get('checklist')) != (mode == 'checklist'):
            fail('Review path does not match delivery mode')
        inputs = current['inspection']['inputs']
        gate, scope = key
        revision = inputs.get('revision')
        if gate in ('code', 'final') and (not revision or (len(revision) == 64 and 'snapshot' not in inputs)):
            fail('Code and final decisions require a commit or immutable snapshot')
        if scope.startswith('slice-'):
            proof = inputs.get('proof')
            evidence = {item['path'] for item in inputs['evidence']}
            names = ('baseline_setup', 'baseline') if gate == 'tests' else ('setup', 'behavior')
            expected = {name + suffix for name in names for suffix in ('_status', '_evidence')}
            if gate == 'tests':
                expected.add('baseline')
            if (not revision or not isinstance(proof, dict) or set(proof) != expected or any(
                    proof.get(name + '_status') != 'passed' or not isinstance(proof.get(name + '_evidence'), str) or proof[name + '_evidence'] not in evidence
                    for name in names)):
                fail('Slice requires reviewed setup and behavior observations')
            if gate == 'tests':
                if proof.get('baseline') not in ('red', 'existing', 'not_applicable') or (predecessor and revision != predecessor):
                    fail('Slice test baseline must follow the previous approved GREEN candidate')
            else:
                if inputs.get('baseline_revision') != verified[('tests', scope)]['inspection']['inputs']['revision']:
                    fail('Slice candidate does not bind its approved baseline')
                predecessor = revision
                slice_writers.update(current['producer_writers'])
        if scope == 'cumulative':
            if revision != predecessor or any(item['writer'] in slice_writers for item in current['assignments']):
                fail('Cumulative review must independently approve the last GREEN candidate')
        verified[key] = current
        if key == target:
            break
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
