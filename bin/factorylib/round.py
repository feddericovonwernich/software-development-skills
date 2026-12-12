"""Create round records and update their navigation brief."""

from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import re
import tempfile

import yaml

from ._layout import layout
from ._records import publish, render
from .core import Failure, UniqueSafeLoader, load_note


@contextmanager
def locked(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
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


def route(brief, mode, checklist, reason, *, staged=False, docs_required=False, replay_required=False):
    """Routing can escalate, never silently drop a decision or change ticket kind."""
    history = brief.get('routes')
    if not isinstance(history, list) or not isinstance(brief.get('renewals'), list):
        raise Failure('invalid_route', 'Use the original workflow for a brief without routing history')
    previous = history[-1] if history else {}
    if (previous and (previous['checklist'] != checklist or
                      (previous['mode'] == 'full' and mode != 'full'))):
        raise Failure('invalid_route', 'Cannot downgrade delivery or switch checklist ownership')
    current = {'mode': mode, 'checklist': checklist,
               'staged': staged or previous.get('staged', False),
               'docs_required': docs_required or previous.get('docs_required', False),
               'replay_required': replay_required or previous.get('replay_required', False)}
    if (current['staged'] or current['docs_required']) and (mode != 'full' or checklist):
        raise Failure('invalid_route', 'Staging and documentation require full implementation')
    if any(previous.get(k) != v for k, v in current.items()):
        history.append({**current, 'reason': reason, 'after_rounds': len(brief['rounds'])})
    return history[-1]


def accepted_inputs(fields):
    return {'binding': fields['binding'],
            'verdicts': [item.get('outcome_sha256') for item in fields['assignments']]}


def create(args):
    if not re.fullmatch(r'[0-9a-f]{64}', args.binding):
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
        from .binding import inspect_binding
        manifest = Path(args.manifest).absolute()
        if manifest.resolve() != manifest or not manifest.is_relative_to(opened['delivery_root']):
            raise Failure('invalid_manifest', 'Retain the review manifest under the pinned delivery root')
        inspect_binding(record, manifest, args.binding)
        fields['manifest'] = str(manifest)
    if args.checklist:
        if args.gate != 'final':
            raise Failure('invalid_round', 'Checklist work requires the final gate')
        fields['checklist'] = True
    brief = Path(opened['ticket_run'])
    with locked(brief.parent):
        brief_fields, body = load_note(brief)
        if brief_fields.get('record') != str(record) or not isinstance(brief_fields.get('rounds'), list):
            raise Failure('invalid_brief', 'Brief does not match the delivery record')
        if paths['round'] in brief_fields['rounds']:
            raise Failure('round_exists', 'Round is already registered')
        if args.gate == 'inputs':
            if args.manifest or args.scope != 'ticket':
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
            active = route(brief_fields, args.mode, args.checklist, args.decision,
                           staged=args.scope != 'ticket', docs_required=args.gate == 'documentation')
            if active['staged'] and args.scope == 'ticket' and args.gate in ('tests', 'code'):
                raise Failure('invalid_route', 'Use the staged plan, slice and cumulative decisions')
        if args.manifest:
            # Freeze accepted verdicts, not timestamps or mutable round bodies.
            fields['prerequisites'] = {}
            for link in brief_fields['rounds']:
                prior = Path(link)
                if prior.resolve() != prior or not prior.is_relative_to(brief.parent):
                    raise Failure('invalid_brief', 'Unsafe prerequisite link')
                decision, _ = load_note(prior)
                if 'manifest' in decision:
                    fields['prerequisites'][link] = accepted_inputs(decision)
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
    action.add_argument('--binding', required=True)
    action.add_argument('--manifest')
    action.add_argument('--checklist', action='store_true')
    action.add_argument('--scope', default='ticket')
    action.add_argument('--mode', choices=('light', 'full'), default='full')
    action.set_defaults(handler=create)
