"""Verify the latest accepted handoffs for a bound review decision."""

from pathlib import Path
import re

from .dispatch import LANES, launch_status, never_launched
from .core import Failure, load_note, result
from .handoff import (REVIEW_SEATS, _REVIEWERS, _round, _validate, check_production_history, check_writer, contributes,
                      plan_review, production_inputs, retained_inputs, writer_ledger)
from .round import accepted_inputs, validate_history


def technical_digest(inputs):
    return next((a['sha256'] for a in inputs['artifact'] if a['path'] == inputs.get('technical_artifact')), None)


def _latest(assignments):
    latest = {}
    for item in assignments:
        role = item['role']
        if role not in latest or item['attempt'] > latest[role]['attempt']:
            latest[role] = item
    return latest


def approved_seats(link, fields):
    seats = _latest(fields['assignments'])
    return seats.keys() == REVIEW_SEATS[fields['mode']] and all(
        item.get('outcome_sha256') and
        _validate(link, item['assignment'], item['attempt'])[0].get('verdict') == 'APPROVED'
        for item in seats.values())


def _test_change(fields, inputs, reviews, production_evidence, fixer, history, renewals):
    """A rejected matrix needs a real fix, but has no approval to supersede."""
    from .gate import renewed
    digest = technical_digest(inputs)
    if not digest or not reviews:
        return None
    all_reviews = reviews
    events = {ref['path']: event for event in renewals if event['test_correction'] for ref in event['decisions']}
    pending = previous = None
    for offset in reversed(range(len(reviews))):
        _, link, prior, _, _ = reviews[offset]
        if link in events:
            pending = prior, events[link]
            reviews = [review for review in reviews[offset + 1:] if review[0] >= events[link]['after_rounds']]
            break
    end, test_fixer = None, fixer
    for offset, (index, link, prior, count, prior_fixer) in enumerate(reviews):
        if pending:
            # A failed replacement is not a new approval requiring another renewal.
            old, event = pending
            candidate = {**prior, 'production_evidence': production_evidence[:count]}
            try:
                if not renewed(old, candidate, event):
                    continue
            except Failure as exc:
                if exc.code != 'invalid_gate':
                    raise
                continue
            if fields['gate'] == 'final':
                previous = pending
            pending = None
        old_inputs = prior['inspection']['inputs']
        old_digest = technical_digest(old_inputs)
        if not old_digest:
            # A legacy rejection can be rebound without changing the retained candidate.
            following = reviews[offset + 1][2]['inspection']['inputs'] if offset + 1 < len(reviews) else inputs
            if all(old_inputs.get(k) == following.get(k) for k in ('artifact', 'revision', 'baseline_revision')):
                continue
        if old_digest == digest:
            if previous and end is None:
                end, test_fixer = count, prior_fixer
            continue
        if old_digest and approved_seats(link, prior):
            raise Failure('invalid_gate', 'Record test correction before replacing approved tests')
        previous = prior, {'after_rounds': index + 1, 'correction_scope': fields['scope']}
        end, test_fixer = None, fixer
    if pending and fields['gate'] == 'final':
        previous = pending
    if not previous:
        return None
    old, event = previous
    candidate = {**fields, 'inspection': {'inputs': inputs}, 'production_evidence': production_evidence[:end]}
    if not renewed(old, candidate, event):
        if pending:
            return None  # An incomplete renewal still fails the gate.
        raise Failure('invalid_gate', 'Changed tests require a new test fixer and fresh baseline proof')
    if fields['gate'] == 'final':
        writer, position = test_fixer
        check_writer(fields, 'fixer', writer, history[:position], True)
        # GREEN belongs to the latest producer, never to a different reviewed revision.
        latest = production_evidence[-1][2]
        stale = set()
        for _, _, prior, count, _ in all_reviews:
            before = prior['inspection']['inputs']
            if before.get('revision') != inputs.get('revision'):
                if count == len(production_evidence):
                    raise Failure('invalid_gate', 'Changed implementation requires fresh production')
                stale.update(e['sha256'] for e in before['evidence'])
        green = [e['path'] for e in latest if e in inputs['evidence'] and e['sha256'] not in stale]
        return {'original': old, 'event': event, 'baseline_count': end, 'green': green}


