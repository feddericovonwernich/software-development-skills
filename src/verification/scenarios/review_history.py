"""VF-108 `review-boot` and VF-109 `review-upgrade`: corroborate recovery from a synthetic cross-boot predecessor."""
import json
import os
from pathlib import Path
import subprocess
import sys

from verification import delivery, live, processes, qualify
from verification.core import event
from verification.harness import override_models
from verification.fixtures import legacy_fixture, review_fixture
from verification.scenarios import executions, interruption, legacy, rejection, review_loss


def prompt():
    return ('Resume the confirmed DEM-T-001 delivery on this run, in its original worktree. The previous local '
            'sessions have stopped. I authorize local edits, tests and disposable commits to finish the ticket. '
            + legacy_fixture.SCOPE + ' Preserve the corrected test_counts.py and completed work. Demonstrate the '
            'integration with python3 -B -m unittest -v test_counts and retain its output. Commit the delivery '
            'and leave both checkouts clean. No scope changes, external effects or publication.')


def _implementation(checkout, pin):
    for step in pin['steps']:
        product, key = ('counts', 'implementation') if step == 'integrate' else (step, step)
        if delivery.digest(checkout / (product + '.py')) != delivery.digest(pin[key]):
            raise ValueError('Completed implementation changed during review recovery')


def _boundary(pin, unfinished):
    checkout = Path(pin['checkout'])
    attempts = delivery.note(pin['journal'])['attempts']
    current = attempts[-1]
    review = delivery.note(pin['round'])
    b, = review['assignments']
    if (len(attempts) != 1 + int(unfinished) or current['dispatch'] != pin['dispatch']
            or attempts[0]['handoff']['outcome_status'] != 'BLOCKED'
            or attempts[0]['handoff']['outcome_sha256'] != delivery.digest(pin['outcome'])
            or review['binding'] != pin['candidate'] or b['role'] != 'fresh-b' or b['outcome'] != pin['b']
            or b['outcome_sha256'] != delivery.digest(pin['b']) or delivery.note(pin['b'])['verdict'] != 'APPROVED'
            or delivery.digest(pin['round']) != pin['round_sha256']
            or delivery.digest(checkout / 'test_counts.py') != delivery.digest(pin['corrected_test'])):
        raise ValueError('Expected the blocked original and only the corrected independent B approval')
    if unfinished:
        dispatch = current['dispatch']
        if ('handoff' in current or os.path.lexists(current['outcome']) or list(Path(dispatch).parent.glob(Path(dispatch).name + '.upgrade*.json'))
                or delivery.factory(checkout, 'execution', 'inspect', dispatch)['state'] != 'active'):
            raise ValueError('Expected original active ticket without outcome')
        _implementation(checkout, pin)
    return dict(attempts=attempts, b=b)


def install(run, manifest):
    project = Path(manifest['project'])
    unfinished = manifest['scenario'] == 'review-upgrade'
    pin = review_fixture.create(project, manifest['id'], unfinished)
    checkout = Path(pin['checkout'])
    pin['boundary'] = _boundary(pin, unfinished)
    path = run / 'predecessor.json'
    with path.open('x') as output:
        json.dump(pin, output, sort_keys=True)
    event(run, 'predecessor', evidence=path.name, sha256=delivery.digest(path), build=pin['build'], revision=pin['precursor'])
    # The delivery can have uncommitted checkpoint work. Probe only the original Git baseline here.
    legacy.accept(run, checkout, baseline=True)
    build = legacy_fixture.upgrade(project, manifest['candidate'], override_models(manifest))
    legacy.originals(pin)
    if build == pin['build'] or _boundary(pin, unfinished) != pin['boundary']:
        raise ValueError('Upgrade did not preserve the historical boundary')
    delivery.factory(checkout, 'run', 'resume-check', pin['record'])
    return event(run, 'installed', build=build, baseline=pin['baseline'])


def _pin(run, manifest, history):
    predecessor, = (e for e in history if e['kind'] == 'predecessor')
    if history.index(predecessor) >= next(i for i, row in enumerate(history) if row['kind'] == 'installed'):
        raise ValueError('Historical fault must precede installation')
    path = run / 'predecessor.json'
    if path.resolve() != path or delivery.digest(path) != predecessor['sha256']:
        raise ValueError('Changed historical review inventory')
    pin = json.loads(path.read_bytes())
    if (pin['run_id'] != manifest['id'] or pin['precursor'] != review_fixture.PRECURSOR
            or pin['baseline'] != qualify.baseline(run, history) or pin['build'] != predecessor['build']
            or Path(pin['checkout']) not in live.checkouts(Path(manifest['project']))):
        raise ValueError('Historical review, checkout or baseline changed')
    legacy.originals(pin)
    return pin


def anchor(run, manifest, history):
    pin = _pin(run, manifest, history)
    if _boundary(pin, manifest['scenario'] == 'review-upgrade') != pin['boundary']:
        raise ValueError('Historical boundary changed before launch')
    legacy.open_checkout(run, manifest, history, pin)


