"""Verify the latest accepted handoffs for a bound review decision."""

from copy import deepcopy
import os
from pathlib import Path, PurePath

from .dispatch import launch_status, never_launched
# handoff and gate ask technical_digest through this command.
from ..delivery.gate import (
    associate, candidate_evidence, check_answer, check_current_binding, check_expected_binding, check_independence,
    check_latest_handoff, check_ledger, check_linked, check_producer_order, check_producing_roles, check_production,
    check_review_evidence, check_review_inputs, check_review_round, code_boundaries, evidence_start, executable,
    is_checked, latest_seats, link_producers, posix_path, proven_evidence, require_superseded, retained_writers, review_seats,
    round_approval,
    technical_digest, tests_correction,
)
from ..core import result
from ..delivery.assignment import read_dispatch
from ..delivery.ticket import read_brief
from .handoff import _REVIEWERS, _round, _validate, check_production_history, check_writer, contributes, check_approval_evidence, plan_review, production_inputs, retained_inputs, writer_ledger
from .round import accepted_inputs, validate_history


def _written(link):
    """A round's link as written. A different spelling of a round is read and checked as its own, as before:
    writer_ledger refuses a link that is not canonical."""
    return os.fspath(link) if isinstance(link, PurePath) else link


class Checked:
    """What one check of a delivery history has read and verified so far (ADR-037).

    Checking a round asks whether earlier rounds were approved, and checking each of those asks the same of the
    rounds before it, each walking the rounds before it. One check reads one unchanging history, so each earlier
    round is read once, each accepted outcome verified once and each approval decided once, then reused, not
    repeated once per path through the history (#180). The outermost check starts it; nothing keeps it beyond.
    """

    def __init__(self):
        self.kept = {}

    def keep(self, key, compute, *, copy=True):
        """compute()'s result, computed once in this check and handed out as a copy its caller may change.

        A failure is never kept: asking again computes again, and fails again. A key that a malformed record makes
        unhashable is never looked up: compute() runs and refuses it, as it did before anything was kept. Each part
        is keyed with its type, so values Python counts as equal (true, 1 and 1.0) are never the same key.
        """
        try:
            key = tuple((type(part), part) for part in key)
            hash(key)
        except TypeError:
            return compute()
        if key not in self.kept:
            self.kept[key] = compute()
        return deepcopy(self.kept[key]) if copy else self.kept[key]

    def approval(self, link, binding, reports, decide):
        """GateRound's decision, as decide() asked it. Read only, never changed, so never copied."""
        return self.keep(('approval', _written(link), binding, None if reports is None else id(reports)), decide,
                         copy=False)

    def outcome(self, link, assignment, attempt, tree=None):
        """_validate's verified outcome and digest."""
        return self.keep(('outcome', _written(link), assignment, attempt, None if tree is None else str(tree)),
                         lambda: _validate(link, assignment, attempt, tree))

    def round(self, link):
        return self.keep(('round', _written(link)), lambda: _round(link))

    def ledger(self, link, root, record):
        return self.keep(('ledger', _written(link), str(root), record), lambda: writer_ledger(link, root, record))

    def inputs(self, link, prior, root):
        """The retained inputs of the round at link. prior must be that round's own ledger, as ledger() read it:
        the key is the round, not the fields passed."""
        return self.keep(('inputs', _written(link), str(root)), lambda: retained_inputs(prior, root))

    def facts(self, root, path, digest):
        from ._publication import evidence_facts
        return self.keep(('facts', str(root), path, digest), lambda: evidence_facts(root, path, digest))


def approval(link, binding, *, reports=None, checked=None):
    """Is this gate round approved? GateRound's round_approval decides it from check_round's observations."""
    def decide():
        return round_approval(lambda: check_round(Path(link), binding, reports=reports, checked=checked))
    return decide() if checked is None else checked.approval(link, binding, reports, decide)


