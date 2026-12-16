"""Verify the latest accepted handoffs for a bound review decision."""

from pathlib import Path, PurePosixPath
import re

from ..delivery.dispatch import LANES, launch_status, never_launched
from ..core import Failure, load_note, result
from ..handoffs.handoff import REVIEW_SEATS, _REVIEWERS, _round, _validate, check_production_history, check_writer, contributes, check_approval_evidence, plan_review, production_inputs, retained_inputs, writer_ledger
from ..delivery.round import accepted_inputs, renewal_boundary, validate_history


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


def _test_change(fields, inputs, reviews, production_evidence, fixer, history, renewals, provenance):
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
            reviews = [review for review in reviews[offset + 1:] if review[0] >= events[link]['after_rounds']]
            break
    end, test_fixer = None, fixer
    for offset, (index, link, prior, count, prior_fixer) in enumerate(reviews):
        if pending:
            # A failed replacement is not a new approval requiring another renewal.
            old, event = pending
            candidate = {**prior, **provenance, 'production_evidence': production_evidence[:count]}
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
        previous = prior, {'after_rounds': index + 1, 'after_reports': 0, 'correction_scope': fields['scope']}
        end, test_fixer = None, fixer
    if pending and fields['gate'] == 'final':
        previous = pending
    if not previous:
        return None
    old, event = previous
    candidate = {**fields, **provenance, 'inspection': {'inputs': inputs}, 'production_evidence': production_evidence[:end]}
    if not renewed(old, candidate, event):
        if pending:
            return None  # An incomplete renewal still fails the gate.
        raise Failure('invalid_gate', 'Changed tests require a new test fixer and fresh baseline proof')
    if fields['gate'] == 'final':
        writer, position = test_fixer
        check_writer(fields, 'fixer', writer, history[:position], True)
        return {'original': old, 'event': event, 'baseline_count': end}


def _associations(record, paths, when, first_seen, revisions, baselines):
    """Track every explicit association, independently of the earliest reference."""
    if 'revision' not in record and not record.get('checks'):
        return
    checks = record.get('checks', [])
    candidate = {entry['sha256'] for entry in record.get('evidence', [])}
    baseline_only = set()
    for check in checks if isinstance(checks, list) else ():
        if not isinstance(check, dict) or not isinstance(check.get('evidence'), str):
            continue
        digest = paths.get(PurePosixPath(check['evidence']))
        if not digest:
            continue
        first_seen[digest] = min(first_seen[digest], when)
        if check.get('name') == 'baseline':
            baseline_only.add(digest)
            if 'revision' in check:
                baselines.setdefault(digest, []).append(check['revision'])
        else:
            if 'revision' in check:
                revisions.setdefault(digest, []).append(check['revision'])
            if 'revision' in record:
                revisions.setdefault(digest, []).append(record['revision'])
            candidate.discard(digest)
    # The report revision covers otherwise unclassified attachments, not a
    # separately named predecessor. A combined log can have both associations.
    if 'revision' in record:
        for digest in candidate - baseline_only:
            revisions.setdefault(digest, []).append(record['revision'])


def _candidate_evidence(fields, inputs, reviews, production, first_seen, boundary, revisions, baselines):
    """Replay may be independent; implementation GREEN also needs producer attribution."""
    owned = fields.get('checklist') or fields['scope'] == 'cumulative'
    eligible = set()
    for index, _, prior, count, _ in reviews:
        before = prior['inspection']['inputs']
        if before.get('revision') != inputs.get('revision'):
            boundary = max(boundary, (index + 1, 0))
            eligible.clear()
            if not owned and count == len(production):
                raise Failure('invalid_gate', 'Changed implementation requires fresh production')
        elif count and not owned:
            # Re-reviewing an unchanged candidate need not rerun its checks.
            bound = {e['path']: e['sha256'] for e in before['evidence']}
            eligible.update((e['path'], e['sha256']) for e in production[count - 1][2]
                            if bound.get(e['path']) == e['sha256'])
    if not owned:
        eligible.update((e['path'], e['sha256']) for e in production[-1][2])
    current, green = [], []
    for entry in inputs['evidence']:
        path, digest = entry['path'], entry['sha256']
        if (first_seen[digest] >= boundary and (digest not in baselines or digest in revisions)
                and all(revision == inputs.get('revision') for revision in revisions.get(digest, ()))):
            current.append(path)
            if owned or (path, digest) in eligible:
                green.append(path)
    return current, green