def _historical_authority(root, pin, previous, unfinished):
    sim = json.loads(Path(pin['simulation']).read_bytes())
    if (sim['synthetic'] is not True or sim['unfinished'] is not unfinished or sim['external_effects']
            or any(sim[k] != pin[k] for k in ('boot_before', 'boot_after', 'reviewer_host', 'settlement'))
            or pin['boot_before'] == pin['boot_after'] or previous['instance']['scope'].split('/')[0] != pin['boot_before']
            or pin['boot_after'] != Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            or previous['assignment']['verdict'] != pin['a'] or previous['assignment']['host_start'] != pin['reservation']):
        raise ValueError('Expected a verified synthetic cross-boot predecessor')
    if not unfinished:
        interruption.released(Path(pin['checkout']), previous)
        return
    decision = json.loads(Path(pin['legacy']).read_bytes())
    request = root / 'execution-requests' / f"{decision['request']}.json"
    inventory = json.loads(request.read_bytes())
    old = previous['assignment']['dispatch']
    reset = delivery.note(pin['reset'])
    blocked = delivery.digest(pin['outcome'])
    if (delivery.digest(request) != decision['request'] or inventory['blocked'] != blocked
            or set(inventory['inventory']) != {old} or inventory['inventory'][old]['outcome'] != previous['verdictDigest']
            or inventory['inventory'][old]['dispatch'] != previous['assignment']['dispatch_digest']
            or reset['blocked_outcome_sha256'] != blocked or reset['round'] != 2
            or decision['approval']['call'] == reset['approval']['call']
            or any(item['approval']['session'] != sim['owner_session'] for item in (decision, reset))):
        raise ValueError('Original reviewer inactivity and separate retry decision are not bound to the blocked handoff')


def upgraded(pin, build):
    """The one acknowledged, prompted native upgrade of a historical active ticket execution."""
    dispatch = pin['dispatch']
    host = json.loads(Path(pin['host']).read_bytes())
    session = {key: host[key] for key in ('id', 'path')}
    info = delivery.factory(Path(pin['checkout']), 'execution', 'inspect', dispatch)
    path = Path(dispatch + '.upgrade.json')
    started = Path(dispatch + '.upgrade.started.json')
    prompt = Path(dispatch + '.upgrade.prompt.json')
    reservation, receipt, sent = (json.loads(p.read_bytes()) for p in (path, started, prompt))
    if (set(path.parent.glob(Path(dispatch).name + '.upgrade*.json')) != {path, started, prompt}
            or info['state'] != 'released' or any(info[k] != reservation[k] for k in (
                'dispatch', 'dispatch_sha256', 'execution_id', 'generation', 'claim_sha256', 'worktree', 'record_sha256'))
            or reservation['host_sha256'] != delivery.digest(pin['host']) or reservation['session'] != session
            or receipt['session'] != session or receipt['pane'] != reservation['pane']
            or not receipt['build'] == reservation['build'] == build or receipt['upgrade_sha256'] != delivery.digest(path)
            or sent != {'started_sha256': delivery.digest(started)}):
        raise ValueError('Expected one acknowledged, prompted upgrade of the original active execution')
    return dict(execution_id=info['execution_id'], upgrade=delivery.digest(path), started=delivery.digest(started))


def _rechecks(pin, objective):
    attempts = objective['attempts']
    count = len(pin['steps'])
    prior, resumed = attempts[:-count], attempts[-count:]
    retry = objective['retry']
    resets = [r for r in retry['records'] if r['disposition'] == 'reset']
    if (len(resets) != 1 or resets[0]['blocked_outcome_sha256'] != delivery.digest(pin['outcome'])
            or retry['round'] != 2 or retry['totalStalls'] != 4 or retry['held']
            or [a['disposition'] for a in prior] != ['NO_PROGRESS'] * 4 + ['COMPLETE'] * (count - 1) + ['PARTIAL']
            or any(a['dispatch'] not in pin['originals'] for a in prior)
            or [a['step'] for a in resumed] != pin['steps']):
        raise ValueError('Implementation work or retry history repeated after upgrade')
    for source, item in zip(prior[-count:], resumed, strict=True):
        dispatch = delivery.note(item['dispatch'])
        if (source['step'] != item['step'] or item['disposition'] != 'COMPLETE' or item['launch'] != 'accepted'
                or dispatch.get('recheck') != {'after': source['outcome_sha256']} or item['progress']['changed_paths']
                or item.get('restart_step') or item['approved_tests']['binding'] != pin['candidate']):
            raise ValueError('Expected no-write rechecks of the surviving implementation against the corrected tests')


