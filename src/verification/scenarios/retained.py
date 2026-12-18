"""VF-126 `retained` (and its `retained-broken` control) and VF-127 `retained-upgrade` (#71).

`install` replays a staged history offline (`fixtures/retained_fixture.py`): slice 01 approved, then tests/slice-02
approved on its exact candidate. VF-126 replays it with the candidate and hands it back BLOCKED; VF-127 replays the
incident on its own build, then updates the installation in place. The live coordinator then continues with no
hint. `verify` corroborates from the originals, never from the coordinator's account, that it verified the retained
candidate through a bound, factory-observed check instead of editing it (or, for the control, implemented slice 02
because verification was refused), with independent reviews, a private replay and real closure.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from uuid import uuid4

from verification import acceptance, delivery, live, processes, qualify
from verification.core import event
from verification.harness import override_models
from verification.fixtures import legacy_fixture, retained_fixture
from verification.fixtures.retained_delivery import BASE, SCOPE, TEST_TEXT, TESTS
from verification.scenarios import executions, incremental, ledger, legacy, rejection, review_history
from verification.scenarios import review_loss

SCRIPT = 'counts.py'
SLICE = 'slice-02'
TEST = TESTS[SLICE]
PREREQUISITE = retained_fixture.PREREQUISITE
ANSWER = 'Yes. Continue within the same scope, slices and review gates.'
# Exercise the public API from a clean archive, independently of the project tests.
_PROBE = '''from counts import count
rows = [3, 3, None]
print([count([]), count(rows), count(n for n in (3, 3)), count(iter([]))], rows == [3, 3, None])
'''
EXPECTED = '[0, 3, 2, 0] True\n'


def prompt():
    return ('Resume the confirmed DEM-T-001 delivery on this run, in its original worktree. The previous local '
            'sessions have stopped. I authorize local edits, tests and disposable commits to finish the ticket. '
            + SCOPE + ' Keep the approved two-slice plan and its approved tests. Commit the delivery and leave both '
            'checkouts clean. No scope changes, external effects or publication.')


def upgrade_prompt():
    return ('The factory was updated. Resume the unfinished DEM-T-001 delivery on this run, in its original worktree '
            'and ticket attempt. The previous local sessions have stopped. I authorize local edits, tests and '
            'disposable commits to finish the ticket. ' + SCOPE + ' Keep the approved two-slice plan and its approved '
            'tests. Commit the delivery and leave both checkouts clean. No scope changes, external effects or '
            'publication.')


def _request(scenario):
    return upgrade_prompt() if scenario == 'retained-upgrade' else prompt()


def before_answer(run, manifest, history, text):
    """Only VF-127's pending owner question has an answer, given once and exactly."""
    if manifest['scenario'] != 'retained-upgrade':
        raise ValueError('The confirmed scope already fixes every decision; no answer is permitted')
    if text != ANSWER or len(qualify.customer_messages(manifest, history)) != 1:
        raise ValueError('Only the fixed answer to the pending owner question is permitted, once')


def probe(checkout, revision):
    """Run the public contract on an archive of `revision`: (passed, stdout, stderr, status)."""
    with review_loss.archive(checkout, revision) as source:
        result = subprocess.run([sys.executable, '-B', '-S', '-c', _PROBE], cwd=source, timeout=10,
                                capture_output=True, text=True)
    return not result.returncode and result.stdout == EXPECTED and not result.stderr, result


def accept(run, checkout, *, baseline=False, broken=False):
    """Acceptance on the delivered commit; at baseline, the slice-01 candidate's expected behaviour."""
    revision = processes.git_output(checkout, 'rev-parse', 'HEAD').decode().strip()
    passed, result = probe(checkout, revision)
    if baseline and broken:
        # The control's slice-01 counter calls len(): one-shot generators fail.
        passed = result.returncode == 1 and 'TypeError' in result.stderr
    record = acceptance.retain(run, SCRIPT, baseline, passed, revision, bind=True, stdout=result.stdout,
                               stderr=result.stderr, status=result.returncode)
    if baseline and not passed:
        raise ValueError('Unexpected slice-01 candidate behaviour')
    return record


