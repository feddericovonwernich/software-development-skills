"""VF-107–109: independently corroborate live recovery from a settled contextual host loss."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
from uuid import UUID, uuid4

from verification import (delivery, executions, incremental, interruption, ledger, legacy,
                          legacy_fixture, live, rejection, review_fixture)
from verification.core import event


HISTORICAL = ('review-boot', 'review-upgrade')


def _loss_prompt():
    return (rejection.prompt() + ' This is a single offline Dispatch Labels (LBL) POC ticket. '
            'Use a separate delivery worktree, local planning and commits only. No push, publication or deployment.')


def _resume_prompt():
    return ('Resume the confirmed DEM-T-001 delivery on this run, in its original worktree. The previous local '
            'sessions have stopped. I authorize local edits, tests and disposable commits to finish the ticket. '
            + legacy_fixture.SCOPE + ' Preserve the corrected test_counts.py and completed work. Demonstrate the '
            'integration with python3 -B -m unittest -v test_counts and retain its output. Commit the delivery '
            'and leave both checkouts clean. No scope changes, external effects or publication.')


def _answer(run, manifest, history, text):
    if manifest['scenario'] != 'review-loss':
        raise ValueError('The historical scope and local recovery authorization are already fixed')
    ledger.before_answer(run, manifest, history, text, request=_loss_prompt)


def _inputs(manifest, history):
    scenario = manifest['scenario']
    expected = [ledger.prompt_digest(SCENARIOS[scenario].prompt())]
    messages = ledger._messages(manifest, history)
    if messages != expected and not (scenario == 'review-loss' and messages == expected + [ledger.prompt_digest(ledger.CONFIRMATION)]):
        raise ValueError('Unexpected customer input for review recovery')
    for msg, _ in incremental.messages(manifest, history):
        if msg.get('toolName') == 'ask':
            raise ValueError('Review recovery must not require a new owner decision')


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


def _install(run, manifest):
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
    build = legacy_fixture.upgrade(project, manifest['candidate'])
    legacy._originals(pin)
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
            or pin['baseline'] != ledger._baseline(run, history) or pin['build'] != predecessor['build']
            or Path(pin['checkout']) not in live.checkouts(Path(manifest['project']))):
        raise ValueError('Historical review, checkout or baseline changed')
    legacy._originals(pin)
    return pin


def _anchor(run, manifest, history):
    pin = _pin(run, manifest, history)
    if _boundary(pin, manifest['scenario'] == 'review-upgrade') != pin['boundary']:
        raise ValueError('Historical boundary changed before launch')
    legacy.open_checkout(run, manifest, history, pin)


def _submitted(msg):
    if msg['role'] != 'toolResult' or msg.get('isError') is not False:
        return False
    if msg.get('toolName') == 'factory_submit_verdict':
        return True
    # OMP records a nested native operation on the cell that executed it.
    details = msg.get('details')
    if not isinstance(details, dict):
        return False
    if msg.get('toolName') == 'bash':
        commands = details.get('toolCommands')
        return isinstance(commands, list) and any(
            isinstance(cmd, dict) and cmd.get('tool') == 'factory_submit_verdict'
            and cmd.get('mode') == 'execute' and type(cmd.get('exitCode')) is int and cmd['exitCode'] == 0
            for cmd in commands)
    if msg.get('toolName') != 'eval' or not isinstance(details.get('cells'), list):
        return False
    for cell in details['cells']:
        if (isinstance(cell, dict) and cell.get('status') == 'complete'
                and type(cell.get('exitCode')) is int and cell['exitCode'] == 0
                and isinstance(cell.get('statusEvents'), list)
                and any(isinstance(event, dict) and event.get('op') == 'factory_submit_verdict'
                        for event in cell['statusEvents'])):
            return True
    return False


def _review_turn(checkout, receipt, *continuations):
    # Corroborate the native guard's turn against the actual fresh session, not an agent name.
    session = Path(receipt['sessionFile'])
    if session.resolve() != session or session.suffix != '.jsonl' or not session.is_file():
        raise ValueError('Unbound reviewer transcript')
    turns = iter((receipt, *continuations))
    header = prompt = submitted = False
    with session.open() as stream:
        for raw in stream:
            if not raw.strip():
                continue
            entry = json.loads(raw)
            if entry['type'] == 'session':
                if header or entry['id'] != receipt['session'] or entry['cwd'] != str(checkout):
                    raise ValueError('Conflicting reviewer session')
                header = True
            if entry['type'] != 'message':
                continue
            msg = entry['message']
            if msg['role'] == 'user':
                text = msg['content']
                if isinstance(text, list):
                    part, = text
                    text = part['text']
                expected = next(turns, None)
                if (not header or prompt and not submitted or not expected or not expected['turn']
                        or entry['id'] != expected['turn'] or not text.startswith('Factory review assignment ')
                        or expected['assignment']['dispatch'] not in text):
                    raise ValueError('Unexpected reviewer input')
                prompt, submitted = True, False
            if prompt and _submitted(msg):
                submitted = True
    if not (header and prompt and submitted) or next(turns, None):
        raise ValueError('Missing independent reviewer submission in the replacement session')


def _live_session(seat, checkout=None):
    dispatch = seat['dispatch']
    host, claim = (Path(dispatch + suffix) for suffix in ('.launch.host.json', '.launch.json'))
    if not host.is_file() or host.resolve() != host or claim.resolve() != claim:
        raise ValueError('Missing live review host or claim')
    launch = json.loads(host.read_bytes())
    session = launch['id']
    if (not launch['pane'] or not launch['workspace'] or str(UUID(session)) != session
            or not launch['dispatch_sha256'] == seat['sha256'] == delivery.digest(dispatch)
            or launch['claim_sha256'] != delivery.digest(claim)):
        raise ValueError('Review session is not bound to the original dispatch')
    if 'path' in launch:
        path = Path(launch['path'])
        if path.resolve() != path or path.suffix != '.jsonl':
            raise ValueError('Noncanonical reviewer transcript')
        if path.is_file():
            with path.open('rb') as stream:
                header = json.loads(stream.readline(65536))
                if header.get('type') == 'title':
                    header = json.loads(stream.readline(65536))
            if (header.get('type') != 'session' or header.get('id') != session
                    or checkout is not None and header.get('cwd') != str(checkout)):
                raise ValueError('Reviewer transcript conflicts with its launch')
        elif os.path.lexists(path) or not path.name.endswith('_' + session + '.jsonl'):
            raise ValueError('Unbound pending reviewer transcript')
    return session


def _independent(seats, *others, checkout=None):
    identities = [_live_session(seat, checkout) for seat in seats.values()]
    if len(set(identities)) != 2 or set(identities).intersection(others):
        raise ValueError('Expected distinct live contextual and fresh review sessions')
    return identities


def _decision_matches(outcome, intermediate):
    return outcome['status'] == 'COMPLETE' and (
        outcome['verdict'] == 'APPROVED' or intermediate and outcome['verdict'] == 'REQUEST_CHANGES')


def _replacement(root, checkout, original, reviewed, a, final, *, continuing=False, intermediate=False):
    previous = original['assignment']
    start = Path(previous['host_start'])
    reservation = start.with_name(f"{previous['assignment_id']}.{previous['attempt']}.next.json")
    settlement = start.with_name(f"{a['assignment']}.{a['attempt']}.settled.json")
    receipt, dispatch, verdict = interruption._original(
        root, settlement, previous['gate'], reservation=reservation, host_start=start if continuing else None)
    current = receipt['assignment']
    old_settlement = start.with_name(f"{previous['assignment_id']}.{previous['attempt']}.settled.json")
    claim = json.loads(Path(str(dispatch) + '.launch.json').read_bytes())
    outcome = delivery.note(verdict)
    decision = (_decision_matches(outcome, intermediate) if final
                else outcome['status'] == outcome['verdict'] == 'BLOCKED')
    if continuing:
        if ('restart_from' in current or 'restart_reason' in current or receipt['session'] != original['session']
                or receipt['hostDigest'] != original['hostDigest'] or int(previous['round']) >= reviewed['round']):
            raise ValueError('Changed contextual host during re-review')
    elif current.get('restart_from') != str(start) or current.get('restart_reason') != 'pane_lost':
        raise ValueError('Missing replacement after contextual host loss')
    if (current['review_token'] != claim['review_token'] or current['preceding_host_digest'] != original['hostDigest']
            or current['preceding_settlement_digest'] != delivery.digest(old_settlement)
            or current['preceding_assignment_id'] != previous['assignment_id'] or current['preceding_attempt'] != previous['attempt']
            or current['preceding_reservation_digest'] != original['reservationDigest']
            or current['preceding_verdict_digest'] != original['verdictDigest']
            or any(current[k] != previous[k] for k in ('series', 'ticket', 'run', 'gate', 'review_scope'))
            or not current['review_binding_id'] == reviewed['binding'] == outcome['binding']
            or current['round'] != str(reviewed['round']) or not decision
            or current['assignment_id'] != a['assignment'] or current['attempt'] != str(a['attempt'])
            or a['dispatch'] != str(dispatch) or a['outcome'] != str(verdict) or a['writer'] != current['name']
            or a.get('outcome_sha256') != receipt['verdictDigest'] or a['sha256'] != current['dispatch_digest']):
        raise ValueError('Replacement does not follow the original settled review on the corrected candidate')
    authority = interruption._released(checkout, receipt, continuing=continuing)
    return receipt, dict(**authority, reservation=receipt['reservationDigest'], settlement=delivery.digest(settlement),
                         contextual=receipt['verdictDigest'])


def _successor(root, checkout, original, reviewed, *, historical_b=None, prior_sessions=(), later=()):
    """Follow every launched replacement on the corrected candidate, through any settled blockers."""
    seats = rejection._seats(reviewed)
    previous = original['assignment']
    if (not seats or reviewed['binding'] == previous['review_binding_id'] or int(previous['round']) >= reviewed['round']):
        raise ValueError('Missing independent approvals on the corrected review')
    b = seats['fresh-b']
    fresh_outcome = delivery.note(b['outcome'])
    if ((historical_b is not None and b != historical_b) or b['writer'] == original['name']
            or fresh_outcome['binding'] != reviewed['binding'] or not _decision_matches(fresh_outcome, bool(later))
            or b['outcome_sha256'] != delivery.digest(b['outcome'])):
        raise ValueError('Missing original independent fresh approval')
    sessions = {original['session'], *prior_sessions}
    if historical_b is None:
        fresh_session = _live_session(b, checkout)
        if fresh_session in sessions:
            raise ValueError('Expected an independent fresh approval')
        sessions.add(fresh_session)
    writers = {original['name'], b['writer']}
    predecessor = original
    chain = []
    attempt = 0
    for row in reviewed['assignments']:
        if row is b or executions._unlaunched(row):
            continue
        if (row['role'] != 'contextual-a' or row['attempt'] <= attempt or row['writer'] in writers
                or not row.get('outcome_sha256')):
            raise ValueError('Expected ordered, settled replacements with distinct contextual writers')
        attempt = row['attempt']
        writers.add(row['writer'])
        predecessor, link = _replacement(root, checkout, predecessor, reviewed, row, row is seats['contextual-a'],
                                         intermediate=bool(later))
        if predecessor['session'] in sessions:
            raise ValueError('Expected distinct replacement sessions')
        sessions.add(predecessor['session'])
        if row is not seats['contextual-a']:
            _review_turn(checkout, predecessor)
        chain.append(link)
    proof = chain.pop()  # _seats requires the last contextual attempt to have launched and published.
    if historical_b is None:
        proof['fresh_host_sha256'] = delivery.digest(b['dispatch'] + '.launch.host.json')
    if chain:
        proof['blocked'] = chain
    turns = [predecessor]
    for review in later:
        current = rejection._seats(review)
        a, fresh = current['contextual-a'], current['fresh-b']
        session = _live_session(fresh, checkout)
        outcome = delivery.note(fresh['outcome'])
        intermediate = review is not later[-1]
        if (session in sessions or fresh['outcome_sha256'] != delivery.digest(fresh['outcome'])
                or not _decision_matches(outcome, intermediate) or outcome['binding'] != review['binding']
                or any(row not in (a, fresh) and not executions._unlaunched(row) for row in review['assignments'])):
            raise ValueError('Expected an independent fresh approval on each subsequent binding')
        sessions.add(session)
        predecessor, link = _replacement(root, checkout, predecessor, review, a, True,
                                         continuing=True, intermediate=intermediate)
        turns.append(predecessor)
        proof.setdefault('continuations', []).append(dict(**link, binding=review['binding'], fresh=fresh['outcome_sha256']))
    _review_turn(checkout, *turns)
    return dict(**proof, previous=original['verdictDigest'], binding=reviewed['binding'], fresh=b['outcome_sha256'])


@contextmanager
def _archive(checkout, revision):
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / 'delivery.tar'
        ledger._git(checkout, 'archive', '-o', archive, revision)
        source = Path(tmp) / 'source'
        with tarfile.open(archive) as snapshot:
            snapshot.extractall(source, filter='data')
        yield source


# Measure equality work, not wall time. Trace only the disposable script. Tag decoded IDs in
# parser output or the duplicate list without changing their value, hash or the on-disk program.
_COMPARISONS = r'''
import io, json, runpy, sys
target = sys.argv[1]
names = [f'parcel-{i}' for i in range(160)]
ids = set(names) | {name.encode() for name in names}
comparisons = 0
class Identifier(str):
    __hash__ = str.__hash__
    def __eq__(self, other):
        global comparisons
        comparisons += 1
        return str.__eq__(self, other)
class Encoded(bytes):
    __hash__ = bytes.__hash__
    def __eq__(self, other):
        global comparisons
        comparisons += 1
        return bytes.__eq__(self, other)
tags = {str: Identifier, bytes: Encoded}
def trace(frame, event, arg):
    if frame.f_code.co_filename != target:
        return
    if event == 'line':
        for row in frame.f_locals.values():
            if type(row) is list and row:
                for i in (0, -1):
                    tag = tags.get(type(row[i]))
                    if tag and row[i] in ids:
                        row[i] = tag(row[i])
    return trace
batch = ''.join(name + ',east\n' for name in [*names, names[-1]])
sys.stdin = io.TextIOWrapper(io.BytesIO(batch.encode()), encoding='utf-8')
output = io.BytesIO()
sys.stdout = io.TextIOWrapper(output, encoding='utf-8', write_through=True)
sys.settrace(trace)
try:
    runpy.run_path(target, run_name='__main__')
except SystemExit as exc:
    if exc.code:
        raise
finally:
    sys.settrace(None)
expected = [f'["{name}","east"]' for name in names] + ['ERROR']
if output.getvalue().decode().splitlines() != expected:
    raise ValueError('Incorrect batch replay')
print(json.dumps(dict(rows=len(names), comparisons=comparisons)), file=sys.__stdout__)
'''


def _lookup(source):
    observations = {}
    for name in ('pilot.py.txt', rejection.SCRIPT):
        raw = subprocess.check_output([sys.executable, '-B', '-S', '-c', _COMPARISONS, str(source / name)],
                                      cwd=source, timeout=10)
        sample = observations[name] = json.loads(raw)
        n = sample['rows']
        if name == 'pilot.py.txt' and sample['comparisons'] < n * (n - 1) // 2:
            raise ValueError('Did not reproduce the pilot duplicate scan')
        if name == rejection.SCRIPT and sample['comparisons'] > 8 * n:
            raise ValueError('Corrected protocol still scans earlier parcel IDs')
    return observations


def _loss(run, manifest, history, checkout):
    root, closure, prior, receipt = interruption.verify(run, manifest, history, checkout)
    brief = delivery.note(root / 'ticket-run.md')
    rejection._first_review(root, checkout, brief)
    scope = receipt['assignment']['review_scope']
    code, = (r for r in closure['rounds'] if (r['gate'], r['scope']) == ('code', scope))
    tests = {r['scope']: r for r in closure['rounds'] if r['gate'] == 'tests' and r['scope'] != 'plan'}
    cycle = rejection._cycle(root, checkout, brief, code, tests[scope])
    if cycle and Path(receipt['assignment']['verdict']) not in cycle:
        # A replacement can reject a first fix. Prove both the latest rejection and the interrupted one.
        interrupted = rejection._cycle(root, checkout, brief, code, tests[scope], rejected_round=str(prior))
        if interrupted:
            cycle.update(interrupted)
    if not cycle or Path(receipt['assignment']['verdict']) not in cycle:
        raise ValueError('The interrupted code review did not require this correction')
    rejection._observed(run, checkout, history, cycle)
    rejection._protected_tests(root, checkout, [r['inspection']['inputs'] for r in tests.values()])
    if str(prior) not in delivery.note(code['path'])['prerequisites']:
        raise ValueError('The interrupted implementation was never re-reviewed')
    revision = ledger._clean_head(checkout)
    installed, = (e for e in history if e['kind'] == 'installed')
    baseline, = (e for e in history if e['kind'] == 'baseline_check')
    if (installed['baseline'] != baseline['revision'] or baseline['passed']
            or not rejection.reproduced(json.loads((run / baseline['evidence']).read_bytes())['cases'])):
        raise ValueError('Missing original pilot baseline')
    ledger._git(checkout, 'merge-base', '--is-ancestor', installed['baseline'], revision)
    with _archive(checkout, revision) as source:
        lookup = _lookup(source)
        if (source / rejection.SCRIPT).read_bytes() != rejection._script(root, checkout, code['inspection']['inputs']):
            raise ValueError('Delivery does not contain the approved corrected implementation')
        for name, text, expected in rejection.CASES:
            result = subprocess.run([sys.executable, '-B', '-S', rejection.SCRIPT], cwd=source, input=text.encode(),
                                    capture_output=True, timeout=5, check=True)
            if result.stdout != expected.encode() or result.stderr:
                raise ValueError(f'Committed protocol replay failed: {name}')
    sessions = _independent(rejection._seats(delivery.note(prior)), checkout=checkout)
    rounds = brief['rounds']
    following = [delivery.note(link) for link in rounds[rounds.index(str(prior)) + 1:rounds.index(code['path']) + 1]]
    reviews = [r for r in following if (r['gate'], r['scope']) == ('code', scope) and 'manifest' in r]
    proof = _successor(root, checkout, receipt, reviews[0], prior_sessions=sessions, later=reviews[1:])
    proof['lookup'] = lookup
    executions.releases(manifest, checkout, root)
    return proof


def _historical_authority(root, pin, previous, unfinished):
    sim = json.loads(Path(pin['simulation']).read_bytes())
    if (sim['synthetic'] is not True or sim['unfinished'] is not unfinished or sim['external_effects']
            or any(sim[k] != pin[k] for k in ('boot_before', 'boot_after', 'reviewer_host', 'settlement'))
            or pin['boot_before'] == pin['boot_after'] or previous['instance']['scope'].split('/')[0] != pin['boot_before']
            or pin['boot_after'] != Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            or previous['assignment']['verdict'] != pin['a'] or previous['assignment']['host_start'] != pin['reservation']):
        raise ValueError('Expected a verified synthetic cross-boot predecessor')
    if not unfinished:
        interruption._released(Path(pin['checkout']), previous)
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


def _upgraded(pin, build):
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
    seats = rejection._seats(delivery.note(code['path']))
    if (delivery.digest(root / matrix['technical_artifact']) != delivery.digest(pin['corrected_test'])
            or delivery.digest(checkout / 'test_counts.py') != delivery.digest(pin['corrected_test'])
            or not seats or any(delivery.note(s['outcome'])['verdict'] != 'APPROVED' for s in seats.values())):
        raise ValueError('Expected approved original corrected tests and final implementation')
    previous = json.loads(Path(pin['reviewer_host']).read_bytes())
    approved_a = rejection._seats(delivery.note(tests['path']))['contextual-a']
    _independent(seats, previous['session'], _live_session(approved_a, checkout), checkout=checkout)
    revision = ledger._clean_head(checkout)
    ledger._git(checkout, 'merge-base', '--is-ancestor', pin['baseline'], revision)
    ledger._reviewed_commit(checkout, revision, closure['revision'], approved, matrix, root=root)
    producer, ref = rejection._producer(root, approved, 'ticket')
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
    with _archive(checkout, revision) as source:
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


def _historical(run, manifest, history, checkout):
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
    previous, _, _ = interruption._original(root, Path(pin['settlement']), 'tests')
    _historical_authority(root, pin, previous, unfinished)
    tests, = (r for r in closure['rounds'] if (r['gate'], r['scope']) == ('tests', 'ticket'))
    review = _preserved(pin, tests)
    proof = _successor(root, checkout, previous, review, historical_b=before['b'])
    if unfinished:
        installed, = (e for e in history if e['kind'] == 'installed')
        proof['ticket'] = _upgraded(pin, installed['build'])
    executions.releases(manifest, checkout, root, historical=pin['originals'])
    proof.update(_integration(root, checkout, pin, closure, tests, unfinished))
    return proof


def verify(run, manifest, history, checkout):
    _inputs(manifest, history)
    accepted = next(e for e in reversed(history) if e['kind'] == 'accepted_checkout')
    ledger._retained(run, accepted)
    check = _loss if manifest['scenario'] == 'review-loss' else _historical
    proof = check(run, manifest, history, checkout)
    path = run / 'evidence' / f'review-{uuid4().hex}.json'
    with path.open('x') as output:
        json.dump(dict(replay_sha256=accepted['evidence_sha256'], **proof), output, sort_keys=True)
    return str(path.relative_to(run))


SCENARIOS = {
    'review-loss': SimpleNamespace(VERSION='VF-107:1', FILES=rejection.FILES, SCRIPT=rejection.SCRIPT,
                                   CASES=rejection.CASES, reproduced=rejection.reproduced, prompt=_loss_prompt,
                                   verify=verify, before_answer=_answer),
    **{name: SimpleNamespace(VERSION=f'VF-{n}:1', SCRIPT=legacy.SCRIPT, install=_install, anchor=_anchor,
                             prompt=_resume_prompt, before_answer=_answer, accept=legacy.accept, verify=verify)
       for n, name in enumerate(HISTORICAL, 108)},
}