def producers(fields, brief, links, opened, inputs, *, derive=False, reports=None, checked=None):
    """Check the same ordered producer history before publication, launch and approval.

    checked holds what this check has verified: the outermost check starts it, and every nested check of an
    earlier round reads the same history and reports (ADR-037).
    """
    root = Path(opened['delivery_root'])
    checked = Checked() if checked is None else checked
    check_review_inputs(fields, brief, inputs)
    writers, originals, roles = set(), [], set()
    tests = production = None
    ledgers = {}
    production_evidence, history, reviews = [], [], []
    implementations = []
    replaying = executable(fields)
    first_seen, paths, revisions, baselines = {}, {}, {}, {}

    def observe(entries, when):
        for entry in entries:
            digest = entry['sha256']
            paths[posix_path(entry['path'])] = digest
            if digest not in first_seen or when < first_seen[digest]:
                first_seen[digest] = when

    boundary = test_boundary = 0
    matrices = {}
    fixer = None
    for index, link in enumerate(links):
        prior = checked.ledger(link, root, fields['record'])
        ledgers[prior['gate'], prior['scope']] = link, prior
        relevant = contributes(prior, fields)
        if fields['gate'] == 'code' and prior.get('gate') == 'tests' and prior.get('scope') == fields['scope']:
            tests = {'path': link, **accepted_inputs(prior)} if prior.get('manifest') else None
        same = (prior.get('gate'), prior.get('scope')) == (fields['gate'], fields['scope'])
        if replaying:
            # The brief orders references, not captures. Include rejected reviews and
            # every accepted attempt, even if its observations never made a manifest.
            inspection = checked.inputs(link, prior, root)
            observe(prior.get('evidence', []), (index, 1))
            if inspection:
                before = inspection['inputs']
                observe(before['evidence'], (index, 1))
                if fields['gate'] == 'code':
                    boundary, test_boundary = code_boundaries(fields, prior, before, inputs, index,
                                                              boundary, test_boundary, matrices)
            for item in prior['assignments']:
                if item.get('outcome_sha256') and (not relevant or item['role'] in _REVIEWERS):
                    outcome, _ = checked.outcome(link, item['assignment'], item['attempt'])
                    observe(outcome.get('evidence', []), (index, 1))
                    associate(outcome, paths, (index, 1), first_seen, revisions, baselines)
        if not relevant:
            history.extend((prior['gate'], prior['scope'], item) for item in prior['assignments'])
            continue
        prior, _, _, tree = checked.round(link)
        check_producer_order(prior, fields, same)
        if replaying and same and inspection:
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
                require_superseded(item, prior['assignments'])
                continue
            outcome, digest = checked.outcome(link, item['assignment'], item['attempt'], tree)
            observe(outcome.get('evidence', []), (index, 1))
            if same and fields['gate'] in ('code', 'final') and item['role'] in ('author', 'fixer'):
                dispatch, _ = read_dispatch(Path(item['dispatch']))
                implementations.append({**dispatch, 'disposition': outcome.get('disposition', outcome['status']),
                                        'progress': outcome.get('progress', {}), 'evidence': outcome.get('evidence', [])})
                # A verification's retained candidate keeps its original writers: they review it no more than the verifier.
                writers.update(retained_writers([dispatch]))
            associate(outcome, paths, (index, 1), first_seen, revisions, baselines)
            if outcome['status'] == 'COMPLETE':
                check_production_history(outcome, ledgers, root, checked.inputs)
                if fields['gate'] in ('tests', 'documentation') and item['role'] in ('author', 'fixer'):
                    production = outcome['approved_inputs']
                if same and fields['gate'] == 'code' and item['role'] in ('author', 'fixer'):
                    production = outcome.get('approved_tests')
                if same:
                    roles.add(item['role'])
                    if item['role'] in ('author', 'fixer'):
                        production_evidence.append((index, item['role'], proven_evidence(outcome)))
                        if item['role'] == 'fixer':
                            fixer = item['writer'], len(history) - 1
                originals.append({'path': Path(item['outcome']).relative_to(root).as_posix(), 'sha256': digest})
    from .objective import require_integration
    require_integration(implementations, inputs)
    check_producing_roles(fields, roles)
    check_production(fields, production, tests, lambda: production_inputs(ledgers, fields, root, checked.inputs))
    link_producers(inputs, originals, derive)
    observe(inputs['evidence'], (len(links), 1))
    if replaying and brief.get('reports'):
        if reports is None:
            from .artifact import current_report
            reports = []
            current_report(opened, brief, observations=reports)
        for ordinal, (position, report) in enumerate(reports):
            if position > len(links):
                break  # Later closure attempts cannot rewrite this review's history.
            when = (position, 0, ordinal)
            observe(report.get('evidence', []), when)
            associate(report, paths, when, first_seen, revisions, baselines)
    # What the Assignment's execution_output asks of every observed capture, for a stamped proof (ADR-025).
    origins = {path: checked.facts(root, path, digest) for path, digest in paths.items()}
    provenance = dict(first_seen=first_seen, baselines=baselines, revisions=revisions)
    correction = current = green = None
    if replaying and fields['gate'] != 'code' and not fields.get('checklist'):
        correction = tests_correction(fields, inputs, reviews, production_evidence, fixer, history,
                                      brief['renewals'], {**provenance, 'evidence_origins': origins},
                                      check_writer=check_writer,
                                      approved=lambda link, prior: approval(link, prior['binding'], reports=reports,
                                                                            checked=checked)['approved'])
    if fields['gate'] in ('final', 'code'):
        start = evidence_start(boundary, test_boundary, correction)
        current, green = candidate_evidence(fields, inputs, reviews, production_evidence, boundary=start, **provenance)
    return writers, history, dict(production_evidence=production_evidence, light_correction=correction,
                                  candidate_evidence=current, green=green, test_boundary=test_boundary,
                                  evidence_origins=origins, **provenance)


