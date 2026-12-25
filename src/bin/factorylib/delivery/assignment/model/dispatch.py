"""Dispatch preparation."""
import re

from ....core import Failure, component
from .vocabulary import CHECKER, LANES, LAST_LOOK

PRODUCER_LANES = ('author', 'fixer')
SHA256 = re.compile(r'[0-9a-f]{64}')
# What the factory writes beside one lane's dispatch of a checked round, for that lane alone (ADR-051).
CLAIMS, OPEN_ITEMS, CARRIED_GAPS, CHANGES, ANSWERS, GAP_REASONS = LANE_FILES = (
    'claims.md', 'open-items.md', 'carried-gaps.md', 'changes.diff', 'owner-answers.md', 'gap-reasons.md')


def require_registered_round(brief, opened, link):
    """Refuse a dispatch round the pinned ticket brief does not register, or a brief without a route."""
    if (any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket'))
            or link not in brief['rounds'] or not brief['routes']):
        raise Failure('invalid_brief', 'Unregistered dispatch round')


def require_on_route(fields, active):
    """Refuse a round whose gate, mode, checklist or scope lies outside the active delivery route."""
    gate, scope = fields['gate'], fields['scope']
    if gate == LAST_LOOK:
        return  # It follows every route that has a checked decision, and stands for none.
    if (gate not in ('architecture', 'tests', 'code', 'documentation', 'final')
            or fields['mode'] != active['mode'] or fields.get('checklist', False) != active['checklist']
            or (gate == 'final') != (active['mode'] == 'light' or active['checklist'])
            or (gate in ('tests', 'code') and (scope != 'ticket') != active['staged'])
            or (gate == 'documentation' and not active['docs_required'])):
        raise Failure('invalid_route', 'Round is outside the active delivery route')


def require_after_prerequisites(refs, rounds, link):
    """Refuse a producer round registered before the rounds whose approvals it consumes."""
    if not refs.keys() <= set(rounds[:rounds.index(link)]):
        raise Failure('invalid_gate', 'Open a producer round after its prerequisites')


def require_after_tests(tests, rounds, link):
    """Refuse an implementation round registered before its approved tests round."""
    if link not in rounds or tests['path'] not in rounds[:rounds.index(link)]:
        raise Failure('invalid_gate', 'Open a production round after its approved tests')


def require_review_input(path, name, parent, parts, producers):
    """Refuse workflow history as a review input: producer outcomes, attempt outcomes, ledgers, review control, feedback.

    `path` is the input's delivery-root-relative path, `name` and `parent` its file and directory names,
    `parts` its relative parts; `producers` are the review's accepted producers.
    """
    if (any(path == producer['path'] for producer in producers)
            or (name == 'outcome.md' and parent.startswith('attempt-'))
            or 'review-control' in parts or 'feedback' in parts
            or name in LANE_FILES and parent.startswith('attempt-')
            or name in ('verdict.md', 'ticket-run.md', 'round.md', 'dispatch.md')):
        raise Failure('invalid_manifest', 'Review inputs cannot include workflow history')


def require_lane_inputs(role, sources):
    """Refuse earlier findings, rulings or the diff for a lane that must not see them (O8, A9): the fresh reviewer,
    also a replacement of one, judges the whole version as if nobody had."""
    if sources and role not in ('contextual-a', CHECKER):
        raise Failure('review_isolation', f'A dispatch of {role} never carries earlier findings, rulings or changes')