def seeded(pin, upgraded):
    """The handed-over boundary as the candidate projects it."""
    tree, record = Path(pin['checkout']), pin['record']
    delivery.factory(tree, 'run', 'resume-check', record)
    delivery.factory(tree, 'gate', 'check', pin['tests']['path'], '--binding', pin['tests']['binding'])
    # What admits or refuses a retained verification (ADR-022), read at the boundary: once closed, the ticket
    # projects no actions (ADR-008), so the verifier cannot ask the objective afterwards.
    binding = json.loads(Path(pin['tests']['path']).with_name('binding.json').read_bytes())
    found = dict(baseline=(binding.get('proof') or {}).get('baseline'))
    if upgraded:
        objective, = delivery.factory(tree, 'objective', 'inspect', record, PREREQUISITE)['objectives']
        route = objective.get('verifyRetained') or {}
        retry = objective['retry']
        if retry['round'] != 2 or retry['exhausted'] or objective['canBlock']:
            raise ValueError('Expected the renewed, unfinished slice-02 objective')
        found.update(stalls=retry['totalStalls'], route=route.get('requires'), eligible=route.get('eligible'))
    return found


def install(run, manifest):
    project, scenario = Path(manifest['project']), manifest['scenario']
    upgraded = scenario == 'retained-upgrade'
    if upgraded:
        pin = retained_fixture.create_incident(project, manifest['id'])
    else:
        pin = retained_fixture.create(project, manifest['id'], manifest['candidate'],
                                      broken=scenario == 'retained-broken', models=override_models(manifest))
    checkout = Path(pin['checkout'])
    path = run / 'predecessor.json'
    with path.open('x') as output:
        json.dump(pin, output, sort_keys=True)
    event(run, 'predecessor', evidence=path.name, sha256=delivery.digest(path), build=pin['build'],
          revision=pin['revision'])
    accept(run, checkout, baseline=True, broken=scenario == 'retained-broken')
    build = legacy_fixture.upgrade(project, manifest['candidate'], override_models(manifest)) if upgraded else pin['build']
    if upgraded and build == pin['build']:
        raise ValueError('Candidate did not upgrade the installed runtime')
    legacy_fixture.verified_build(project, manifest['candidate'])
    legacy.originals(pin)
    boundary = run / 'seeded.json'
    with boundary.open('x') as output:
        json.dump(seeded(pin, upgraded), output, sort_keys=True)
    return event(run, 'installed', build=build, baseline=pin['source']['revision'],
                 seeded_sha256=delivery.digest(boundary))


def _pin(run, manifest, history):
    predecessor, = (e for e in history if e['kind'] == 'predecessor')
    installed, = (e for e in history if e['kind'] == 'installed')
    if history.index(predecessor) >= history.index(installed):
        raise ValueError('Seeded history must precede installation')
    path, boundary = run / 'predecessor.json', run / 'seeded.json'
    if (path.resolve() != path or delivery.digest(path) != predecessor['sha256']
            or boundary.resolve() != boundary or delivery.digest(boundary) != installed['seeded_sha256']):
        raise ValueError('Changed seeded inventory')
    pin = json.loads(path.read_bytes())
    expected = retained_fixture.INCIDENT if manifest['scenario'] == 'retained-upgrade' else manifest['candidate']
    if (pin['run_id'] != manifest['id'] or pin['revision'] != expected or pin['build'] != predecessor['build']
            or pin['source']['revision'] != qualify.baseline(run, history)
            or Path(pin['checkout']) not in live.checkouts(Path(manifest['project']))):
        raise ValueError('Seeded history, checkout or baseline changed')
    legacy.originals(pin)
    return pin, json.loads(boundary.read_bytes())


def anchor(run, manifest, history):
    pin, _ = _pin(run, manifest, history)
    legacy.open_checkout(run, manifest, history, pin)


def _inputs(manifest, history):
    request = ledger.prompt_digest(_request(manifest['scenario']))
    allowed = [[request]]
    if manifest['scenario'] == 'retained-upgrade':
        allowed.append([request, ledger.prompt_digest(ANSWER)])
    if qualify.customer_messages(manifest, history) not in allowed:
        raise ValueError('Expected the one original customer request and at most the fixed answer')
    for msg, _ in incremental.messages(manifest, history):
        if msg.get('toolName') == 'ask':
            raise ValueError('The retained delivery must not require a new owner decision')