def producers(fields, brief, links, root, inputs):
    """Check the same ordered producer history before publication, launch and approval."""
    if any(brief.get(key) != fields[key] for key in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
    if fields['gate'] in ('architecture', 'tests', 'final') and not fields.get('checklist') and not technical_digest(inputs):
        raise Failure('invalid_gate', 'Designate the architecture handoff, plan or test diff from first review')
    writers, originals, roles = set(), [], set()
    tests = production = None
    ledgers = {}
    production_evidence, history, reviews = [], [], []
    fixer = None
    for index, link in enumerate(links):
        prior = writer_ledger(link, root, fields['record'])
        ledgers[prior['gate'], prior['scope']] = link, prior
        relevant = contributes(prior, fields)
        if fields['gate'] == 'code' and prior.get('gate') == 'tests' and prior.get('scope') == fields['scope']:
            tests = {'path': link, **accepted_inputs(prior)} if prior.get('manifest') else None
        same = (prior.get('gate'), prior.get('scope')) == (fields['gate'], fields['scope'])
        if not relevant:
            history.extend((prior['gate'], prior['scope'], item) for item in prior['assignments'])
            continue
        prior, _, _, tree = _round(link)
        if prior['record'] != fields['record'] or (same and prior['round'] >= fields['round']):
            raise Failure('invalid_round', 'Producer must precede its review in this run')
        if (same and prior.get('manifest') and not fields.get('checklist') and
                fields['gate'] in ('final', 'tests') and fields['scope'] != 'plan'):
            prior['inspection'] = retained_inputs(prior, root)
            reviews.append((index, link, prior, len(production_evidence), fixer))
        for item in prior['assignments']:
            if item.get('role') not in ('author', 'fixer', 'verifier'):
                history.append((prior['gate'], prior['scope'], item))
                continue
            if not item.get('outcome_sha256') and never_launched(item):
                continue
            check_writer(prior, item['role'], item.get('writer'), history)
            history.append((prior['gate'], prior['scope'], item))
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
                check_production_history(outcome, ledgers, root)
                if fields['gate'] in ('tests', 'documentation') and item['role'] in ('author', 'fixer'):
                    production = outcome['approved_inputs']
                if same and fields['gate'] == 'code' and item['role'] in ('author', 'fixer'):
                    production = outcome.get('approved_tests')
                if same:
                    roles.add(item['role'])
                    if item['role'] in ('author', 'fixer'):
                        production_evidence.append((index, item['role'], outcome['evidence']))
                        if item['role'] == 'fixer':
                            fixer = item['writer'], len(history) - 1
                originals.append({'path': Path(item['outcome']).relative_to(root).as_posix(), 'sha256': digest})
    if fields.get('checklist'):
        if fields['gate'] != 'final' or roles - {'verifier'}:
            raise Failure('invalid_round', 'Verification-only review cannot substitute for implementation')
    elif not roles.intersection({'author', 'fixer'}) and fields['scope'] != 'cumulative':
        raise Failure('unaccepted_handoff', 'Review requires an accepted producing round')
    if fields['gate'] in ('tests', 'documentation') and production != production_inputs(ledgers, fields, root):
        raise Failure('invalid_gate', 'Production must consume current predecessor approvals')
    if fields['gate'] == 'code' and fields['scope'] != 'cumulative' and (not tests or production != tests):
        raise Failure('invalid_gate', 'Implementation must consume the current test decision and both verdicts')
    if inputs.get('producers', []) != originals:
        raise Failure('unaccepted_handoff', 'Binding must link the accepted producing originals in brief order')
    correction = _test_change(fields, inputs, reviews, production_evidence, fixer, history, brief['renewals'])
    return writers, production_evidence, history, correction


def check_round(path: Path, expected_binding=None):
    if not isinstance(expected_binding, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_binding):
        raise Failure('invalid_binding', 'An externally supplied SHA-256 binding is required')
    path = path.absolute()
    fields, _, opened, tree = _round(path)
    if fields['binding'] != expected_binding:
        raise Failure('stale_binding', 'Round binding differs from the supplied artifact binding')
    assignments = fields['assignments']
    names = set()
    lanes = set()
    for item in assignments:
        if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
                not isinstance(item.get('writer'), str) or not item['writer'].strip() or
                item.get('role') not in LANES or
                type(item.get('attempt')) is not int or item['attempt'] < 1):
            raise Failure('invalid_round', 'Malformed assignment ledger')
        launch_status(item)
        lane = item['role'], item['attempt']
        if item['assignment'] in names or lane in lanes:
            raise Failure('invalid_round', 'Duplicate assignment or role attempt')
        names.add(item['assignment'])
        lanes.add(lane)
    latest = _latest(assignments)
    reviewers = REVIEW_SEATS[fields['mode']]
    if _REVIEWERS.intersection(latest) != reviewers:
        raise Failure('review_seats', 'Review seats do not match the selected mode')
    inspection = retained_inputs(fields, Path(opened['delivery_root']))
    if set(latest) != reviewers or inspection is None:
        raise Failure('invalid_round', 'Use a distinct post-author review with a retained binding manifest')
    for item in assignments:
        if item is not latest[item['role']] and item.get('outcome_sha256'):
            _validate(path, item['assignment'], item['attempt'], tree)
    inputs = inspection['inputs']
    if not inputs['requirements'] or not inputs['artifact'] or (not inputs['evidence'] and not plan_review(fields)):
        raise Failure('invalid_evidence', 'Review requires retained requirements, artifact and applicable evidence')
    brief, _ = load_note(Path(opened['ticket_run']))
    validate_history(brief)
    links = brief['rounds']
    if str(path) not in links:
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
    authors, production_evidence, history, correction = producers(
        fields, brief, links[:links.index(str(path))], Path(opened['delivery_root']), inputs)
    reviewer_writers = [latest[role]['writer'] for role in reviewers]
    if len(set(reviewer_writers)) != len(reviewer_writers) or authors.intersection(reviewer_writers):
        raise Failure('review_independence', 'Reviewers must be distinct and independent of authors, fixers and verifiers')
    for role, item in latest.items():
        check_writer(fields, role, item['writer'], history)
        outcome, digest = _validate(path, item['assignment'], item['attempt'], tree)
        if item.get('outcome_sha256') != digest:
            raise Failure('unaccepted_handoff', 'Latest handoff must be explicitly accepted')
        if outcome['status'] != 'COMPLETE' or (role in reviewers and outcome.get('verdict') != 'APPROVED'):
            raise Failure('review_not_approved', 'Latest handoff does not approve advancing this gate')
        for item in outcome.get('evidence', []):
            if {'path': item['path'], 'sha256': item['sha256']} not in inputs['evidence']:
                raise Failure('invalid_evidence', 'Reviewer evidence is outside the reviewed binding')
    return {**fields, 'inspection': inspection, 'producer_writers': sorted(authors),
            'production_evidence': production_evidence, 'light_correction': correction}


def check(args):
    from .gate import verify_predecessors
    _, _, opened, _ = _round(args.round_file, args.root)
    fields = check_round(Path(args.round_file), args.binding)
    verify_predecessors(opened, fields)
    return result(fields, judgment_required=('Verify actual attribution, evidence meaning, review scope and fresh-context isolation independently.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
