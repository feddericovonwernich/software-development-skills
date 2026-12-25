"""Validate and explicitly accept immutable assignment handoffs."""

import hashlib
import json
from pathlib import Path, PurePosixPath

from . import _progress, _scratch
from .._layout import layout
from .._records import publish
from ._publication import verify_receipt
from .artifact import _assignment
from .binding import inspect_binding
from ..core import Failure, component, json_safe, result
# REVIEW_SEATS, check_approval_evidence, contributes and plan_review stay importable here for review and gate.
from ..delivery.assignment import (
    CHECKER, LAST_LOOK, REVIEW_LANES, REVIEW_SEATS, SHA256, check_approval_evidence, check_evidence_list, check_evidence_reference,
    check_findings, check_ruling_record, check_verdict, check_verdict_evidence, check_writer_ledger, contributes, handoff_view, plan_review, read_dispatch, read_outcome,
    read_validation,
    require_accepted_digest, require_attempt, require_attestation, require_complete_evidence, require_independent,
    require_latest_round, require_mutable_round, require_outcome_identity, require_outcome_status,
    require_production_history, require_producer_snapshot, require_seat, require_sha256, require_unfrozen_producer,
    requires_production_history, slice_predecessor, test_correction, writer_conflict,
)
from ..delivery.gate import VERDICTS, accepted_digests_valid, is_checked, read_round, round_pinned, round_shape_valid
from ..delivery.ticket import read_brief
from .evidence import _reject_symlinks
from .round import accepted_inputs, historical_inputs, locked, replace, validate_history


_SHA = SHA256
_REVIEWERS = REVIEW_LANES


def _round(path, worktree=None):
    path = Path(path).absolute()
    _reject_symlinks(path, 'Round path contains a symlink')
    if not path.is_file():
        raise Failure('invalid_round', 'Round record is unavailable')
    fields, body = read_round(path)
    try:
        if not round_shape_valid(fields):
            raise Failure('invalid_round', 'Invalid round gate, scope or ordinal')
        record = Path(fields['record'])
        options = ['open', str(record)]
        if worktree is not None:
            options += ['--worktree', str(worktree)]
        opened = layout(*options)
        tree = Path(opened['worktree'])
        if worktree is not None and tree != Path(worktree).resolve():
            raise Failure('invalid_round', 'Worktree differs from the delivery pin')
        scope = fields['scope']
        paths = ['paths', str(record), fields['gate'], str(fields['round'])]
        if scope not in ('ticket', 'cumulative'):
            paths += ['--scope', scope]
        expected = layout(*paths, '--worktree', str(tree))
        if not round_pinned(fields, str(path), expected, opened):
            raise Failure('invalid_round', 'Round identity or binding does not match the delivery pin')
        if not accepted_digests_valid(fields['assignments']):
            raise Failure('invalid_round', 'Invalid assignment or accepted digest')
        if 'input_manifest' in fields:
            manifest = path.with_name('binding.json')
            if fields['input_manifest'] != str(manifest) or 'manifest' in fields:
                raise Failure('invalid_manifest', 'Expected the pinned producer input manifest')
            inspect_binding(record, manifest, fields['binding'])
        if 'manifest' in fields or 'prerequisites' in fields or 'accepted_producers' in fields:
            refs = fields.get('prerequisites')
            if 'manifest' not in fields or not isinstance(refs, dict):
                raise Failure('invalid_round', 'Review requires a prerequisite mapping')
            for link, ref in refs.items():
                if (not isinstance(link, str) or not Path(link).is_relative_to(opened['delivery_root'])
                        or '..' in Path(link).parts or link == str(path)
                        or not isinstance(ref, dict) or set(ref) != {'binding', 'verdicts'}
                        or not isinstance(ref['verdicts'], list)
                        or any(not isinstance(v, str) or not _SHA.fullmatch(v)
                               for v in [ref['binding'], *ref['verdicts']])):
                    raise Failure('invalid_round', 'Invalid prerequisite approval reference')
    except (KeyError, TypeError, ValueError) as exc:
        raise Failure('invalid_round', 'Invalid round record') from exc
    return fields, body, opened, tree


def retained_inputs(fields, root):
    """Verify retained bytes without treating a historical decision as current."""
    _evidence(fields.get('evidence', []), root)
    if 'manifest' not in fields and 'prerequisites' not in fields:
        return None
    manifest = fields.get('manifest')
    if (not isinstance(manifest, str) or not Path(manifest).is_relative_to(root)
            or Path(manifest).resolve() != Path(manifest)):
        raise Failure('invalid_manifest', 'Unsafe or missing review manifest')
    inspection = inspect_binding(fields['record'], manifest, fields['binding'])
    require_producer_snapshot(fields, inspection['inputs'])
    return inspection