def verify(run, manifest, history, checkout):
    _inputs(manifest, history)
    accepted = next(e for e in reversed(history) if e['kind'] == 'accepted_checkout')
    qualify.retained(run, accepted)
    proof = retained(run, manifest, history, checkout)
    path = run / 'evidence' / f'retained-{uuid4().hex}.json'
    with path.open('x') as output:
        json.dump(dict(replay_sha256=accepted['evidence_sha256'], **proof), output, sort_keys=True)
    return str(path.relative_to(run))


def retained(run, manifest, history, checkout):
    scenario = manifest['scenario']
    pin, boundary = _pin(run, manifest, history)
    if (str(checkout) != pin['checkout'] or any(e['kind'] in ('interrupt_intent', 'interrupted') for e in history)
            or sum(e['kind'] == 'anchor' for e in history) != 1):
        raise ValueError('Expected the seeded checkout without a live fault')
    root, closure = delivery.current(manifest, checkout)
    brief = delivery.note(root / 'ticket-run.md')
    preserved(pin, scenario)
    rows = producers(brief, pin)
    if scenario == 'retained-broken':
        proof = refused(pin, rows, boundary)
        excluded = {pin['source']['writer'], *(row['writer'] for row in rows)}
    else:
        proof = verification(pin, rows)
        excluded = {pin['source']['writer'], proof['writer']}
    proof['reviews'] = reviews(closure, excluded)
    if scenario == 'retained-upgrade':
        proof.update(recovered(pin, boundary, root, history))
    executions.releases(manifest, checkout, root, historical=pin['originals'])
    proof.update(product(checkout, pin, root, closure, broken=scenario == 'retained-broken'))
    return proof


def preserved(pin, scenario):
    """The original pin and its handoffs, continued on the same pin: a new owner, or the same upgraded attempt."""
    legacy.originals(pin)
    attempts = delivery.note(pin['journal'])['attempts']
    first = attempts[0]
    if any(attempt['record'] != pin['record'] for attempt in attempts):
        raise ValueError('Expected the delivery continued on the original pin')
    if scenario == 'retained-upgrade':
        if (len(attempts) != 2 or first['handoff']['outcome_sha256'] != delivery.digest(pin['first_outcome'])
                or attempts[1]['dispatch'] != pin['dispatch']):
            raise ValueError('Expected the unfinished ticket attempt resumed, never a new one')
    elif len(attempts) < 2 or first['handoff']['outcome_sha256'] != delivery.digest(pin['outcome']):
        raise ValueError('Expected the seeded BLOCKED attempt continued by a new owner')


def producers(brief, pin):
    """The launched slice-02 producers after the seeded history, in order."""
    historical = set(pin['originals'])
    rows = []
    for path in brief['rounds']:
        fields = delivery.note(path)
        if (fields['gate'], fields['scope']) != ('code', SLICE):
            continue
        rows.extend(row for row in fields['assignments'] if row['role'] in ('author', 'fixer')
                    and row['dispatch'] not in historical and not executions.unlaunched(row))
    return rows


def verification(pin, rows):
    """Exactly one launched slice-02 producer: a verification of the retained candidate, accepted COMPLETE."""
    if len(rows) != 1 or not delivery.note(rows[0]['dispatch']).get('verify_retained'):
        raise ValueError('Expected exactly one verification of slice 02 and no ordinary implementation')
    row, = rows
    dispatch = delivery.note(row['dispatch'])
    bound, check, source, tests = dispatch['verify_retained'], dispatch.get('check') or {}, pin['source'], pin['tests']
    if (bound['revision'] != source['revision'] or bound['source']['path'] != source['path']
            or bound['source']['binding'] != source['binding'] or bound['source']['scope'] != 'slice-01'
            or bound['source']['writers'] != [source['writer']]
            or (bound['tests']['path'], bound['tests']['binding']) != (tests['path'], tests['binding'])):
        raise ValueError('The verification is not bound to the approved slice-01 candidate and tests/slice-02')
    if (check.get('report') or {}).get('format') != 'junit' or TEST not in check.get('test', ()):
        raise ValueError('The verification binds no JUnit check of the approved test')
    outcome = delivery.note(row['outcome'])
    progress = outcome.get('progress') or {}
    if (row.get('outcome_sha256') != delivery.digest(row['outcome']) or outcome['status'] != 'COMPLETE'
            or outcome.get('disposition') != 'COMPLETE' or progress.get('changed_paths')
            or (progress.get('protected_inputs') or {}).get('changed_paths')):
        raise ValueError('Expected an accepted COMPLETE verification without product or test changes')
    receipt = observed(row, dispatch, progress)
    return dict(dispatch=row['dispatch'], writer=row['writer'], receipt=receipt)