def producers(fields, brief, links, opened, inputs, *, derive=False, reports=None):
    """Check the same ordered producer history before publication, launch and approval."""
    root = Path(opened['delivery_root'])
    if any(brief.get(key) != fields[key] for key in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Review is not linked to its ticket brief')
    if fields['gate'] in ('architecture', 'tests', 'final') and not fields.get('checklist') and not technical_digest(inputs):
        raise Failure('invalid_gate', 'Designate the architecture handoff, plan or test diff from first review')
    writers, originals, roles = set(), [], set()
    tests = production = None
    ledgers = {}
    production_evidence, history, reviews = [], [], []
    implementations = []
    executable = fields['gate'] in ('final', 'code', 'tests') and fields['scope'] != 'plan'
    first_seen, paths, revisions, baselines = {}, {}, {}, {}

    def observe(entries, when):
        for entry in entries:
            digest = entry['sha256']
            paths[PurePosixPath(entry['path'])] = digest
            if digest not in first_seen or when < first_seen[digest]:
                first_seen[digest] = when

    boundary = test_boundary = 0
    matrices = {}
    fixer = None
    for index, link in enumerate(links):
        prior = writer_ledger(link, root, fields['record'])
        ledgers[prior['gate'], prior['scope']] = link, prior
        relevant = contributes(prior, fields)
        if fields['gate'] == 'code' and prior.get('gate') == 'tests' and prior.get('scope') == fields['scope']:
            tests = {'path': link, **accepted_inputs(prior)} if prior.get('manifest') else None
        same = (prior.get('gate'), prior.get('scope')) == (fields['gate'], fields['scope'])
        if executable:
            # The brief orders references, not captures. Include rejected reviews and
            # every accepted attempt, even if its observations never made a manifest.
            inspection = retained_inputs(prior, root)
            observe(prior.get('evidence', []), (index, 1))
            if inspection:
                before = inspection['inputs']
                observe(before['evidence'], (index, 1))
                if fields['gate'] == 'code':
                    if (prior['gate'] in ('code', 'final', 'tests') and prior['scope'] != 'plan'
                            and before.get('revision') != inputs.get('revision')):
                        boundary = index + 1
                    if (prior['gate'] == 'tests' and prior['scope'] != 'plan'
                            and fields['scope'] in (prior['scope'], 'cumulative')):
                        # A rejected code decision may not be in the renewal list.
                        # Changed assertions still invalidate GREEN at the same commit.
                        scope = prior['scope']
                        digest = technical_digest(before)
                        if scope in matrices and matrices[scope] != digest:
                            test_boundary = index + 1
                        matrices[scope] = digest
            for item in prior['assignments']:
                if item.get('outcome_sha256') and (not relevant or item['role'] in _REVIEWERS):
                    outcome, _ = _validate(link, item['assignment'], item['attempt'])
                    observe(outcome.get('evidence', []), (index, 1))
                    _associations(outcome, paths, (index, 1), first_seen, revisions, baselines)
        if not relevant:
            history.extend((prior['gate'], prior['scope'], item) for item in prior['assignments'])
            continue
        prior, _, _, tree = _round(link)
        if prior['record'] != fields['record'] or (same and prior['round'] >= fields['round']):
            raise Failure('invalid_round', 'Producer must precede its review in this run')
        if executable and same and inspection:
            prior['inspection'] = inspection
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
            observe(outcome.get('evidence', []), (index, 1))
            if same and fields['gate'] in ('code', 'final') and item['role'] in ('author', 'fixer'):
                dispatch, _ = load_note(Path(item['dispatch']))
                implementations.append({**dispatch, 'disposition': outcome.get('disposition', outcome['status']),
                                        'progress': outcome.get('progress', {}), 'evidence': outcome.get('evidence', [])})
            _associations(outcome, paths, (index, 1), first_seen, revisions, baselines)
            if outcome['status'] == 'COMPLETE':
                check_production_history(outcome, ledgers, root)
                if fields['gate'] in ('tests', 'documentation') and item['role'] in ('author', 'fixer'):
                    production = outcome['approved_inputs']
                if same and fields['gate'] == 'code' and item['role'] in ('author', 'fixer'):
                    production = outcome.get('approved_tests')
                if same:
                    roles.add(item['role'])
                    if item['role'] in ('author', 'fixer'):
                        evidence = outcome['evidence']
                        proof = outcome.get('progress', {}).get('execution_proof')
                        if proof is not None:
                            evidence = [e for e in evidence if e['sha256'] in proof]
                        production_evidence.append((index, item['role'], evidence))
                        if item['role'] == 'fixer':
                            fixer = item['writer'], len(history) - 1
                originals.append({'path': Path(item['outcome']).relative_to(root).as_posix(), 'sha256': digest})
    from ..recovery.objective import require_integration
    require_integration(implementations, inputs)
    if fields.get('checklist'):
        if fields['gate'] != 'final' or roles - {'verifier'}:
            raise Failure('invalid_round', 'Verification-only review cannot substitute for implementation')
    elif not roles.intersection({'author', 'fixer'}) and fields['scope'] != 'cumulative':
        raise Failure('unaccepted_handoff', 'Review requires an accepted producing round')
    if fields['gate'] in ('tests', 'documentation') and production != production_inputs(ledgers, fields, root):
        raise Failure('invalid_gate', 'Production must consume current predecessor approvals')
    if fields['gate'] == 'code' and fields['scope'] != 'cumulative' and (not tests or production != tests):
        raise Failure('invalid_gate', 'Implementation must consume the current test decision and both verdicts')
    if derive:
        inputs['producers'] = originals
        if technical_digest(inputs) in {item['sha256'] for item in originals}:
            raise Failure('invalid_manifest', 'Technical artifact cannot be a producer outcome')
    elif inputs.get('producers', []) != originals:
        raise Failure('unaccepted_handoff', 'Binding must link the accepted producing originals in brief order')
    observe(inputs['evidence'], (len(links), 1))
    if executable and brief.get('reports'):
        if reports is None:
            from ..handoffs.artifact import current_report
            reports = []
            current_report(opened, brief, observations=reports)
        for ordinal, (position, report) in enumerate(reports):
            if position > len(links):
                break  # Later closure attempts cannot rewrite this review's history.
            when = (position, 0, ordinal)
            observe(report.get('evidence', []), when)
            _associations(report, paths, when, first_seen, revisions, baselines)
    provenance = dict(first_seen=first_seen, baselines=baselines, revisions=revisions)
    correction = current = green = None
    if executable and fields['gate'] != 'code' and not fields.get('checklist'):
        correction = _test_change(fields, inputs, reviews, production_evidence, fixer, history,
                                  brief['renewals'], provenance)
    if fields['gate'] in ('final', 'code'):
        start = (max(boundary, test_boundary), 0)
        if correction:
            start = max(start, renewal_boundary(correction['event']))
        current, green = _candidate_evidence(fields, inputs, reviews, production_evidence, boundary=start, **provenance)
    return writers, history, dict(production_evidence=production_evidence, light_correction=correction,
                                  candidate_evidence=current, green=green, test_boundary=test_boundary, **provenance)


def check_round(path: Path, expected_binding=None, *, reports=None):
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
    authors, history, provenance = producers(
        fields, brief, links[:links.index(str(path))], opened, inputs, reports=reports)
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
        check_approval_evidence(outcome, inputs['evidence'])
    return {**fields, 'inspection': inspection, 'producer_writers': sorted(authors), **provenance}


def check(args):
    from .gate import verify_predecessors
    _, _, opened, _ = _round(args.round_file, args.root)
    fields = check_round(Path(args.round_file), args.binding)
    verify_predecessors(opened, fields)
    return result(fields, judgment_required=('Verify actual attribution, evidence meaning, review scope and fresh-context isolation independently.',))


def register(parser):
    from . import _review_approval, _review_recovery
    actions = parser.add_subparsers(required=True)
    _review_approval.register(actions)
    action = actions.add_parser('resolve')
    action.add_argument('dispatch')
    action.set_defaults(handler=_review_recovery.inspect)
    action = actions.add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
