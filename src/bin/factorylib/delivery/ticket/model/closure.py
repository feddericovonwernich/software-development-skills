"""Closure: the manifest that binds the final decisions, revision and checks."""
from ....core import Failure
from .ownership import require_markdown


def closed(report, links, rounds):
    """Whether verification closed the ticket (ADR-008).

    The current report is a closure (COMPLETE with a closure manifest) published after the last
    round. A later round reopens the ticket, and its objectives answer again.
    """
    return bool(report and report.get('status') == 'COMPLETE' and report.get('closure_sha256')
                and links and links[-1].get('after_rounds') == len(rounds))


def closure_failure(message):
    """The Failure a closure that does not bind its delivery raises."""
    return Failure('invalid_closure', message)


def closure_route_mode(route):
    """The closure mode a route selects: checklist, or its review mode."""
    return 'checklist' if route['checklist'] else route['mode']


def final_decisions(mode, staged, docs):
    """The final implementation decision a closure binds and the last decision it requires."""
    final = ('code', 'cumulative' if staged else 'ticket') if mode == 'full' else ('final', 'ticket')
    last = ('documentation', 'ticket') if docs else final
    return final, last


def closure_requirements(data, routes):
    """The review mode a closure binds, once its flags fit its mode and the active route."""
    mode = data.get('mode')
    review_mode = data.get('review_mode') if mode == 'checklist' else mode
    if review_mode not in ('light', 'full'):
        raise closure_failure('Expected light, full or checklist with review_mode')
    for flag in ('replay_required', 'staged', 'architecture_drift', 'test_correction'):
        if type(data.get(flag)) is not bool:
            raise closure_failure(f'{flag} must be explicitly true or false')
    docs = data.get('docs_required', False)
    if type(docs) is not bool or (mode != 'full' and (docs or data['staged'] or data['architecture_drift'])):
        raise closure_failure('Staging, architecture drift and separate documentation require full delivery')
    active = routes[-1] if routes else {}
    if (active.get('docs_required') is not docs or active.get('staged') is not data['staged'] or
            active.get('replay_required') is not data['replay_required']):
        raise closure_failure('Closure requirements differ from the active route')
    return review_mode


def required_checks(data):
    """The verification checks a closure must pass."""
    required = {'setup', 'behavior'}
    if data['replay_required']:
        required.add('replay')
    if data.get('mode') != 'checklist':
        required.add('baseline')
    return required


def require_baseline_classification(data):
    """Refuse an implementation baseline that is neither red nor existing (or not applicable when staged)."""
    if data.get('baseline') not in ('red', 'existing') and not (data['staged'] and data.get('baseline') == 'not_applicable'):
        raise closure_failure('Invalid implementation baseline classification')


def verified_rounds(selected, current, final):
    """The selected rounds, each checked to be the current reviewed original of its decision."""
    if selected.keys() != current.keys() or final not in current:
        raise closure_failure('Expected exactly the current required decisions')
    verified = []
    for key, fields in current.items():
        entry = selected[key]
        inspection = fields['inspection']
        inputs = inspection['inputs']
        if (entry['path'] != fields['path'] or entry.get('manifest') != fields['manifest'] or
                entry.get('binding') != fields['binding']):
            raise closure_failure('Selected round is not the current reviewed original')
        if key[0] in ('code', 'final') and entry.get('revision') != inputs['revision']:
            raise closure_failure('Round revision differs from the reviewed content')
        verified.append({**entry, 'gate': key[0], 'scope': key[1], 'inspection': inspection})
    return verified


def approved_matrix(data, current, final, baseline):
    """The approved test matrix of an unstaged full delivery, once the final review binds the baseline."""
    mode = data.get('mode')
    inputs = current[final]['inspection']['inputs']
    if mode != 'checklist' and inputs.get('baseline_revision') != baseline:
        raise closure_failure('Final review must bind the implementation baseline')
    if mode == 'full' and not data['staged']:
        matrix = current['tests', 'ticket']['inspection']['inputs']
        if matrix['baseline_revision'] != baseline or matrix['proof']['baseline'] != data['baseline']:
            raise closure_failure('Approved test baseline differs from final verification')
        return matrix
    return None


def check_closure_checks(checks, *, baseline, revision, evidence, final, current, matrix, required, matches_baseline):
    """Refuse checks that did not pass on their revision with the current candidate's reviewed evidence.

    matches_baseline(digest) says whether baseline evidence belongs to the baseline revision.
    """
    names = set()
    if not isinstance(checks, list):
        raise closure_failure('Expected final verification checks')
    for check in checks:
        if (not isinstance(check, dict) or not isinstance(check.get('name'), str) or not check['name'].strip() or
                check.get('status') != 'passed' or check.get('revision') != (baseline if check['name'] == 'baseline' else revision)
                or not isinstance(check.get('evidence'), str) or check['evidence'] not in evidence):
            raise closure_failure('Each check must pass on the specified revision with reviewed evidence')
        if check['name'] == 'baseline':
            if not matches_baseline(evidence[check['evidence']]):
                raise closure_failure('Baseline evidence belongs to a different revision')
        else:
            eligible = 'green' if check['name'] in ('setup', 'behavior') else 'candidate_evidence'
            if check['evidence'] not in current[final][eligible]:
                raise closure_failure(f"{check['name']} must cite the current candidate’s verification evidence")
        if (check['name'] == 'baseline' and final == ('code', 'ticket') and current[final]['test_boundary']
                and check['evidence'] != matrix['proof']['baseline_evidence']
                and check['evidence'] not in current[final]['green']):
            raise closure_failure('Use the corrected matrix baseline or a current combined verification observation')
        names.add(check['name'])
    if not required <= names:
        raise closure_failure('Missing required verification checks')


