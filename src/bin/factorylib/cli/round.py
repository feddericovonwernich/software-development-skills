"""Create round records and update their navigation brief."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

import yaml

from .._layout import layout, validation_pass
from .._records import publish, render
from ..core import Failure, parse_frontmatter
# Other commands ask the round rules they share through this module.
from ..delivery.gate import (
    PROOF_RULE, RULING_RULE, accepted_inputs, admit_round, check_brief_record, check_checklist_round, check_ordinal,
    check_planned_slice, check_round_request, check_staged_scope, check_unregistered, historical_inputs, record_decision,
    route_change, validate_history,
)
from ..delivery.ticket import (
    brief_intake, read_brief, require_pinned_intake, require_reviewed_decisions, require_reviewed_intake,
)


@contextmanager
def locked(directory, wait=None):
    """Hold a directory's lock, waiting for as long as it takes, or for so many seconds."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        limit = None if wait is None else time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if limit is None else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.monotonic() >= limit:
                    raise Failure('busy', f'Another factory command holds {directory}; run this again when it ends') from None
                time.sleep(0.2)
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
            old = parse_frontmatter(old_yaml)
            new = parse_frontmatter(new_yaml)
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


def route(brief, mode, checklist, reason, *, factory_run, predecessor=None,
          staged=False, docs_required=False, replay_required=False):
    """Record the route the GateRound model decides in the brief; return the active route."""
    def replacements(previous):
        from .gate import completed_renewals
        return completed_renewals(brief, previous)
    change = route_change(brief, mode, checklist, reason, factory_run=factory_run, predecessor=predecessor,
                          staged=staged, docs_required=docs_required, replay_required=replay_required,
                          replacements=replacements)
    if change is not None:
        brief['routes'].append(change)
    return brief['routes'][-1]


def started_intake(opened, brief):
    """The intake text the delivery is built from: the one its brief pins, or the note that a dispatch of an earlier release names."""
    pinned = brief_intake(brief)
    if pinned or not opened['factory_run']:
        return pinned
    from ._ticket_dispatches import _dispatches
    rows = _dispatches(opened['factory_run'], opened['run'], opened['ticket'])
    return next((row[2]['intake'] for row in sorted(rows, key=lambda row: row[0]) if row[2].get('intake')), None)


def create(args):
    check_round_request(args.binding, args.decision, manifest=args.manifest, draft=args.inputs or args.review_inputs)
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
        check_checklist_round(args.gate)
        fields['checklist'] = True
    from . import _checked
    brief = Path(opened['ticket_run'])
    with locked(brief.parent):
        brief_fields, body = read_brief(brief)
        frozen = validate_history(brief_fields)
        check_brief_record(brief_fields, str(record))
        require_pinned_intake(brief_fields, 'open a round')
        from .artifact import owner_reports, require_linked_report
        require_linked_report(brief.parent, brief_fields)
        from ..delivery.ticket import require_no_handoff
        require_no_handoff(*owner_reports(opened, brief_fields), 'round')  # A round would outdate the handoff.
        check_unregistered(brief_fields['rounds'], paths['round'])
        admit_round(args.gate, args.scope, args.mode, args.checklist,
                    retained=bool(args.manifest or args.review_inputs), brief=brief_fields)
        if args.gate != 'inputs':
            from .ticket import check_planning
            check_planning(opened, brief_fields)
            active = route(brief_fields, args.mode, args.checklist, args.decision,
                           factory_run=opened['factory_run'],
                           staged=args.scope != 'ticket', docs_required=args.gate == 'documentation')
            check_staged_scope(active, args.gate, args.scope)
            _checked.require_settled_checkers(opened, brief_fields)
        from .handoff import _round
        latest, prior, superseded = {}, {}, None
        for link in brief_fields['rounds']:
            path = Path(link)
            if path.resolve() != path or not path.is_relative_to(brief.parent):
                raise Failure('invalid_brief', 'Unsafe prerequisite link')
            decision, _, _, _ = _round(path, args.root)
            check_ordinal(latest, decision)
            record_decision(prior, frozen, link, decision)
            if (decision.get('gate'), decision.get('scope')) == (args.gate, args.scope):
                superseded = path, decision
        if superseded:
            from .retry import check_registered_preparations
            check_registered_preparations(opened['delivery_root'], superseded[0], superseded[1].get('assignments', []))
        check_ordinal(latest, fields)
        from .binding import binding_digest, inspect_binding
        draft = args.inputs or args.review_inputs
        if draft:
            inputs = inspect_binding(record, draft, draft=True)['inputs']
        if args.manifest or args.review_inputs:
            from .review import producers
            if args.manifest:
                inputs = inspect_binding(record, manifest, args.binding)['inputs']
            _, _, provenance = producers(fields, brief_fields, brief_fields['rounds'], opened, inputs,
                                         derive=bool(args.review_inputs))
            from . import decision
            bound, decisions = decision.bound_digests(inputs), decision.view(opened, brief_fields)
            if args.gate != 'inputs':
                require_reviewed_intake(args.gate, args.scope, active, started_intake(opened, brief_fields), decision.bound_digests(inputs, 'requirements'))
            if decisions:
                require_reviewed_decisions(decisions, bound)
                decision.require_complete(opened, decisions)
                fields['decisions'] = decisions  # What each review dispatch of this round lists.
            fields['accepted_producers'] = inputs.get('producers', [])
            fields['prerequisites'] = prior
            # A review round created now holds its proof to execution output (ADR-025).
            fields['proof_rule'] = PROOF_RULE
            if _checked.governed(opened, fields):
                fields['ruling_rule'] = RULING_RULE  # A checker decides what blocks it (ADR-051).
            _checked.admit_round(opened, brief_fields, fields, inputs)
            from .gate import verify_predecessors
            verify_predecessors(opened, fields, preflight={**fields, 'inspection': {'inputs': inputs}, **provenance})
        elif args.scope.startswith('slice-'):
            from .gate import verify
            key = ('tests', 'plan')
            plan = verify(opened, 'full', 'full', key, None, None, producing=True)[key]
            check_planned_slice(args.scope, plan)
        if not (args.manifest or args.review_inputs):
            _checked.admit_round(opened, brief_fields, fields)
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