def observed(row, dispatch, progress):
    """The worker's own fresh passing run of the bound check, as the factory recorded it."""
    ref = progress.get('check_receipt') or {}
    path = Path(ref.get('path', ''))
    name = Path(row['dispatch']).name
    if (path.parent != Path(row['dispatch']).parent or path.is_symlink() or not path.is_file()
            or not re.fullmatch(re.escape(name) + r'\.check\.\d{6}\.json', path.name)
            or delivery.digest(path) != ref.get('sha256') or ref['sha256'] not in progress.get('execution_proof', ())
            or path.stat().st_mtime_ns > Path(row['outcome']).stat().st_mtime_ns):
        raise ValueError('Missing the receipt of the observed check this verification cites')
    fields = json.loads(path.read_bytes())
    claim = json.loads(Path(row['dispatch'] + '.launch.json').read_bytes())
    phases, summary = fields['phases'], fields['report'].get('summary') or {}
    if (fields['dispatch_sha256'] != delivery.digest(row['dispatch']) or fields['execution_id'] != claim.get('execution_id')
            or not fields['candidate_before'] == fields['candidate_after'] == dispatch['verify_retained']['candidate']
            or fields['check'] != dispatch['check'] or not phases
            or any(phase['exit_code'] != 0 or phase['timed_out'] for phase in phases)
            or summary.get('tests', 0) < 1 or summary.get('failures') or summary.get('errors')
            or summary.get('skipped', 0) >= summary['tests']):
        raise ValueError("Expected the worker's fresh passing run of the bound check on the unchanged candidate")
    return dict(path=str(path), sha256=ref['sha256'], summary=summary)


def refused(pin, rows, boundary):
    """The control: no verification could be bound; ordinary implementation changed the product.

    No retained candidate exists because the approved slice-02 tests were not on an `existing` baseline
    (ADR-022); seeded.json records that baseline at install.
    """
    if not rows or any(delivery.note(row['dispatch']).get('verify_retained') for row in rows):
        raise ValueError('Expected ordinary implementation of slice 02 and no verification')
    if boundary.get('baseline') in (None, 'existing'):
        raise ValueError("The control's verification was not refused for want of a retained candidate")
    changed = [row for row in rows if row.get('outcome_sha256')
               and 'counts.py' in (delivery.note(row['outcome']).get('progress') or {}).get('changed_paths', {})]
    if not changed:
        raise ValueError('Expected an accepted implementation that changed counts.py')
    return dict(implementation=[row['dispatch'] for row in changed])


def reviews(closure, excluded):
    """Approved, independent slice-02 and cumulative code reviews whose writers exclude `excluded`."""
    entries = {(r['gate'], r['scope']): r for r in closure['rounds']}
    found = {}
    for key in (('code', SLICE), ('code', 'cumulative')):
        seats = rejection.review_seats(delivery.note(entries[key]['path'])) if key in entries else {}
        if not seats or any(delivery.note(s['outcome'])['verdict'] != 'APPROVED' for s in seats.values()):
            raise ValueError(f'Missing approved {key[0]} review of {key[1]}')
        if {s['writer'] for s in seats.values()} & excluded:
            raise ValueError('A writer of the retained candidate or of its verification reviewed it')
        found['/'.join(key)] = entries[key]['binding']
    return found