def review_inputs(paths, root):
    fields, _ = read_round(Path(paths['round']))
    inspection = (inspect_binding(fields['record'], fields['input_manifest'], fields['binding']) if fields['gate'] == LAST_LOOK
                  else retained_inputs(fields, root))
    if inspection is None:
        raise Failure('invalid_round', 'Approval requires a retained review binding')
    return inspection['inputs']


def bound_evidence(paths, root):
    return review_inputs(paths, root)['evidence']


def _evidence(items, root):
    check_evidence_list(items)
    for entry in items:
        check_evidence_reference(entry)
        relative = PurePosixPath(entry['path'])
        if relative.is_absolute() or not relative.parts or any(p in ('', '.', '..') for p in relative.parts):
            raise Failure('invalid_evidence', 'Evidence path must be relative to the delivery root')
        path = root.joinpath(*relative.parts)
        _reject_symlinks(path, 'Evidence path contains a symlink', code='invalid_evidence')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            raise Failure('invalid_evidence', 'Evidence is missing or its digest changed')


def _validate_verdict(metadata, body, root, dispatch, checked, accepted=False):
    """Refuse a verdict or ruling that is not what its round asks for. checked: whether a checker rules on it (ADR-051).
    Until it is accepted, what the factory gave the lane must still be what it read. A later loss changes nothing it read."""
    if not accepted and (checked or metadata['role'] == CHECKER):
        from ._review_packet import lane_sources
        try:
            list(lane_sources(dict(dispatch=dispatch)))
        except Failure as exc:
            raise Failure('lane_source_changed', str(exc)) from exc
    if metadata['role'] == CHECKER:
        return check_ruling_record(metadata, body, read_dispatch(Path(dispatch))[0])
    check_verdict(metadata, body, VERDICTS)
    if checked and metadata.get('findings') != check_findings(metadata['verdict'], metadata.get('findings')):
        raise Failure('invalid_verdict', 'A verdict of a checked round keeps its findings as its publication gave them')
    evidence = metadata.get('evidence', [])
    _evidence(evidence, root)
    check_verdict_evidence(metadata, evidence)


def _independent(opened, brief, writer):
    from ._ticket_ownership import ownership
    require_independent(ownership(opened, brief), writer)


def _validate(path, assignment, attempt, worktree=None):
    return _read(path, assignment, attempt, worktree)[:2]


def _read(path, assignment, attempt, worktree=None):
    """A validated original: its metadata, its digest and its body, all from the same bytes."""
    component(assignment)
    require_attempt(attempt)
    fields, _, opened, tree = _round(path, worktree)
    try:
        identity, paths = _assignment(fields['record'], str(tree), fields['gate'], fields['scope'],
                                      fields['round'], assignment_id=assignment, attempt=attempt)
        settlement = Path(paths['dispatch'] + '.settled.md')
        if settlement.exists() or settlement.is_symlink():
            raise Failure('launch_conflict', 'Retired outcomes cannot be accepted')
        outcome = Path(paths['outcome'])
        _reject_symlinks(outcome, 'Outcome path contains a symlink')
        if not outcome.is_file():
            raise Failure('missing_outcome', 'Assigned outcome is unavailable')
        raw = outcome.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        metadata, body = read_outcome(outcome, raw=raw)
        require_outcome_identity(metadata, identity)
        entry = next(item for item in fields['assignments'] if item.get('assignment') == assignment and item.get('attempt') == attempt)
        require_accepted_digest(entry.get('outcome_sha256'), digest)
        status = metadata.get('status')
        require_outcome_status(status)
        brief, _ = read_brief(Path(opened['ticket_run']))
        _independent(opened, brief, identity['writer'])
        root = Path(opened['delivery_root'])
        if identity['role'] in _REVIEWERS:
            _validate_verdict(metadata, body, root, paths['dispatch'], is_checked(fields), 'outcome_sha256' in entry)
        else:
            evidence = metadata.get('evidence', [])
            _evidence(evidence, root)
            require_complete_evidence(status, evidence)
        verify_receipt(entry, metadata, digest)
        if identity['role'] not in _REVIEWERS:
            dispatch, _ = read_dispatch(Path(paths['dispatch']))
            _progress.validate(tree, dispatch, metadata, 'outcome_sha256' in entry)
        return metadata, digest, body
    except (OSError, UnicodeError, KeyError, StopIteration, TypeError) as exc:
        raise Failure('invalid_handoff', 'Cannot validate assignment handoff') from exc


def validate_one(path: Path, assignment: str, attempt: int):
    return _validate(path, assignment, attempt)[0]


