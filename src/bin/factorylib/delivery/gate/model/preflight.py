"""Staged proof: may a review be spent on this binding? (ADR-018)

The checks that need no verdict, as findings. Each finding names a code, the bound field it is about,
a reason and a remedy:
- rebind: a new round can bind existing retained originals (listed as candidates, when there are any);
- new_proof: the observation the binding needs does not exist yet;
- fix: the artifact itself needs a correction by its producer;
- order: the decision is out of dependency order.

A round stamped with PROOF_RULE also requires each proof field to cite execution output, as the
Assignment's execution_output decides it (ADR-025). An unstamped round keeps its earlier answer.

`verify_sequence` and `renewed` ask the same findings and refuse with the first one's message, so
`gate check` and the surfaces before the verdicts give one answer.
"""
from ....core import Failure
from ...assignment import NOT_OUTPUT, execution_output
from .bindings import technical_digest
from .rounds import renewal_boundary

REMEDIES = ('rebind', 'new_proof', 'fix', 'order')
# The proof rule round create stamps on a review round: its proof must cite execution output (ADR-025).
PROOF_RULE = 2

_PROOF = 'Require successful setup and bound observations for the reviewed decision'
# The message each finding raises where a surface refuses on the first one.
_MESSAGES = {
    'proof_missing': _PROOF,
    'proof_unexpected': _PROOF,
    'proof_status': _PROOF,
    'proof_evidence': _PROOF,
    'evidence_authored': 'Proof must cite execution output, never authored text',
    'baseline_classification': 'Invalid reviewed baseline classification',
    'baseline_evidence_revision': 'Baseline evidence belongs to a different revision',
    'predecessor_revision': 'Slice test baseline must follow the previous approved GREEN candidate',
    'baseline_commit': 'Expected the exact pre-change commit',
    'green_stale': 'Slice GREEN must cite the current implementation observations',
}
_PROOF_CODES = {'proof_missing', 'proof_unexpected', 'proof_status', 'proof_evidence', 'evidence_authored',
                'baseline_classification'}


def _finding(code, field, reason, remedy, candidates=None):
    finding = {'code': code, 'field': field, 'reason': reason, 'remedy': remedy}
    if candidates is not None:
        finding['candidates'] = candidates
    return finding


def raise_first(findings):
    """Refuse with the first finding, as the gate sequence always has."""
    if findings:
        raise Failure('invalid_gate', _MESSAGES[findings[0]['code']])


def matches_baseline(fields, digest, revision):
    """Whether every revision associated with an evidence digest is the given baseline revision."""
    # An explicit baseline check can share a log with candidate checks.
    revisions = fields['baselines'].get(digest, fields['revisions'].get(digest, ()))
    return all(value == revision for value in revisions)


def _attributed(fields, digest, revision):
    """Whether an evidence digest is explicitly associated with the revision, and only with it."""
    revisions = fields['baselines'].get(digest, fields['revisions'].get(digest, ()))
    return bool(revisions) and all(value == revision for value in revisions)


def proof_outputs(current):
    """The observed facts of a round's retained evidence when its proof must be execution output, else None.

    Only a round stamped with PROOF_RULE is held to it; earlier rounds replay unchanged (ADR-006, ADR-025).
    """
    rule = current.get('proof_rule')
    if not isinstance(rule, int) or isinstance(rule, bool) or rule < PROOF_RULE:
        return None
    return current.get('evidence_origins') or {}