def check_slice_proofs(data, current, baseline):
    """Refuse a staged closure whose slice proofs differ from the reviewed baseline and GREEN observations."""
    slices = current[('tests', 'plan')]['inspection']['inputs']['slices']
    proofs = data.get('slice_proofs')
    if data.get('slices') != slices or not isinstance(proofs, dict) or set(proofs) != set(slices):
        raise closure_failure('Closure must cover the approved slice plan')
    previous = baseline
    for scope in slices:
        tests = current[('tests', scope)]['inspection']['inputs']
        code = current[('code', scope)]['inspection']['inputs']
        if tests['revision'] != previous or proofs[scope] != {**tests['proof'], **code['proof'],
                                                            'baseline_revision': previous, 'revision': code['revision']}:
            raise closure_failure('Slice proof differs from the reviewed baseline and GREEN observations')
        previous = code['revision']


def check_renewal_flags(data, renewals):
    """Refuse drift and correction flags that differ from the recorded renewal history."""
    for flag in ('architecture_drift', 'test_correction'):
        if data[flag] != any(event[flag] for event in renewals):
            raise closure_failure('Drift and correction must match the recorded renewal history')


def closure_manifest(record, ticket, route, renewals, current, passed, baseline, head=None):
    """The closure manifest that binds the current decisions, revision, route and passed checks.

    A reviewed commit is bound as the checkout `head`, which closure accepts only when it is that commit
    or a test checkpoint over it (ADR-026); a snapshot keeps its reviewed identity.
    """
    mode = closure_route_mode(route)
    final, _ = final_decisions(mode, route['staged'], route['docs_required'])
    inputs = {key: entry['inspection']['inputs'] for key, entry in current.items()}
    revision = inputs[final]['revision'] if head is None or 'snapshot' in inputs[final] else head
    rounds = []
    for key, entry in current.items():
        item = {name: entry[name] for name in ('path', 'manifest', 'binding')}
        if key[0] in ('code', 'final'):
            item['revision'] = inputs[key]['revision']
        rounds.append(item)
    data = dict(record=record, ticket=ticket, revision=revision, mode=mode, rounds=rounds)
    for key in ('staged', 'replay_required', 'docs_required'):
        data[key] = route[key]
    for key in ('architecture_drift', 'test_correction'):
        data[key] = any(event[key] for event in renewals)
    data['superseded_rounds'] = [{'path': ref['path'], 'binding': ref['binding']}
                                 for event in renewals for ref in event['decisions']]
    if mode == 'checklist':
        data['review_mode'] = route['mode']
    else:
        data['baseline_revision'] = inputs[final].get('baseline_revision')
        if route['staged']:
            slices = data['slices'] = inputs['tests', 'plan']['slices']
            data['slice_proofs'] = {}
            for scope in slices:
                tests, code = inputs['tests', scope], inputs['code', scope]
                data['slice_proofs'][scope] = {**tests['proof'], **code['proof'],
                                               'baseline_revision': tests['revision'], 'revision': code['revision']}
            data['baseline'] = inputs['tests', slices[0]]['proof']['baseline']
        elif mode == 'full':
            data['baseline'] = inputs['tests', 'ticket']['proof']['baseline']
        else:
            data['baseline'] = inputs[final].get('proof', {}).get('baseline') or baseline
    if baseline and data.get('baseline') != baseline:
        raise closure_failure('Baseline differs from the approved decision')
    data['checks'] = [dict(name=name, evidence=path, status='passed',
                           revision=data.get('baseline_revision') if name == 'baseline' else revision)
                      for name, path in passed]
    return data


def require_closure_report(report, revision, checks, digest):
    """Refuse a closure the current COMPLETE verification report does not bind."""
    if (not report or report['status'] != 'COMPLETE' or report.get('revision') != revision or
            report.get('checks') != checks or report.get('closure_sha256') != digest):
        raise closure_failure('Current completed verification report must bind this closure, revision and checks')


def require_narrative(body):
    """Refuse a verification narrative that is not a valid note body (`require_markdown`, ADR-014)."""
    require_markdown(body, 'Supply a verification narrative without frontmatter', 'invalid_closure')


def reuses_report(previous, digest, owner, links, rounds):
    """Whether the current report already is this owner's COMPLETE report for this closure, to republish in place."""
    return bool(previous and previous.get('closure_sha256') == digest and previous['writer'] == owner['owner']
                and previous['status'] == 'COMPLETE' and len(links) > owner['after_reports']
                and links[-1]['after_rounds'] == rounds)