def check_round(path: Path, expected_binding=None, *, reports=None, checked=None):
    check_expected_binding(expected_binding)
    checked = Checked() if checked is None else checked
    path = path.absolute()
    fields, _, opened, tree = checked.round(path)
    check_current_binding(fields, expected_binding)
    assignments = fields['assignments']
    check_ledger(assignments, launch_status)
    latest = latest_seats(assignments)
    reviewers = review_seats(latest, fields['mode'])
    inspection = retained_inputs(fields, Path(opened['delivery_root']))
    ruled = is_checked(fields)
    check_review_round(latest, reviewers, inspection, ruled)
    for item in assignments:
        if item is not latest[item['role']] and item.get('outcome_sha256'):
            checked.outcome(path, item['assignment'], item['attempt'], tree)
    inputs = inspection['inputs']
    check_review_evidence(inputs, plan_review(fields))
    brief, _ = read_brief(Path(opened['ticket_run']))
    validate_history(brief)
    links = brief['rounds']
    check_linked(str(path), links)
    authors, history, provenance = producers(
        fields, brief, links[:links.index(str(path))], opened, inputs, reports=reports, checked=checked)
    check_independence(latest, latest.keys() if ruled else reviewers, authors)
    for role, item in latest.items():
        check_writer(fields, role, item['writer'], history)
        outcome, digest = checked.outcome(path, item['assignment'], item['attempt'], tree)
        check_latest_handoff(role, item, reviewers, outcome, digest, ruled)
        if not ruled or outcome['verdict'] == 'APPROVED':
            check_approval_evidence(outcome, inputs['evidence'])
    if ruled:
        # The one answer decides, whatever the two verdicts say (ADR-051).
        from ._checked import answer
        check_answer(answer(opened, brief, path, fields, checked=checked, reports=reports))
    return {**fields, 'inspection': inspection, 'producer_writers': sorted(authors), **provenance}


def review_candidate(path, *, reports=None):
    """A linked review round's binding and producer provenance, before any verdict: what review_preflight asks."""
    path = Path(path).absolute()
    fields, _, opened, _ = _round(path)
    inspection = retained_inputs(fields, Path(opened['delivery_root']))
    brief, _ = read_brief(Path(opened['ticket_run']))
    links = brief['rounds']
    check_linked(str(path), links)
    _, _, provenance = producers(fields, brief, links[:links.index(str(path))], opened, inspection['inputs'],
                                 reports=reports)
    return {**fields, 'inspection': inspection, **provenance}


def check(args):
    from .gate import verify_predecessors
    _, _, opened, _ = _round(args.round_file, args.root)
    fields = check_round(Path(args.round_file), args.binding)
    verify_predecessors(opened, fields, preflight=fields)
    return result(fields, judgment_required=('Verify actual attribution, evidence meaning, review scope and fresh-context isolation independently.',))


def register(parser):
    from . import _owner_answers, _review_approval, _review_disposition, _review_recovery
    actions = parser.add_subparsers(required=True)
    _review_approval.register(actions)
    _review_disposition.register(actions)
    _owner_answers.register(actions)
    action = actions.add_parser('resolve')
    action.add_argument('dispatch')
    action.set_defaults(handler=_review_recovery.inspect)
    action = actions.add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