def evidence_roles(fields, inputs, verified, observations, matches_baseline):
    """The purpose label of each review evidence path: follow copied baseline bytes, keep candidate eligibility path-specific.

    `verified` are the verified predecessor decisions by (gate, scope); `matches_baseline(observations,
    digest, revision)` answers whether a log's recorded revisions are that baseline's.
    """
    labels = {}
    copies = {}
    for item in inputs['evidence']:
        copies.setdefault(item['sha256'], []).append(item['path'])

    def baseline(source, scope):
        proof = source.get('proof')
        if not isinstance(proof, dict):
            return
        classification = proof.get('baseline')
        revision = source.get('revision' if scope.startswith('slice-') else 'baseline_revision')
        if not revision or classification not in ('red', 'existing', 'not_applicable'):
            return
        for item in source['evidence']:
            checks = [name for name in ('baseline_setup', 'baseline') if proof.get(name + '_evidence') == item['path']]
            if checks and (source is not inputs or matches_baseline(observations, item['sha256'], revision)):
                for path in copies.get(item['sha256'], ()):
                    purpose = f'({classification})' if 'baseline' in checks else '(setup only)'
                    labels.setdefault(path, []).append(f"Predecessor {revision} {purpose}: {', '.join(checks)}")

    for (gate, scope), prior in verified.items():
        if gate == 'tests' and scope != 'plan':
            baseline(prior['inspection']['inputs'], scope)
    if fields['gate'] in ('tests', 'final') and fields['scope'] != 'plan' and not fields.get('checklist'):
        baseline(inputs, fields['scope'])
    for digest, paths in copies.items():
        for revision in observations['baselines'].get(digest, ()):
            if isinstance(revision, str) and re.fullmatch('[a-f0-9]{40}(?:[a-f0-9]{24})?', revision):
                for path in paths:
                    parts = labels.setdefault(path, [])
                    if not any(p.startswith(f'Predecessor {revision} ') for p in parts):
                        parts.append(f'Predecessor {revision} (recorded baseline check)')
    if observations['candidate_evidence'] and inputs.get('revision'):
        green = set(observations['green'])
        proof = inputs.get('proof')
        eligible = set(observations['candidate_evidence'])
        for item in inputs['evidence']:
            path = item['path']
            if path not in eligible:
                continue
            if path not in green:
                labels.setdefault(path, []).append(f"Eligible for replay on {inputs['revision']}; not setup or behavior proof")
                continue
            checks = [name for name in ('setup', 'behavior')
                      if isinstance(proof, dict) and proof.get(name + '_evidence') == path]
            if checks or inputs['revision'] in observations['revisions'].get(item['sha256'], ()):
                label = f"Candidate {inputs['revision']}: {', '.join(checks) or 'recorded observation'}"
            else:
                label = f"Eligible for setup or behavior on {inputs['revision']}; verify actual revision and results"
            labels.setdefault(path, []).append(label)
    return {path: '; '.join(parts) for path, parts in labels.items()}


def artifact_roles(inputs):
    """The role label of the designated technical artifact, by role and digest (ADR-016).

    Never by the path or round that captured it: the same bytes retained by an earlier round are the same artifact.
    """
    path = inputs.get('technical_artifact')
    digest = next((item['sha256'] for item in inputs['artifact'] if item['path'] == path), None)
    if not digest:
        return {}
    return {path: f'Designated technical artifact, sha256 {digest}: the artifact this decision reviews, '
                  'whichever round retained it'}


def require_attempt(attempt):
    """Refuse an attempt ordinal that is not a positive integer."""
    if type(attempt) is not int or attempt < 1:
        raise Failure('invalid_attempt', 'Attempt must be positive')


def require_assignable(fields, role):
    """Refuse an assignment the round cannot receive: preflight inputs, or production under a checklist."""
    if fields['gate'] == 'inputs':
        raise Failure('invalid_round', 'Preflight inputs cannot receive assignments')
    if fields['gate'] == LAST_LOOK and role != CHECKER:
        raise Failure('invalid_round', 'Only a checker takes the last look')
    if fields.get('checklist') and role in PRODUCER_LANES:
        raise Failure('invalid_round', 'A checklist permits verification, not implementation')
    if (fields['gate'], fields.get('scope')) == ('code', 'cumulative') and role in PRODUCER_LANES:
        # No author or fixer produces it: the cumulative review approves the last GREEN slice candidate (ADR-026).
        raise Failure('invalid_round', 'The cumulative review approves the last GREEN slice candidate; '
                                       'dispatch the correction on its slice')


def check_ledger_entry(item):
    """Refuse a malformed assignment entry of a round ledger."""
    if (not isinstance(item, dict) or not isinstance(item.get('assignment'), str) or
            not isinstance(item.get('writer'), str) or item.get('role') not in LANES or
            type(item.get('attempt')) is not int or item['attempt'] < 1 or
            not isinstance(item.get('sha256'), str) or
            not SHA256.fullmatch(item['sha256'])):
        raise Failure('invalid_round', 'Malformed assignment metadata')
    component(item['assignment'])
    component(item['writer'])


def require_new_assignment(assignments, assignment, role, attempt):
    """Refuse an assignment id, or a lane attempt, the round already registers."""
    if any(item.get('assignment') == assignment or
           (item.get('role') == role and item.get('attempt') == attempt) for item in assignments):
        raise Failure('assignment_exists', 'Assignment or role attempt already registered')


def needs_approved_inputs(gate, role):
    """Whether a dispatch binds its predecessors' approvals: production of tests or documentation."""
    return gate in ('tests', 'documentation') and role in PRODUCER_LANES


def needs_approved_tests(gate, role):
    """Whether a dispatch binds its approved tests: production of code."""
    return gate == 'code' and role in PRODUCER_LANES