def proof_findings(inputs, baseline, staged=False, outputs=None):
    """Is the bound proof complete: successful setup and bound observations, and a valid baseline?

    baseline selects the test proof (baseline setup and baseline, classified) over the GREEN proof
    (setup and behavior). A staged slice may also classify its baseline not_applicable. With outputs,
    proof_outputs' facts by path, each cited observation must also be execution output (ADR-025).
    """
    names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
    expected = {name + suffix for name in names for suffix in ('_status', '_evidence')}
    if baseline:
        expected.add('baseline')
    proof = inputs.get('proof')
    if not isinstance(proof, dict):
        return [_finding('proof_missing', 'proof', f'Bind proof with {", ".join(sorted(expected))}', 'rebind')]
    findings = [_finding('proof_missing', f'proof.{key}', 'Missing from the bound proof', 'rebind')
                for key in sorted(expected - proof.keys())]
    findings += [_finding('proof_unexpected', f'proof.{key}', 'Not part of this proof', 'rebind')
                 for key in sorted(proof.keys() - expected, key=str)]
    evidence = {item['path']: item.get('sha256') for item in inputs['evidence']}
    for name in names:
        if name + '_status' in proof and proof[name + '_status'] != 'passed':
            findings.append(_finding('proof_status', f'proof.{name}_status',
                                     f'The {name.replace("_", " ")} observation did not pass', 'new_proof'))
        cited = proof.get(name + '_evidence')
        if name + '_evidence' in proof and (not isinstance(cited, str) or cited not in evidence):
            findings.append(_finding('proof_evidence', f'proof.{name}_evidence',
                                     'Cite evidence bound in this round', 'rebind'))
        elif name + '_evidence' in proof and outputs is not None:
            # A file never observed is no output: blank, not authored.
            facts = outputs.get(cited, {'authored': False, 'empty': True})
            reason = execution_output(cited, evidence[cited], **facts)
            if reason:
                findings.append(_finding('evidence_authored', f'proof.{name}_evidence', NOT_OUTPUT[reason],
                                         'new_proof'))
    allowed = ('red', 'existing', 'not_applicable') if staged else ('red', 'existing')
    if baseline and 'baseline' in proof and proof['baseline'] not in allowed:
        findings.append(_finding('baseline_classification', 'proof.baseline',
                                 f'Classify the baseline as one of {", ".join(allowed)}', 'rebind'))
    return findings


def predecessor_field(gate, scope):
    """The binding field that names the revision a decision's work starts from: `revision` for the tests of a slice, whose
    code does not exist yet, and `baseline_revision` for any other, whose `revision` is the candidate. A baseline proof
    observes that revision, and a patch of the work applies to it."""
    return 'revision' if gate == 'tests' and scope.startswith('slice-') else 'baseline_revision'


def staged_test_findings(current, scope, predecessor, commit):
    """Is a tests decision's baseline proof bound to the revision it must start from?

    A slice starts from its exact predecessor `revision`: the previous slice's approved GREEN
    candidate, or the exact pre-change commit for the first slice. A whole-ticket decision starts
    from `baseline_revision`. commit(revision) resolves a revision to its exact commit, or not.
    """
    inputs = current['inspection']['inputs']
    staged = scope.startswith('slice-')
    findings = proof_findings(inputs, True, staged, proof_outputs(current))
    field = predecessor_field('tests', scope)
    baseline = inputs.get(field)
    proof = inputs.get('proof') if isinstance(inputs.get('proof'), dict) else {}
    for name in ('baseline_setup_evidence', 'baseline_evidence'):
        if not isinstance(proof.get(name), str):
            continue
        if any(entry['path'] == proof[name] and not matches_baseline(current, entry['sha256'], baseline)
               for entry in inputs['evidence']):
            findings.append(_finding(
                'baseline_evidence_revision', f'proof.{name}',
                f'Observed on another revision than {field} {baseline}' if baseline else
                f'Observed on a revision; bind it as {field}', 'new_proof' if baseline else 'rebind'))
    if predecessor:
        if baseline != predecessor:
            findings.append(_finding(
                'predecessor_revision', field,
                f'Bind the previous approved GREEN candidate {predecessor} as {field}' if not baseline else
                f'{baseline} is not the previous approved GREEN candidate {predecessor}',
                'rebind' if not baseline else 'new_proof', [{'revision': predecessor}]))
    elif not baseline or len(baseline) != 40 or commit(baseline) != baseline:
        findings.append(_finding('baseline_commit', field, f'Bind the exact pre-change commit as {field}', 'rebind'))
    return findings


def slice_green_findings(current):
    """Does a slice candidate's GREEN proof cite the current implementation's observations?"""
    inputs = current['inspection']['inputs']
    findings = proof_findings(inputs, False, outputs=proof_outputs(current))
    proof = inputs.get('proof') if isinstance(inputs.get('proof'), dict) else {}
    for name in ('setup_evidence', 'behavior_evidence'):
        if name in proof and isinstance(proof[name], str) and proof[name] not in current['green']:
            findings.append(_finding('green_stale', f'proof.{name}',
                                     'Cite an observation of the current implementation', 'new_proof'))
    return findings