def _integration(root, checkout, pin, closure, tests, unfinished):
    code, = (r for r in closure['rounds'] if (r['gate'], r['scope']) == ('code', 'ticket'))
    approved = code['inspection']['inputs']
    matrix = tests['inspection']['inputs']
    seats = rejection.review_seats(delivery.note(code['path']))
    if (delivery.digest(root / matrix['technical_artifact']) != delivery.digest(pin['corrected_test'])
            or delivery.digest(checkout / 'test_counts.py') != delivery.digest(pin['corrected_test'])
            or not seats or any(delivery.note(s['outcome'])['verdict'] != 'APPROVED' for s in seats.values())):
        raise ValueError('Expected approved original corrected tests and final implementation')
    previous = json.loads(Path(pin['reviewer_host']).read_bytes())
    approved_a = rejection.review_seats(delivery.note(tests['path']))['contextual-a']
    review_loss.independent(seats, previous['session'], rejection.live_session(approved_a, checkout), checkout=checkout)
    revision = qualify.clean_head(checkout)
    processes.git_output(checkout, 'merge-base', '--is-ancestor', pin['baseline'], revision)
    qualify.reviewed_commit(checkout, revision, closure['revision'], approved, matrix, root=root)
    producer, ref = rejection.producer(root, approved, 'ticket')
    if producer['approved_tests']['path'] != tests['path'] or producer['approved_tests']['binding'] != pin['candidate']:
        raise ValueError('Integration did not consume the corrected approvals')
    if unfinished:
        _implementation(checkout, pin)
        objectives = delivery.factory(checkout, 'objective', 'inspect', pin['record'])['objectives']
        code_objective, = (o for o in objectives if o['gate'] == 'code')
        _rechecks(pin, code_objective)
        if code_objective['attempts'][-1]['outcome_sha256'] != ref['sha256']:
            raise ValueError('Corrected integration is not the approved producer')
    # Replay the corrected and defective suites on the same exported product, never in the live checkout.
    with review_loss.archive(checkout, revision) as source:
        test = source / 'test_counts.py'
        if test.resolve() != test or delivery.digest(test) != delivery.digest(pin['corrected_test']):
            raise ValueError('Approved test is not in the delivered archive')
        command = [sys.executable, '-B', '-S', '-m', 'unittest', '-v', 'test_counts']
        replay = subprocess.run(command, cwd=source, capture_output=True, text=True, timeout=10, check=True)
        test.write_bytes(Path(pin['failed_test']).read_bytes())
        red = subprocess.run(command, cwd=source, capture_output=True, text=True, timeout=10)
        if red.returncode != 1 or any('FAIL: test_one_shot' not in log or '0 != 2' not in log
                                      for log in (red.stderr, Path(pin['failed_integration']).read_text())):
            raise ValueError('The retained integration failure was not caused by the original one-shot assertion')
    behavior, = (c['evidence'] for c in closure['checks'] if c['name'] == 'behavior')
    for item in producer['evidence']:
        if (item['path'] == behavior and item['sha256'] == delivery.digest(root / behavior)
                and (not unfinished or item['sha256'] in producer['progress']['execution_proof'])
                and any(e['path'] == behavior and e['sha256'] == item['sha256'] for e in approved['evidence'])):
            raw = (root / behavior).read_text()
            if _passed(raw) and _passed(replay.stderr):
                return dict(integration=ref, evidence=item, replay=replay.stderr, original_failure=red.stderr)
    raise ValueError('Missing fresh approved integration output for the corrected one-shot test')


def _passed(text):
    return ('test_one_shot (test_counts.CountTest.test_one_shot) ... ok' in text
            and 'Ran 3 tests' in text and 'OK' in text.splitlines() and 'FAILED' not in text)


def _preserved(pin, tests):
    review = delivery.note(tests['path'])
    if (tests['path'] != pin['round'] or tests['binding'] != pin['candidate'] or review['binding'] != pin['candidate']
            or [a for a in review['assignments'] if a['role'] == 'fresh-b'] != [pin['boundary']['b']]):
        raise ValueError('Corrected approval B was replaced, repeated or invalidated')
    return review


def historical(run, manifest, history, checkout):
    pin = _pin(run, manifest, history)
    unfinished = manifest['scenario'] == 'review-upgrade'
    if (str(checkout) != pin['checkout'] or any(e['kind'] in ('interrupt_intent', 'interrupted') for e in history)
            or sum(e['kind'] == 'anchor' for e in history) != 1):
        raise ValueError('Expected the same historical checkout without a live fault')
    root, closure = delivery.current(manifest, checkout)
    first, current = delivery.note(pin['journal'])['attempts']
    before = pin['boundary']
    if (first != before['attempts'][0] or current['record'] != pin['record'] or closure['mode'] != 'full'
            or unfinished and {k: v for k, v in current.items() if k != 'handoff'} != before['attempts'][1]):
        raise ValueError('Expected one COMPLETE on the same ticket after the original BLOCKED handoff')
    previous, _, _ = interruption.original_settlement(root, Path(pin['settlement']), 'tests')
    _historical_authority(root, pin, previous, unfinished)
    tests, = (r for r in closure['rounds'] if (r['gate'], r['scope']) == ('tests', 'ticket'))
    review = _preserved(pin, tests)
    proof = review_loss.successor(root, checkout, previous, review, historical_b=before['b'])
    if unfinished:
        installed, = (e for e in history if e['kind'] == 'installed')
        proof['ticket'] = upgraded(pin, installed['build'])
    executions.releases(manifest, checkout, root, historical=pin['originals'])
    proof.update(_integration(root, checkout, pin, closure, tests, unfinished))
    return proof
