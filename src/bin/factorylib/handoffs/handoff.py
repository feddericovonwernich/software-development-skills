"""Validate and explicitly accept immutable assignment handoffs."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from ..recovery import _progress
from .._layout import layout
from ._publication import verify_receipt
from .artifact import _assignment
from ..review.binding import inspect_binding
from ..core import Failure, component, json_safe, result
from ..delivery.assignment import read_dispatch, read_outcome, read_validation
from ..delivery.gate import read_round
from ..delivery.ticket import read_brief
from .evidence import _reject_symlinks
from ..delivery.round import accepted_inputs, historical_inputs, locked, replace, validate_history


_SHA = re.compile(r'[0-9a-f]{64}')
REVIEW_SEATS = {'light': {'independent'}, 'full': {'contextual-a', 'fresh-b'}}
_REVIEWERS = set.union(*REVIEW_SEATS.values())


def _round(path, worktree=None):
    path = Path(path).absolute()
    _reject_symlinks(path, 'Round path contains a symlink')
    if not path.is_file():
        raise Failure('invalid_round', 'Round record is unavailable')
    fields, body = read_round(path)
    try:
        if (not isinstance(fields.get('gate'), str) or not isinstance(fields.get('scope'), str)
                or type(fields.get('round')) is not int or fields['round'] < 1):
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
        if (str(path) != expected['round'] or fields['run'] != opened['run'] or
                fields['ticket'] != opened['ticket'] or not isinstance(fields['assignments'], list) or
                fields.get('mode') not in ('light', 'full') or
                not isinstance(fields.get('decision'), str) or not fields['decision'].strip() or
                not isinstance(fields.get('binding'), str) or not _SHA.fullmatch(fields['binding'])):
            raise Failure('invalid_round', 'Round identity or binding does not match the delivery pin')
        if any(not isinstance(item, dict) or ('outcome_sha256' in item and
               (not isinstance(item['outcome_sha256'], str) or not _SHA.fullmatch(item['outcome_sha256'])))
               for item in fields['assignments']):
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
    if fields.get('accepted_producers') != inspection['inputs'].get('producers', []):
        raise Failure('unaccepted_handoff', 'Review lacks its original producer acceptance snapshot')
    return inspection


def review_inputs(paths, root):
    fields, _ = read_round(Path(paths['round']))
    inspection = retained_inputs(fields, root)
    if inspection is None:
        raise Failure('invalid_round', 'Approval requires a retained review binding')
    return inspection['inputs']


def bound_evidence(paths, root):
    return review_inputs(paths, root)['evidence']


def check_approval_evidence(outcome, bound):
    for item in outcome.get('evidence', []):
        if {'path': item['path'], 'sha256': item['sha256']} not in bound:
            raise Failure('invalid_evidence', 'Cite only bound_evidence from assignment context for approval; '
                          'for a plan without applicable evidence explain why with --evidence-not-applicable')


def _evidence(items, root):
    if not isinstance(items, list):
        raise Failure('invalid_evidence', 'Evidence must be a list of relative paths and SHA-256 digests')
    for entry in items:
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str) or not isinstance(entry.get('sha256'), str) or not _SHA.fullmatch(entry['sha256']):
            raise Failure('invalid_evidence', 'Malformed evidence reference')
        relative = PurePosixPath(entry['path'])
        if relative.is_absolute() or not relative.parts or any(p in ('', '.', '..') for p in relative.parts):
            raise Failure('invalid_evidence', 'Evidence path must be relative to the delivery root')
        path = root.joinpath(*relative.parts)
        _reject_symlinks(path, 'Evidence path contains a symlink', code='invalid_evidence')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            raise Failure('invalid_evidence', 'Evidence is missing or its digest changed')


def plan_review(fields):
    return (fields['gate'], fields['scope']) in (('architecture', 'ticket'), ('tests', 'plan'))


def _validate_verdict(metadata, body, root):
    role, mode = metadata['role'], metadata['mode']
    if mode not in ('light', 'full') or role not in REVIEW_SEATS[mode]:
        raise Failure('review_seats', 'Reviewer seat does not match the selected mode')
    if (not isinstance(metadata.get('decision'), str) or not metadata['decision'].strip()
            or not isinstance(metadata.get('binding'), str) or not _SHA.fullmatch(metadata['binding'])):
        raise Failure('invalid_verdict', 'Review requires a valid assigned decision and binding')
    verdict, status = metadata.get('verdict'), metadata.get('status')
    if (not body.strip() or verdict not in ('APPROVED', 'REQUEST_CHANGES', 'BLOCKED')
            or status != ('BLOCKED' if verdict == 'BLOCKED' else 'COMPLETE')):
        raise Failure('invalid_verdict', 'Review requires a body and consistent status and verdict')
    for key in ('decision', 'binding'):
        approved = 'approved_' + key
        if verdict == 'APPROVED':
            if metadata.get(approved) != metadata[key]:
                raise Failure('invalid_verdict', 'Approval must match the assigned decision and binding')
        elif approved in metadata:
            raise Failure('invalid_verdict', 'Only an approval may specify approved content')
    evidence = metadata.get('evidence', [])
    _evidence(evidence, root)
    if 'evidence_not_applicable' in metadata:
        reason = metadata['evidence_not_applicable']
        if (not plan_review(metadata) or metadata.get('evidence') != []
                or not isinstance(reason, str) or not reason.strip()):
            raise Failure('invalid_evidence', 'Only a plan review with empty evidence may explain an exception')
    elif status == 'COMPLETE' and not evidence:
        raise Failure('invalid_evidence', 'Complete work requires retained evidence or an explained plan-review exception')


def _independent(opened, brief, writer):
    from ..cli.assignment import ownership
    if any(writer == entry['owner'] for entry in ownership(opened, brief)):
        raise Failure('review_independence', 'A ticket orchestrator cannot write an assigned handoff')


def _validate(path, assignment, attempt, worktree=None):
    component(assignment)
    if type(attempt) is not int or attempt < 1:
        raise Failure('invalid_attempt', 'Attempt must be positive')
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
        if any(metadata.get(key) != value for key, value in identity.items()):
            raise Failure('outcome_identity', 'Outcome identity conflicts with its dispatch')
        entry = next(item for item in fields['assignments'] if item.get('assignment') == assignment and item.get('attempt') == attempt)
        if entry.get('outcome_sha256') is not None and entry['outcome_sha256'] != digest:
            raise Failure('outcome_digest', 'Accepted outcome digest changed')
        status = metadata.get('status')
        if status not in ('COMPLETE', 'BLOCKED'):
            raise Failure('invalid_outcome', 'Outcome status must be COMPLETE or BLOCKED')
        brief, _ = read_brief(Path(opened['ticket_run']))
        _independent(opened, brief, identity['writer'])
        root = Path(opened['delivery_root'])
        if identity['role'] in _REVIEWERS:
            _validate_verdict(metadata, body, root)
        else:
            evidence = metadata.get('evidence', [])
            _evidence(evidence, root)
            if status == 'COMPLETE' and not evidence:
                raise Failure('invalid_evidence', 'Complete work requires retained evidence')
        verify_receipt(entry, metadata, digest)
        if identity['role'] not in _REVIEWERS:
            dispatch, _ = read_dispatch(Path(paths['dispatch']))
            _progress.validate(tree, dispatch, metadata, 'outcome_sha256' in entry)
        return metadata, digest
    except (OSError, UnicodeError, KeyError, StopIteration, TypeError) as exc:
        raise Failure('invalid_handoff', 'Cannot validate assignment handoff') from exc


def validate_one(path: Path, assignment: str, attempt: int):
    return _validate(path, assignment, attempt)[0]


def validate(args):
    metadata, digest = _validate(args.round_file, args.assignment, args.attempt, args.root)
    return result({'outcome': metadata, 'sha256': digest}, judgment_required=('Verify actual writer attribution, allowed changes, technical meaning and fresh-context isolation.',))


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


def contributes(producer, review):
    return ((producer.get('gate'), producer.get('scope')) == (review['gate'], review['scope']) or
            review['gate'] == 'code' and producer.get('scope') == 'ticket' and producer.get('gate') in ('final', 'code'))


def writer_ledger(link, root, record):
    path = Path(link)
    if path.resolve() != path or not path.is_relative_to(root):
        raise Failure('invalid_brief', 'Unsafe writer history')
    ledger, _ = read_round(path)
    if (ledger.get('record') != record or type(ledger.get('round')) is not int or not isinstance(ledger.get('assignments'), list)
            or not isinstance(ledger.get('gate'), str) or not isinstance(ledger.get('scope'), str)
            or any(not isinstance(item, dict) for item in ledger['assignments'])):
        raise Failure('invalid_round', 'Malformed writer history')
    return ledger


def production_inputs(ledgers, fields, root):
    """Resolve decisions preceding the author or fixer in delivery order."""
    scope = fields['scope']
    refs = {}

    def include(gate, target):
        pair = ledgers.get((gate, target))
        if not pair or not pair[1].get('manifest'):
            raise Failure('invalid_gate', f'Missing approved {gate}/{target} before production')
        link, fields = pair
        refs[link] = accepted_inputs(fields)
        return fields

    if fields['gate'] == 'code':
        include('tests', scope)
        return refs
    if fields['gate'] == 'documentation':
        include('code', 'cumulative' if ('tests', 'plan') in ledgers else 'ticket')
        return refs
    include('architecture', 'ticket')
    if scope.startswith('slice-'):
        plan = include('tests', 'plan')
        slices = retained_inputs(plan, root)['inputs'].get('slices')
        if not isinstance(slices, list) or scope not in slices:
            raise Failure('invalid_gate', 'Slice not in approved plan')
        index = slices.index(scope)
        if index:
            previous = slices[index - 1]
            if not isinstance(previous, str):
                raise Failure('invalid_gate', 'Invalid predecessor scope')
            include('code', previous)
    return refs


def check_production_history(fields, ledgers, root):
    if fields['gate'] not in ('tests', 'code', 'documentation') or fields['role'] not in ('author', 'fixer'):
        return
    expected = production_inputs(ledgers, fields, root)
    actual = fields.get('approved_inputs')
    if fields['gate'] == 'code':
        tests = fields.get('approved_tests')
        if not isinstance(tests, dict) or tests.get('path') != next(iter(expected)):
            raise Failure('invalid_gate', 'Implementation lacks its prior approved test decision')
        actual = {tests['path']: {k: v for k, v in tests.items() if k != 'path'}}
    if not isinstance(actual, dict) or actual.keys() != expected.keys():
        raise Failure('invalid_gate', 'Missing prior approvals for production')
    for link, ref in actual.items():
        verdicts = ref.get('verdicts') if isinstance(ref, dict) else None
        if (not isinstance(verdicts, list) or len(verdicts) < 2 or
                not historical_inputs(ref, expected[link])):
            raise Failure('invalid_gate', 'Production conflicts with historical approvals')


def check_writer(fields, role, writer, history, correcting_light=False):
    gate, scope = fields['gate'], fields['scope']
    for prior_gate, prior_scope, item in history:
        if writer != item.get('writer'):
            continue
        prior_role = item.get('role')
        implementation = prior_gate in ('code', 'final')
        overlap = (gate == prior_gate or implementation and gate in ('code', 'final')
                   or prior_gate == 'final' and gate == 'tests' and scope != 'plan') and (
            scope == prior_scope or scope in ('ticket', 'cumulative') or prior_scope in ('ticket', 'cumulative'))
        review_conflict = overlap and ((role in _REVIEWERS) != (prior_role in _REVIEWERS) or
                                       (role, prior_role) in (('contextual-a', 'fresh-b'), ('fresh-b', 'contextual-a')))
        test_conflict = (implementation and prior_role in ('author', 'fixer') and role in ('author', 'fixer')
                         and (gate == 'tests' and scope != 'plan' or gate == 'final' and correcting_light))
        if not (review_conflict or test_conflict):
            continue
        if 'outcome_sha256' not in item:
            from ..delivery.dispatch import never_launched
            if never_launched(item):
                continue
        if review_conflict:
            raise Failure('review_independence', 'Keep reviewers distinct from producers and the other review seat')
        raise Failure('review_independence', 'An implementer cannot correct tests')


def require_mutable(brief, path, fields, role, writer, opened, *, launching=False):
    root = opened['delivery_root']
    frozen = validate_history(brief)
    link = str(path)
    if link not in brief['rounds']:
        raise Failure('invalid_brief', 'Round is not registered')
    if link in frozen:
        raise Failure('invalid_route', 'Cannot change a frozen decision')
    if (role in _REVIEWERS) != ('manifest' in fields):
        raise Failure('invalid_round', 'Use separate production and bound review rounds')
    _independent(opened, brief, writer)
    observations = None
    if role in _REVIEWERS:
        if launching and role not in REVIEW_SEATS[fields['mode']]:
            raise Failure('review_seats', 'Reviewer seat does not match the selected mode')
        from ..review.review import producers
        inputs = retained_inputs(fields, Path(root))['inputs']
        _, _, observations = producers(fields, brief, brief['rounds'][:brief['rounds'].index(link)], opened, inputs)
    if frozen and role not in _REVIEWERS:
        for later in brief['rounds'][brief['rounds'].index(link) + 1:]:
            if later in frozen:
                decision, _, _, _ = _round(later)
                if contributes(fields, decision):
                    raise Failure('invalid_route', 'Cannot change producers of a frozen decision')
    history = []
    position = brief['rounds'].index(link)
    correction = None
    if fields['gate'] == 'final' and role in ('author', 'fixer'):
        correction = next((e for e in reversed(brief['renewals'])
                           if e['test_correction'] and e['after_rounds'] <= position), None)
    for index, other in enumerate(brief['rounds']):
        ledger = writer_ledger(other, root, fields['record'])
        if (correction and correction['after_rounds'] <= index < position and
                ledger['gate'] == 'final' and ledger.get('manifest')):
            # A rejected correction can still establish the test bytes for implementation-only work.
            from ..review.review import technical_digest
            old = writer_ledger(correction['decisions'][0]['path'], root, fields['record'])
            current = technical_digest(retained_inputs(ledger, Path(root))['inputs'])
            if current and current != technical_digest(retained_inputs(old, Path(root))['inputs']):
                correction = None
        if (launching and other != link and
                (ledger['gate'], ledger['scope']) == (fields['gate'], fields['scope'])):
            if ledger['round'] >= fields['round']:
                raise Failure('dispatch_stale', 'A newer round supersedes this assignment')
            if role in _REVIEWERS:
                from ..delivery.dispatch import launch_status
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
    if args.digest is not None and not _SHA.fullmatch(args.digest):
        raise Failure('invalid_digest', 'Digest must be a lowercase SHA-256')
    path = Path(args.round_file).absolute()
    _, _, opened, _ = _round(path, args.root)
    root = Path(opened['delivery_root'])
    with locked(root), locked(path.parent):
        current = validate(args)
        digest = current['data']['sha256']
        if args.validation is not None:
            _check_validation(args.validation, root / 'scratch' / args.assignment, current)
        if args.writer != current['data']['outcome']['writer'] or (args.digest is not None and args.digest != digest):
            raise Failure('attestation_mismatch', 'Attested writer or digest does not match the outcome')
        fields, body, _, _ = _round(path, args.root)
        item = next(item for item in fields['assignments'] if item.get('assignment') == args.assignment and item.get('attempt') == args.attempt)
        old = item.get('outcome_sha256')
        if old is not None and old != digest:
            raise Failure('outcome_digest', 'Accepted outcome cannot be replaced')
        if old is None:
            from ..delivery.execution import require_closed
            require_closed(item['dispatch'])
            brief, _ = read_brief(Path(opened['ticket_run']))
            require_mutable(brief, path, fields, item['role'], item['writer'], opened)
            item['outcome_sha256'] = digest
            replace(path, fields, body)
    return {'assignment': args.assignment, 'attempt': args.attempt, 'outcome_sha256': digest}


def register(parser):
    actions = parser.add_subparsers(required=True)
    for name, handler in (('validate', validate), ('accept', accept)):
        action = actions.add_parser(name)
        action.add_argument('round_file')
        action.add_argument('assignment')
        action.add_argument('attempt', type=int)
        if name == 'accept':
            proof = action.add_mutually_exclusive_group(required=True)
            proof.add_argument('--digest')
            proof.add_argument('--validation', type=Path, metavar='FILE',
                               help='Complete handoff validate JSON saved in the assigned scratch directory')
            action.add_argument('--writer', required=True)
        action.set_defaults(handler=handler)