def renewal_findings(old, replacement, event, checks=()):
    """Does a replacement decision renew a superseded approval: corrected inputs, new production and new evidence?

    The first reason it does not, or none. When the replacement's bound proof itself is incomplete,
    its proof findings.
    """
    gate, scope = old['gate'], old['scope']
    if replacement['round'] <= old['round']:
        return [_finding('renewal_order', 'round', f'Renew round {old["round"]} in a later round', 'order')]
    if gate == 'documentation' or scope == 'plan' and old['binding'] == replacement['binding']:
        return []
    prior = old['inspection']['inputs']
    current = replacement['inspection']['inputs']
    direct = gate in ('architecture', 'final') or (gate == 'tests' and scope == event['correction_scope'])
    if direct:
        original = technical_digest(prior)
        changed = technical_digest(current)
        if not changed:
            return [_finding('renewal_artifact', 'technical_artifact', 'Designate the corrected technical artifact',
                             'rebind')]
        if not original and 'decisions' in event:
            return [_finding('renewal_artifact', 'technical_artifact',
                             'The superseded approval designates no technical artifact to correct', 'fix')]
        if any(a['sha256'] == original for a in current['artifact']):
            return [_finding('renewal_unchanged', 'artifact', 'The superseded artifact is still bound', 'fix')]
        if any(changed == a['sha256'] for group in ('artifact', 'requirements', 'evidence', 'producers')
               for a in prior.get(group, [])):
            return [_finding('renewal_unchanged', 'technical_artifact',
                             'The designated artifact was already bound by the superseded approval', 'fix')]
        if gate in ('tests', 'final') and scope != 'plan':
            field = predecessor_field(gate, scope)
            if not current.get(field) or field in prior and current[field] != prior[field]:
                return [_finding('renewal_baseline', field,
                                 f'Bind the superseded approval\'s {field}' if field in prior else f'Bind {field}',
                                 'rebind', [{'revision': prior[field]}] if prior.get(field) else [])]
    # A new producer record or a renamed log is not a new observation.
    start = renewal_boundary(event)
    predecessor = current.get(predecessor_field('tests', scope))
    fresh = {e['path']: e['sha256'] for e in current['evidence']
             if replacement['first_seen'][e['sha256']] >= start and
             (gate not in ('tests', 'final') or matches_baseline(replacement, e['sha256'], predecessor))}
    latest = []
    if scope != 'cumulative':
        production = replacement['production_evidence']
        if gate == 'final' and replacement.get('light_correction'):
            production = production[:replacement['light_correction']['baseline_count']]
        producers = [evidence for index, role, evidence in production
                     if index >= event['after_rounds'] and (not direct or role == 'fixer')]
        if not producers:
            return [_finding('renewal_producer', 'producers',
                             'No accepted ' + ('fixer' if direct else 'producer') + ' output after the renewal', 'fix')]
        if gate == 'architecture' or scope == 'plan':
            return []
        latest = producers[-1]
        if gate != 'code':
            fresh = {e['path']: e['sha256'] for e in latest if fresh.get(e['path']) == e['sha256']}
    if gate == 'code':
        fresh = {path: digest for path, digest in fresh.items() if path in set(replacement['green'])}
    if gate in ('tests', 'final') or scope.startswith('slice-'):
        baseline = gate != 'code'
        findings = proof_findings(current, baseline, scope.startswith('slice-'), proof_outputs(replacement))
        if findings:
            return findings
        names = ('baseline_setup', 'baseline') if baseline else ('setup', 'behavior')
        candidates = _fresh_candidates(replacement, latest, fresh, start, gate, predecessor)
        findings = [_finding('renewal_stale_evidence', f'proof.{name}_evidence',
                             'Cite an observation made after the renewal', 'rebind' if candidates else 'new_proof',
                             candidates)
                    for name in names if current['proof'][name + '_evidence'] not in fresh]
        if findings:
            return findings
    if gate == 'final' and checks:
        correction = replacement.get('light_correction')
        if correction is not None and all(c['evidence'] == current['proof']['baseline_evidence']
                                          for c in checks if c['name'] == 'baseline'):
            return []
        return [_finding('renewal_checks', 'checks', 'The baseline check must cite the corrected baseline',
                         'new_proof')]
    if not fresh:
        return [_finding('renewal_fresh_evidence', 'evidence', 'Bind evidence observed after the renewal', 'new_proof')]
    if any(c['evidence'] not in fresh for c in checks if c['name'] in ('setup', 'behavior')):
        return [_finding('renewal_checks', 'checks', 'Cite evidence observed after the renewal', 'new_proof')]
    return []


