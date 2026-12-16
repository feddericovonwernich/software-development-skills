"""Create round records and update their navigation brief."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import yaml

from .._layout import layout, validation_pass
from .._records import publish, render
from ..core import Failure, UniqueSafeLoader, load_note


@contextmanager
def locked(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with validation_pass():
            yield
    finally:
        os.close(fd)


def replace(path, fields, body):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write('---\n' + yaml.safe_dump(fields, allow_unicode=True, sort_keys=False) + '---\n' + body)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def publish_or_recover(path, text):
    content = text.encode('utf-8')
    try:
        publish(path, text)
    except FileExistsError:
        if path.resolve() != path:
            raise Failure('unsafe_path', 'Original path contains a symlink')
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as original:
                content = original.read()
            old_start, old_yaml, old_body = content.decode('utf-8').split('---\n', 2)
            new_start, new_yaml, new_body = text.split('---\n', 2)
            old = yaml.load(old_yaml, Loader=UniqueSafeLoader)
            new = yaml.load(new_yaml, Loader=UniqueSafeLoader)
            if old_start or new_start or not isinstance(old, dict) or not isinstance(new, dict):
                raise ValueError('Invalid metadata')
            for field, pattern in (('factoryBuild', r'sha256:[0-9a-f]{64}|unknown'),
                                   ('factorySourceRevision', r'[0-9a-f]{40}|unknown')):
                if not isinstance(old.get(field), str) or not re.fullmatch(pattern, old.pop(field)):
                    raise ValueError('Invalid producer')
                new.pop(field)
            if old != new or old_body != new_body:
                raise ValueError('Content mismatch')
        except (OSError, UnicodeError, ValueError, KeyError, yaml.YAMLError) as exc:
            raise Failure('original_mismatch', 'Existing original differs from the intended record') from exc
    return hashlib.sha256(content).hexdigest()


def layout_args(record, gate, number, scope):
    args = ['paths', str(record), gate, str(number)]
    if scope not in ('ticket', 'cumulative'):
        args.extend(['--scope', scope])
    return args


def renewal_boundary(event):
    # Reports at a round boundary precede the next round. Legacy renewals
    # cannot establish that a tied report came later.
    if 'after_reports' in event:
        return event['after_rounds'], 0, event['after_reports']
    return event['after_rounds'], 1


def validate_history(brief):
    rounds = brief.get('rounds')
    routes, renewals = brief.get('routes'), brief.get('renewals')
    if (not isinstance(rounds, list) or not isinstance(routes, list) or not isinstance(renewals, list)
            or not isinstance(brief.get('owner'), str) or not brief['owner'].strip()):
        raise Failure('invalid_route', 'Missing delivery owner or routing history')
    if any(not isinstance(link, str) for link in rounds) or (not routes and any(
            Path(link).parent.parent.name != 'inputs' for link in rounds)):
        raise Failure('invalid_route', 'Missing route for registered rounds')
    flags = ('checklist', 'staged', 'docs_required', 'replay_required')
    for events, keys in ((routes, flags), (renewals, ('architecture_drift', 'test_correction'))):
        boundary = 0
        for event in events:
            if (not isinstance(event, dict) or type(event.get('after_rounds')) is not int
                    or not boundary <= event['after_rounds'] <= len(rounds)
                    or not isinstance(event.get('reason'), str) or not event['reason'].strip()
                    or any(type(event.get(k)) is not bool for k in keys)):
                raise Failure('invalid_route', 'Invalid route or renewal event')
            boundary = event['after_rounds']

    reports = brief.get('reports', [])
    if not isinstance(reports, list):
        raise Failure('invalid_report', 'Invalid report history')
    positions = []
    for report in reports:
        position = report.get('after_rounds', 0) if isinstance(report, dict) else None
        if type(position) is not int or not (positions[-1] if positions else 0) <= position <= len(rounds):
            raise Failure('invalid_report', 'Invalid report round history')
        positions.append(position)
    count = 0
    for event in renewals:
        if 'after_reports' not in event:
            continue
        n = event['after_reports']
        if (type(n) is not int or not count <= n <= len(reports)
                or n and positions[n - 1] > event['after_rounds']
                or n < len(reports) and positions[n] < event['after_rounds']):
            raise Failure('invalid_route', 'Invalid renewal report boundary')
        count = n

    frozen = {}

    def check_reference(ref, boundary):
        if (not isinstance(ref, dict) or not isinstance(ref.get('path'), str)
                or ref['path'] not in rounds[:boundary]
                or not isinstance(ref.get('verdicts'), list) or not ref['verdicts']
                or any(not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v)
                       for v in [ref.get('binding'), *ref['verdicts']])):
            raise Failure('invalid_route', 'Invalid renewal approval reference')
        if frozen.setdefault(ref['path'], ref) != ref:
            raise Failure('invalid_route', 'Conflicting frozen approvals')

    previous = {}
    for event in routes:
        predecessor = event.get('predecessor')
        if ('predecessor' in event and (predecessor not in ('present', 'absent') or event['checklist'])
                or predecessor == 'absent' and not event['staged']
                or 'predecessor' in previous and 'predecessor' not in event
                or previous.get('predecessor') == 'absent' and predecessor != 'absent'):
            raise Failure('invalid_route', 'Invalid or lost predecessor assessment')
        if (event.get('mode') not in ('light', 'full')
                or (event['staged'] or event['docs_required']) and (event['mode'] != 'full' or event['checklist'])
                or previous and (previous['checklist'] != event['checklist']
                                 or previous['mode'] == 'full' and event['mode'] != 'full'
                                 or any(previous[k] and not event[k] for k in flags[1:]))):
            raise Failure('invalid_route', 'Invalid delivery route or downgrade')
        replacements = event.get('replacements', {})
        if not isinstance(replacements, dict):
            raise Failure('invalid_route', 'Invalid route replacements')
        for link, ref in replacements.items():
            if not isinstance(link, str) or link not in rounds[:event['after_rounds']]:
                raise Failure('invalid_route', 'Invalid superseded decision')
            check_reference(ref, event['after_rounds'])
        previous = event
    for event in renewals:
        if (not routes or not (event['architecture_drift'] or event['test_correction'])
                or not isinstance(event.get('decisions'), list) or not event['decisions']):
            raise Failure('invalid_route', 'Missing renewal decisions')
        scope = event.get('correction_scope')
        if event['test_correction']:
            if not isinstance(scope, str) or not re.fullmatch(r'ticket|plan|slice-[0-9]{2,6}', scope):
                raise Failure('invalid_route', 'Missing or invalid correction scope')
        elif scope is not None:
            raise Failure('invalid_route', 'Unexpected correction scope')
        for ref in event['decisions']:
            check_reference(ref, event['after_rounds'])
        if event['test_correction']:
            index = int(event['architecture_drift'])
            if len(event['decisions']) <= index:
                raise Failure('invalid_route', 'Missing affected approval')
            link = Path(event['decisions'][index]['path'])
            parent = link.parent.parent
            if not (parent.name in ('tests', 'final') if scope == 'ticket' else
                    parent.name == scope and parent.parent.name == 'tests'):
                raise Failure('invalid_route', 'Correction scope differs from frozen decision')
    return frozen


def route(brief, mode, checklist, reason, *, factory_run, predecessor=None,
          staged=False, docs_required=False, replay_required=False):
    """Routing can escalate, never silently drop a decision or change ticket kind."""
    planning = brief.get('planning')
    if planning:
        if checklist != (planning['role'] == 'Integration checklist'):
            raise Failure('invalid_route', 'Checklist routing must match the planning ticket role')
        replay_required |= planning['replay_required']
    history = brief['routes']
    previous = history[-1] if history else {}
    if predecessor == 'absent':
        mode, staged = 'full', True
    predecessor = predecessor or previous.get('predecessor')
    if checklist and predecessor:
        raise Failure('invalid_route', 'Checklist verification has no implementation predecessor')
    if previous.get('predecessor') == 'absent' and predecessor != 'absent':
        raise Failure('invalid_route', 'Cannot reverse an absent predecessor assessment')
    # Legacy runs with production rounds keep their history; inputs alone are preflight.
    if not checklist and (planning or factory_run) and not predecessor and all(
            Path(link).parent.parent.name == 'inputs' for link in brief['rounds']):
        raise Failure('invalid_route', 'Before production use run route with --predecessor present or absent')
    if (previous and (previous['checklist'] != checklist or
                      (previous['mode'] == 'full' and mode != 'full'))):
        raise Failure('invalid_route', 'Cannot downgrade delivery or switch checklist ownership')
    current = {'mode': mode, 'checklist': checklist,
               'staged': staged or previous.get('staged', False),
               'docs_required': docs_required or previous.get('docs_required', False),
               'replay_required': replay_required or previous.get('replay_required', False)}
    if predecessor:
        current['predecessor'] = predecessor
    if (current['staged'] or current['docs_required']) and (mode != 'full' or checklist):
        raise Failure('invalid_route', 'Staging and documentation require full implementation')
    if any(previous.get(k) != v for k, v in current.items()):
        change = {**current, 'reason': reason, 'after_rounds': len(brief['rounds'])}
        if previous and brief['renewals'] and (previous['mode'], previous['staged']) != (mode, current['staged']):
            from ..review.gate import completed_renewals
            change['replacements'] = completed_renewals(brief, previous)
        history.append(change)
    return history[-1]


def accepted_inputs(fields):
    return {'binding': fields['binding'],
            'verdicts': [item['outcome_sha256'] for item in fields['assignments'] if item.get('outcome_sha256')]}


def check_ordinal(latest, fields):
    key = fields['gate'], fields['scope']
    if fields['round'] <= latest.get(key, 0):
        raise Failure('invalid_round', 'Round numbers must increase within each gate and scope')
    latest[key] = fields['round']


def historical_inputs(ref, current):
    """Late acceptances can insert digests anywhere in assignment order."""
    accepted = iter(current['verdicts'])
    return (ref.keys() == current.keys() and ref['binding'] == current['binding']
            and all(v in accepted for v in ref['verdicts']))


def record_decision(prior, frozen, link, fields):
    """A snapshot can predate later acceptances, but cannot invent or reorder verdicts."""
    if 'manifest' not in fields:
        if link in frozen:
            raise Failure('invalid_round', 'Frozen decision lacks a manifest')
        return
    refs = fields['prerequisites']
    if refs.keys() != prior.keys():
        raise Failure('invalid_round', 'Prerequisites must reference the preceding review rounds')
    for path, ref in refs.items():
        if not historical_inputs(ref, prior[path]):
            raise Failure('invalid_round', 'Prerequisite differs from retained review inputs')
    inputs = accepted_inputs(fields)
    if link in frozen and frozen[link] != {'path': link, **inputs}:
        raise Failure('invalid_round', 'Frozen approval changed')
    prior[link] = inputs


def create(args):
    if args.manifest and (args.inputs or args.review_inputs):
        raise Failure('invalid_manifest', 'Use either a draft or a retained manifest, not both')
    if args.binding is not None and not re.fullmatch(r'[0-9a-f]{64}', args.binding):
        raise Failure('invalid_binding', 'Binding must be a lowercase SHA-256 digest')
    if not args.decision.strip():
        raise Failure('invalid_decision', 'A decision is required')
    record = Path(args.record).resolve()
    opened = layout('open', str(record), '--worktree', str(args.root))
    options = layout_args(record, args.gate, args.number, args.scope)
    paths = layout(*options, '--worktree', str(args.root))
    fields = {'record': str(record), 'gate': args.gate, 'scope': args.scope, 'round': args.number,
              'run': opened['run'], 'ticket': opened['ticket'], 'decision': args.decision,
              'binding': args.binding, 'mode': args.mode, 'assignments': []}
    if args.manifest:
        manifest = Path(args.manifest).absolute()
        if manifest.resolve() != manifest or not manifest.is_relative_to(opened['delivery_root']):
            raise Failure('invalid_manifest', 'Retain the review manifest under the pinned delivery root')
        fields['manifest'] = str(manifest)
    if args.checklist:
        if args.gate != 'final':
            raise Failure('invalid_round', 'Checklist work requires the final gate')
        fields['checklist'] = True
    brief = Path(opened['ticket_run'])
    with locked(brief.parent):
        brief_fields, body = load_note(brief)
        frozen = validate_history(brief_fields)
        if brief_fields.get('record') != str(record) or not isinstance(brief_fields.get('rounds'), list):
            raise Failure('invalid_brief', 'Brief does not match the delivery record')
        from ..handoffs.artifact import require_linked_report
        require_linked_report(brief.parent, brief_fields)
        if paths['round'] in brief_fields['rounds']:
            raise Failure('round_exists', 'Round is already registered')
        if args.gate == 'inputs':
            if args.manifest or args.review_inputs or args.scope != 'ticket':
                raise Failure('invalid_route', 'Inputs are for preflight evidence capture only')
        else:
            if (args.gate not in ('architecture', 'tests', 'code', 'documentation', 'final') or
                    (args.gate == 'final') != (args.mode == 'light' or args.checklist) or
                    (args.scope != 'ticket' and not (
                        (args.gate == 'tests' and args.scope == 'plan') or
                        (args.gate == 'code' and args.scope == 'cumulative') or
                        (args.gate in ('tests', 'code') and args.scope.startswith('slice-'))))):
                raise Failure('invalid_route', 'Gate or scope does not match delivery mode')
            if (args.scope != 'ticket' and brief_fields.get('routes') and not brief_fields['routes'][-1]['staged']
                    and any(Path(link).parent.parent.name in ('tests', 'code') for link in brief_fields['rounds'])):
                raise Failure('invalid_route', 'Record the switch from whole-ticket work with run route --staged')
            from ..planning.ticket import check_planning
            check_planning(opened, brief_fields)
            active = route(brief_fields, args.mode, args.checklist, args.decision,
                           factory_run=opened['factory_run'],
                           staged=args.scope != 'ticket', docs_required=args.gate == 'documentation')
            if active['staged'] and args.scope == 'ticket' and args.gate in ('tests', 'code'):
                raise Failure('invalid_route', 'Use the staged plan, slice and cumulative decisions')
        from ..handoffs.handoff import _round
        latest, prior = {}, {}
        for link in brief_fields['rounds']:
            path = Path(link)
            if path.resolve() != path or not path.is_relative_to(brief.parent):
                raise Failure('invalid_brief', 'Unsafe prerequisite link')
            decision, _, _, _ = _round(path, args.root)
            check_ordinal(latest, decision)
            record_decision(prior, frozen, link, decision)
        check_ordinal(latest, fields)
        from ..review.binding import binding_digest, inspect_binding
        draft = args.inputs or args.review_inputs
        if draft:
            inputs = inspect_binding(record, draft, draft=True)['inputs']
        if args.manifest or args.review_inputs:
            from ..review.review import producers
            if args.manifest:
                inputs = inspect_binding(record, manifest, args.binding)['inputs']
            producers(fields, brief_fields, brief_fields['rounds'], opened, inputs, derive=bool(args.review_inputs))
            fields['accepted_producers'] = inputs.get('producers', [])
            fields['prerequisites'] = prior
            from ..review.gate import verify_predecessors
            verify_predecessors(opened, fields)
        elif args.scope.startswith('slice-'):
            from ..review.gate import verify
            key = ('tests', 'plan')
            plan = verify(opened, 'full', 'full', key, None, None, producing=True)[key]
            if args.scope not in plan['inspection']['inputs']['slices']:
                raise Failure('invalid_gate', 'Slice not in approved plan')
        if draft:
            fields['binding'] = binding_digest(inputs)
            retained = Path(paths['round']).with_name('binding.json')
            text = json.dumps(inputs, ensure_ascii=False, sort_keys=True) + '\n'
            try:
                publish(retained, text)
            except FileExistsError:
                if retained.is_symlink() or not retained.is_file() or retained.read_bytes() != text.encode():
                    raise Failure('original_mismatch', 'Round inputs differ from the retained manifest') from None
            fields['manifest' if args.review_inputs else 'input_manifest'] = str(retained)
        publish_or_recover(Path(paths['round']), render(fields, '# Gate round\n'))
        brief_fields['rounds'].append(paths['round'])
        replace(brief, brief_fields, body)
    return {**fields, 'round_number': fields['round'], 'round': paths['round'], 'brief': str(brief)}


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('create')
    action.add_argument('record')
    action.add_argument('gate')
    action.add_argument('number', type=int)
    action.add_argument('--decision', required=True)
    source = action.add_mutually_exclusive_group(required=True)
    source.add_argument('--binding')
    source.add_argument('--inputs', type=Path, help='Producer draft with ordered retained paths')
    source.add_argument('--review-inputs', type=Path, help='Review draft; derive hashes and accepted producers')
    action.add_argument('--manifest')
    action.add_argument('--checklist', action='store_true')
    action.add_argument('--scope', default='ticket')
    action.add_argument('--mode', choices=('light', 'full'), default='full')
    action.set_defaults(handler=create)
