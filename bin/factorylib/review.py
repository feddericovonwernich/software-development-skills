"""Verify the latest accepted handoffs for a bound review decision."""

from pathlib import Path
import re

from .core import Failure, result
from .handoff import _evidence, _round, _validate


def check_round(path: Path, expected_binding=None):
    if not isinstance(expected_binding, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_binding):
        raise Failure('invalid_binding', 'An externally supplied SHA-256 binding is required')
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
    authors = {item['writer'] for item in assignments if item['role'] in ('author', 'fixer', 'verifier')}
    reviewer_writers = [latest[role]['writer'] for role in reviewers]
    if len(set(reviewer_writers)) != len(reviewer_writers) or authors.intersection(reviewer_writers):
        raise Failure('review_independence', 'Reviewers must be distinct and independent of authors, fixers and verifiers')
    for role, item in latest.items():
        outcome, digest = _validate(path, item['assignment'], item['attempt'], tree)
        if item.get('outcome_sha256') != digest:
            raise Failure('unaccepted_handoff', 'Latest handoff must be explicitly accepted')
        if outcome['status'] != 'COMPLETE' or (role in reviewers and outcome.get('verdict') != 'APPROVED'):
            raise Failure('review_not_approved', 'Latest handoff does not approve advancing this gate')
        if not outcome.get('evidence'):
            raise Failure('invalid_evidence', 'Completed handoffs must identify retained evidence')
    _evidence(fields.get('evidence', []), Path(opened['delivery_root']))
    return fields


def check(args):
    _round(args.round_file, args.root)
    fields = check_round(Path(args.round_file), args.binding)
    return result(fields, judgment_required=('Verify actual attribution, evidence meaning, review scope and fresh-context isolation independently.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
