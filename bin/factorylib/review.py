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


def _test_change(fields, inputs, reviews, production_evidence, fixer, history, renewals):
    """A rejected matrix needs a real fix, but has no approval to supersede."""
    from .gate import renewed
    digest = technical_digest(inputs)
    if not digest or not reviews:
        return None
    events = {ref['path']: event for event in renewals if event['test_correction'] for ref in event['decisions']}
    pending = previous = None
    for offset in reversed(range(len(reviews))):
        _, link, prior, _, _ = reviews[offset]
        if link in events:
            pending = prior, events[link]
            reviews = reviews[offset + 1:]
            break
    end, test_fixer = None, fixer
    for index, link, prior, count, prior_fixer in reviews:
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
            pending = None
        old_digest = technical_digest(prior['inspection']['inputs'])
        if not old_digest:
            continue
        if old_digest == digest:
            if previous and end is None:
                end, test_fixer = count, prior_fixer
            continue
        seats = {item['role'] for item in prior['assignments'] if item.get('outcome_sha256')
                 and _validate(link, item['assignment'], item['attempt'])[0].get('verdict') == 'APPROVED'}
        if REVIEW_SEATS[fields['mode']] <= seats:
            raise Failure('invalid_gate', 'Record test correction before replacing approved tests')
        previous = index, prior
        end, test_fixer = None, fixer
    if not previous:
        return None
    index, old = previous
    event = {'after_rounds': index + 1, 'correction_scope': fields['scope']}
    evidence = production_evidence[:end]
    candidate = {**fields, 'inspection': {'inputs': inputs}, 'production_evidence': evidence}
    if not renewed(old, candidate, event):
        raise Failure('invalid_gate', 'Changed tests require a new test fixer and fresh baseline proof')
    if fields['gate'] == 'final':
        writer, position = test_fixer
        check_writer(fields, 'fixer', writer, history[:position], True)
        return old, event, end


def producers(fields, brief, links, root, inputs):
    """Check the same ordered producer history before publication, launch and approval."""
    if any(brief.get(key) != fields[key] for key in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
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
            correcting = any(e['test_correction'] and index >= e['after_rounds'] for e in brief['renewals'])
            check_writer(prior, item['role'], item.get('writer'), history, correcting)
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
    latest = {}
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
        if item['role'] not in latest or item['attempt'] > latest[item['role']]['attempt']:
            latest[item['role']] = item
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
    if fields['gate'] in ('architecture', 'tests', 'final') and not fields.get('checklist') and not inputs.get('technical_artifact'):
        raise Failure('invalid_gate', 'Designate the architecture handoff, plan or test diff from first review')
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
            'production_evidence': production_evidence, 'initial_correction': correction}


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
