"""Verify the latest accepted handoffs for a bound review decision."""

from pathlib import Path
import re

from .binding import inspect_binding
from .dispatch import launch_status
from .core import Failure, load_note, result
from .handoff import _evidence, _round, _validate, plan_review


def _producers(path, fields, opened, tree, inputs):
    brief, _ = load_note(Path(opened['ticket_run']))
    links = brief.get('rounds')
    if (brief.get('record') != fields['record'] or brief.get('run') != fields['run'] or
            brief.get('ticket') != fields['ticket'] or not isinstance(links, list) or str(path) not in links):
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
    root = Path(opened['delivery_root'])
    writers, originals, roles = set(), [], set()
    for link in links[:links.index(str(path))]:
        if not isinstance(link, str) or not Path(link).is_relative_to(root) or Path(link).resolve() != Path(link):
            raise Failure('invalid_round', 'Unsafe producer round link')
        prior, _ = load_note(Path(link))
        same = (prior.get('gate'), prior.get('scope')) == (fields['gate'], fields['scope'])
        carried = (fields['gate'] == 'code' and prior.get('scope') == 'ticket' and
                   prior.get('gate') in ('final', 'code'))
        if not same and not carried:
            continue
        prior, _, _, _ = _round(link, tree)
        if prior['record'] != fields['record'] or (same and prior['round'] >= fields['round']):
            raise Failure('invalid_round', 'Producer must precede its review in this run')
        for item in prior['assignments']:
            if not isinstance(item, dict):
                raise Failure('invalid_round', 'Malformed producer ledger')
            if item.get('role') not in ('author', 'fixer', 'verifier'):
                continue
            writers.add(item.get('writer'))
            if not item.get('outcome_sha256'):
                if launch_status(item) == 'settled':
                    continue
                if any(other.get('role') == item['role'] and other.get('attempt') > item.get('attempt')
                       for other in prior['assignments']):
                    continue
                raise Failure('unaccepted_handoff', 'Producer original was never accepted')
            outcome, digest = _validate(link, item['assignment'], item['attempt'], tree)
            if outcome['status'] == 'COMPLETE':
                if same:
                    roles.add(item['role'])
                originals.append({'path': Path(item['outcome']).relative_to(root).as_posix(), 'sha256': digest})
    if fields.get('checklist'):
        if fields['gate'] != 'final' or roles - {'verifier'}:
            raise Failure('invalid_round', 'Verification-only review cannot substitute for implementation')
        writers.add(brief['owner'])
    elif not roles.intersection({'author', 'fixer'}) and fields['scope'] != 'cumulative':
        raise Failure('unaccepted_handoff', 'Review requires an accepted producing round')
    if inputs.get('producers', []) != originals:
        raise Failure('unaccepted_handoff', 'Binding must link the accepted producing originals in brief order')
    return writers


def check_round(path: Path, expected_binding=None):
    if not isinstance(expected_binding, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_binding):
        raise Failure('invalid_binding', 'An externally supplied SHA-256 binding is required')
    path = path.absolute()
    fields, _, opened, tree = _round(path)
    if fields['binding'] != expected_binding:
        raise Failure('stale_binding', 'Round binding differs from the supplied artifact binding')
    assignments = fields['assignments']
    latest = {}
    names = set()
    lanes = set()
    for item in assignments:
        if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
                not isinstance(item.get('writer'), str) or not item['writer'].strip() or
                item.get('role') not in ('author', 'fixer', 'verifier', 'independent', 'contextual-a', 'fresh-b') or
                type(item.get('attempt')) is not int or item['attempt'] < 1):
            raise Failure('invalid_round', 'Malformed assignment ledger')
        launch_status(item)
        lane = item['role'], item['attempt']
        if item['assignment'] in names or lane in lanes:
            raise Failure('invalid_round', 'Duplicate assignment or role attempt')
        names.add(item['assignment'])
        lanes.add(lane)
        if item['role'] not in latest or item['attempt'] > latest[item['role']]['attempt']:
            latest[item['role']] = item
    reviewers = {'independent'} if fields['mode'] == 'light' else {'contextual-a', 'fresh-b'}
    if set(latest).intersection({'independent', 'contextual-a', 'fresh-b'}) != reviewers:
        raise Failure('review_seats', 'Review seats do not match the selected mode')
    manifest = fields.get('manifest')
    if (set(latest) != reviewers or not isinstance(manifest, str) or Path(manifest).resolve() != Path(manifest)
            or not Path(manifest).is_relative_to(opened['delivery_root'])):
        raise Failure('invalid_round', 'Use a distinct post-author review with a retained binding manifest')
    inspection = inspect_binding(fields['record'], manifest, expected_binding)
    inputs = inspection['inputs']
    if not inputs['requirements'] or not inputs['artifact'] or (not inputs['evidence'] and not plan_review(fields)):
        raise Failure('invalid_evidence', 'Review requires retained requirements, artifact and applicable evidence')
    authors = _producers(path, fields, opened, tree, inputs)
    reviewer_writers = [latest[role]['writer'] for role in reviewers]
    if len(set(reviewer_writers)) != len(reviewer_writers) or authors.intersection(reviewer_writers):
        raise Failure('review_independence', 'Reviewers must be distinct and independent of authors, fixers and verifiers')
    for role, item in latest.items():
        outcome, digest = _validate(path, item['assignment'], item['attempt'], tree)
        if item.get('outcome_sha256') != digest:
            raise Failure('unaccepted_handoff', 'Latest handoff must be explicitly accepted')
        if outcome['status'] != 'COMPLETE' or (role in reviewers and outcome.get('verdict') != 'APPROVED'):
            raise Failure('review_not_approved', 'Latest handoff does not approve advancing this gate')
        for item in outcome.get('evidence', []):
            if {'path': item['path'], 'sha256': item['sha256']} not in inputs['evidence']:
                raise Failure('invalid_evidence', 'Reviewer evidence is outside the reviewed binding')
    _evidence(fields.get('evidence', []), Path(opened['delivery_root']))
    return {**fields, 'inspection': inspection, 'producer_writers': sorted(authors)}


def check(args):
    _round(args.round_file, args.root)
    fields = check_round(Path(args.round_file), args.binding)
    return result(fields, judgment_required=('Verify actual attribution, evidence meaning, review scope and fresh-context isolation independently.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