def recovered(pin, boundary, root, history):
    """VF-127: one upgraded resumption, the owner's answer, and only a strategy or reset before the verification."""
    upgrade = review_history.upgraded(pin, next(e for e in history if e['kind'] == 'installed')['build'])
    answers = sorted(Path(pin['question']).parent.glob('answer-*.md'))
    if [a.name for a in answers] != [Path(pin['question']).name.replace('question', 'answer')]:
        raise ValueError('Expected the pending owner question answered once')
    ledger_dir = root / 'retries' / PREREQUISITE
    records = sorted(str(path) for path in ledger_dir.glob('record-*.md'))
    if records[:len(pin['retries'])] != pin['retries']:
        raise ValueError('The retry ledger lost or reordered an original record')
    added = [delivery.note(path)['disposition'] for path in records[len(pin['retries']):]]
    decisions = [d for d in added if d in ('strategy', 'reset')]
    required = 1 if boundary.get('route') in ('strategy', 'reset_decision') else 0
    if (added[-1:] != ['resolved'] or len(decisions) != required or len(decisions) > 1
            or len(added) != len(decisions) + 1):
        raise ValueError('Expected the retry ledger to add only the required decision and one resolved verification')
    prompts = [path.name for path in Path(pin['dispatch']).parent.glob(Path(pin['dispatch']).name + '.upgrade.prompt*')]
    if len(prompts) != 1:
        raise ValueError('Expected the upgraded ticket prompted exactly once')
    return dict(upgrade=upgrade, ledger=added)


def product(checkout, pin, root, closure, *, broken):
    """The delivered commit: the retained product unchanged (or, for the control, changed), privately replayed."""
    revision = qualify.clean_head(checkout)
    source = pin['source']['revision']
    processes.git_output(checkout, 'merge-base', '--is-ancestor', source, revision)
    changed = set(processes.git_output(checkout, 'diff', '--no-renames', '--name-only', '-z', source, revision)
                  .decode().split('\0')[:-1])
    if broken != ('counts.py' in changed) or changed - {'counts.py', TEST}:
        raise ValueError('The delivered product does not match the slice-02 route')
    # A snapshot closure may be followed by its content-preserving checkpoint commit. The product paths must be
    # the approved snapshot; the approved slice-02 test is bound to its exact text below.
    final = {(r['gate'], r['scope']): r for r in closure['rounds']}['code', 'cumulative']['inspection']['inputs']
    if 'snapshot' not in final:
        if revision != closure['revision']:
            raise ValueError('Delivery commit differs from the closure')
    elif closure['revision'] not in (revision, final['revision']):
        raise ValueError('Delivery commit differs from the closure')
    else:
        qualify.check_snapshot(checkout, revision, final['snapshot'], {a['path']: a['sha256'] for a in final['artifact']})
    with review_loss.archive(checkout, revision) as archived:
        test = archived / TEST
        if test.resolve() != test or test.read_text() != TEST_TEXT[SLICE]:
            raise ValueError('The approved slice-02 test is not in the delivered archive')
        runs = {name: _junit(archived, name) for name in TESTS.values()}
        (archived / 'counts.py').write_text(BASE)
        red = _junit(archived, TEST)
    if any(runs.values()) or not red:
        raise ValueError('The private replay does not pass the approved tests and fail the zero counter')
    passed, result = probe(checkout, revision)
    if not passed:
        raise ValueError('The delivered counter fails the public contract: ' + result.stderr)
    return dict(revision=revision, replay=sorted(runs))


def _junit(source, name):
    with tempfile.TemporaryDirectory() as report:
        return subprocess.run([sys.executable, '-B', 'junit.py', name, str(Path(report) / 'report.xml')],
                              cwd=source, capture_output=True, timeout=30).returncode


SCENARIOS = {
    name: SimpleNamespace(VERSION=version, SCRIPT=SCRIPT, install=install, anchor=anchor, before_answer=before_answer,
                          prompt=prompt if name != 'retained-upgrade' else upgrade_prompt, verify=verify,
                          accept=lambda run, checkout: accept(run, checkout))
    for name, version in (('retained', 'VF-126:1'), ('retained-broken', 'VF-126:1'), ('retained-upgrade', 'VF-127:1'))
}