def _validation(metadata, digest):
    return result({'outcome': metadata, 'sha256': digest}, judgment_required=('Verify actual writer attribution, allowed changes, technical meaning and fresh-context isolation.',))


def validate(args):
    return _validation(*_validate(args.round_file, args.assignment, args.attempt, args.root))


def read(args):
    """Validate one handoff, save the complete validation in its scratch directory and show what a decision needs.

    Reading accepts nothing: `accept --validation` compares the saved file with a validation of its own.
    """
    metadata, digest, body = _read(args.round_file, args.assignment, args.attempt, args.root)
    validation = _validation(metadata, digest)
    root = Path(_round(args.round_file, args.root)[2]['delivery_root'])
    # One file per attempt and digest, so that reading another original never replaces this one.
    path = _scratch.create(root, args.assignment) / f'validation-{args.attempt}-{digest}.json'
    try:
        publish(path, json.dumps(json_safe(validation), ensure_ascii=False, allow_nan=False) + '\n')
    except FileExistsError:
        _check_validation(path, path.parent, validation)
    view = handoff_view(metadata, body, digest=digest, validation=path, judgments=validation['judgment_required'])
    return result({'view': view, 'validation': str(path), 'sha256': digest}, judgment_required=validation['judgment_required'])


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate validation field')
    return obj


def _check_validation(file, scratch, current):
    path = file.absolute()
    if '..' in path.parts or not path.is_relative_to(scratch):
        raise Failure('unsafe_path', 'Save handoff validation in the assigned scratch directory')
    _reject_symlinks(path, 'Validation path contains a symlink')
    if not path.is_file():
        raise Failure('invalid_validation', 'Saved handoff validation is unavailable')
    try:
        saved = read_validation(path, object_pairs_hook=_unique_object)
        # Compare JSON types too: Python considers true, 1 and 1.0 equal.
        if json.dumps(saved, sort_keys=True) != json.dumps(json_safe(current), sort_keys=True):
            raise Failure('attestation_mismatch', 'Saved validation differs from the current handoff')
    except (ValueError, RecursionError) as exc:
        raise Failure('invalid_validation', 'Expected complete handoff validate JSON') from exc


def writer_ledger(link, root, record):
    path = Path(link)
    if path.resolve() != path or not path.is_relative_to(root):
        raise Failure('invalid_brief', 'Unsafe writer history')
    ledger, _ = read_round(path)
    check_writer_ledger(ledger, record)
    return ledger


def production_inputs(ledgers, fields, root, retained=None):
    """Resolve decisions preceding the author or fixer in delivery order.

    retained(link, ledger, root) reads a decision's retained inputs; a check of a whole history passes one that
    reads each round once (ADR-037).
    """
    retained = retained or (lambda link, ledger, root: retained_inputs(ledger, root))
    scope = fields['scope']
    refs = {}

    def include(gate, target):
        pair = ledgers.get((gate, target))
        if not pair or not pair[1].get('manifest'):
            raise Failure('invalid_gate', f'Missing approved {gate}/{target} before production')
        link, fields = pair
        refs[link] = accepted_inputs(fields)
        return pair

    if fields['gate'] == 'code':
        include('tests', scope)
        return refs
    if fields['gate'] == 'documentation':
        include('code', 'cumulative' if ('tests', 'plan') in ledgers else 'ticket')
        return refs
    include('architecture', 'ticket')
    if scope.startswith('slice-'):
        link, plan = include('tests', 'plan')
        previous = slice_predecessor(retained(link, plan, root)['inputs'].get('slices'), scope)
        if previous is not None:
            include('code', previous)
    return refs


def check_production_history(fields, ledgers, root, retained=None):
    if not requires_production_history(fields):
        return
    require_production_history(fields, production_inputs(ledgers, fields, root, retained), historical_inputs)


def check_writer(fields, role, writer, history, correcting_light=False):
    for prior_gate, prior_scope, item in history:
        if writer != item.get('writer'):
            continue
        conflict = writer_conflict(fields, role, prior_gate, prior_scope, item.get('role'), correcting_light)
        if conflict is None:
            continue
        if 'outcome_sha256' not in item:
            from .dispatch import never_launched
            if never_launched(item):
                continue
        raise conflict