def _fresh_candidates(replacement, latest, fresh, start, gate, revision):
    """The retained post-renewal producer observations a rebind could cite, bound or not."""
    found = dict(fresh)
    for entry in latest:
        if (replacement['first_seen'].get(entry['sha256'], start) >= start and
                (gate not in ('tests', 'final') or _attributed(replacement, entry['sha256'], revision))):
            found.setdefault(entry['path'], entry['sha256'])
    return [{'path': path, 'sha256': digest} for path, digest in found.items()]


def renewal_raises(findings):
    """renewed's legacy answer: proof findings refuse, any other finding is simply not a renewal."""
    if findings and findings[0]['code'] in _PROOF_CODES:
        raise_first(findings)
    return not findings


def slice_predecessor(keys, verified):
    """The revision a slice's tests start from: the last approved GREEN slice candidate before them, if any."""
    revisions = [verified[key]['inspection']['inputs'].get('revision') for key in keys
                 if key[0] == 'code' and key[1].startswith('slice-')]
    return revisions[-1] if revisions else None


def review_preflight(current, renewals, predecessor, commit):
    """May a review be spent on this binding? {ready, findings}

    Everything the gate requires of a review round that exists before its verdicts: the renewal of
    each approval it supersedes, a tests decision's baseline proof at its exact starting revision, and
    a slice candidate's GREEN proof. Seats, verdicts and a tests decision's candidate GREEN come later
    and are not asked. current is the round with its retained inputs and producer provenance;
    renewals are the (superseded round, renewal event) pairs of its gate and scope; predecessor is
    slice_predecessor's.
    """
    gate, scope = current['gate'], current['scope']
    findings = []
    for old, event in renewals:
        # A superseded round is not asked to renew itself; only a later round renews it.
        if old['round'] < current['round']:
            findings += renewal_findings(old, current, event)
    if gate == 'tests' and scope != 'plan':
        findings += staged_test_findings(current, scope, predecessor, commit)
    elif gate == 'code' and scope.startswith('slice-'):
        findings += slice_green_findings(current)
    unique = {}
    for finding in findings:
        unique.setdefault((finding['code'], finding['field']), finding)
    findings = [_with_candidates(current, predecessor, finding) for finding in unique.values()]
    return {'ready': not findings, 'findings': findings}


def _with_candidates(current, predecessor, finding):
    """A rebind finding lists the retained producer observations it could cite; it never copies them."""
    if finding['remedy'] != 'rebind' or 'candidates' in finding:
        return finding
    candidates = []
    field = finding['field']
    if field == 'proof' or field.startswith('proof.') and field.endswith('_evidence'):
        inputs = current['inspection']['inputs']
        if current['gate'] == 'tests':
            bound = predecessor_field(current['gate'], current['scope'])
            revision = predecessor or inputs.get(bound)
        else:
            revision = inputs.get('revision')
        seen = set()
        for _, _, entries in reversed(current.get('production_evidence', ())):
            for entry in entries:
                if entry['path'] not in seen and revision and _attributed(current, entry['sha256'], revision):
                    seen.add(entry['path'])
                    candidates.append({'path': entry['path'], 'sha256': entry['sha256']})
    return {**finding, 'candidates': candidates}


def check_review_ready(decision):
    """Refuse to spend a review on a binding review_preflight finds incomplete, naming every finding."""
    if not decision['ready']:
        fields = ', '.join(finding['field'] for finding in decision['findings'])
        raise Failure('review_preflight', f'Complete the staged proof before review: {fields}',
                      {'findings': decision['findings']})