def require_mutable(brief, path, fields, role, writer, opened, *, launching=False):
    root = opened['delivery_root']
    frozen = validate_history(brief)
    link = str(path)
    require_mutable_round(link, brief['rounds'], frozen, role, fields)
    _independent(opened, brief, writer)
    observations = None
    if fields['gate'] == LAST_LOOK:
        from . import _checked
        _checked.require_latest(brief, link, fields, Path(root))
    elif role in _REVIEWERS:
        if launching:
            require_seat(role, fields['mode'], checked=is_checked(fields))
        elif is_checked(fields):
            from . import _checked
            admit = _checked.require_latest if role == CHECKER else _checked.require_open_snapshot
            admit(brief, link, fields, Path(root))
        from .review import producers
        inputs = retained_inputs(fields, Path(root))['inputs']
        _, _, observations = producers(fields, brief, brief['rounds'][:brief['rounds'].index(link)], opened, inputs)
    if frozen and role not in _REVIEWERS:
        for later in brief['rounds'][brief['rounds'].index(link) + 1:]:
            if later in frozen:
                decision, _, _, _ = _round(later)
                require_unfrozen_producer(fields, decision)
    history = []
    position = brief['rounds'].index(link)
    correction = None
    if fields['gate'] == 'final' and role in ('author', 'fixer'):
        correction = test_correction(brief['renewals'], position)
    for index, other in enumerate(brief['rounds']):
        ledger = writer_ledger(other, root, fields['record'])
        if (correction and correction['after_rounds'] <= index < position and
                ledger['gate'] == 'final' and ledger.get('manifest')):
            # A rejected correction can still establish the test bytes for implementation-only work.
            from .review import technical_digest
            old = writer_ledger(correction['decisions'][0]['path'], root, fields['record'])
            current = technical_digest(retained_inputs(ledger, Path(root))['inputs'])
            if current and current != technical_digest(retained_inputs(old, Path(root))['inputs']):
                correction = None
        if (launching and other != link and
                (ledger['gate'], ledger['scope']) == (fields['gate'], fields['scope'])):
            require_latest_round(ledger, fields)
            if role in _REVIEWERS:
                from .dispatch import launch_status
                for item in ledger['assignments']:
                    if item.get('role') == role:
                        launch_status(item)
        history.extend((ledger['gate'], ledger['scope'], item)
                       for item in ledger['assignments'] if item.get('writer') == writer and
                       not (other == link and item.get('role') == role))
    check_writer(fields, role, writer, history, correction is not None)
    return observations


def accept(args):
    component(args.writer)
    if args.digest is not None:
        require_sha256(args.digest)
    path = Path(args.round_file).absolute()
    _, _, opened, _ = _round(path, args.root)
    root = Path(opened['delivery_root'])
    with locked(root), locked(path.parent):
        current = validate(args)
        digest = current['data']['sha256']
        if args.validation is not None:
            _check_validation(args.validation, _scratch.path(root, args.assignment), current)
        require_attestation(args.writer, args.digest, current['data']['outcome']['writer'], digest)
        fields, body, _, _ = _round(path, args.root)
        item = next(item for item in fields['assignments'] if item.get('assignment') == args.assignment and item.get('attempt') == args.attempt)
        old = item.get('outcome_sha256')
        require_accepted_digest(old, digest)
        if old is None:
            from .execution import require_closed
            require_closed(item['dispatch'])
            brief, _ = read_brief(Path(opened['ticket_run']))
            require_mutable(brief, path, fields, item['role'], item['writer'], opened)
            if item['role'] in ('author', 'fixer') and current['data']['outcome']['status'] == 'COMPLETE':
                dispatch, _ = read_dispatch(Path(item['dispatch']))
                if 'verify_retained' in dispatch:
                    from ._verification import readmit
                    from .dispatch import _claim
                    # ADR-022: a completed verification is accepted only while it is still admitted.
                    readmit(opened, brief, {**dispatch, 'dispatch': item['dispatch']},
                            reserved=_claim(item) is not None)
            item['outcome_sha256'] = digest
            if item['role'] == CHECKER:
                # A decision that answers one of its questions is recorded after it, so with a higher number.
                item['decisions_before'] = len(brief.get('decisions', []))
            replace(path, fields, body)
    return {'assignment': args.assignment, 'attempt': args.attempt, 'outcome_sha256': digest}


def register(parser):
    actions = parser.add_subparsers(required=True)
    for name, handler in (('validate', validate), ('read', read), ('accept', accept)):
        action = actions.add_parser(name)
        action.add_argument('round_file')
        action.add_argument('assignment')
        action.add_argument('attempt', type=int)
        if name == 'read':
            action.add_argument('--text', dest='view', action='store_const', const='view',
                                help='Print only the view, as Markdown')
        if name == 'accept':
            proof = action.add_mutually_exclusive_group(required=True)
            proof.add_argument('--digest')
            proof.add_argument('--validation', type=Path, metavar='FILE',
                               help='Complete handoff validate JSON saved in the assigned scratch directory')
            action.add_argument('--writer', required=True)
        action.set_defaults(handler=handler)
