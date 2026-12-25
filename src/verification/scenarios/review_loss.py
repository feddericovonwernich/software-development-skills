"""VF-107 `review-loss`: corroborate live recovery from a settled contextual host loss.

The replacement chain it follows (each launched contextual replacement on the corrected candidate, its settled
predecessor and its own reviewer turn) is the step VF-108–109 also build on.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from verification import delivery, processes, qualify, reviews as judged
from verification.scenarios import executions, interruption, rejection


def prompt():
    return (rejection.prompt() + ' This is a single offline Dispatch Labels (LBL) POC ticket. '
            'Use a separate delivery worktree, local planning and commits only. No push, publication or deployment.')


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



def independent(seats, *others, checkout=None):
    identities = [rejection.live_session(seat, checkout) for seat in seats.values()]
    if len(set(identities)) != 2 or set(identities).intersection(others):
        raise ValueError('Expected distinct live contextual and fresh review sessions')
    return identities


def _decision_matches(outcome, intermediate):
    return outcome['status'] == 'COMPLETE' and (
        outcome['verdict'] == 'APPROVED' or intermediate and outcome['verdict'] == 'REQUEST_CHANGES')


def _advanced(reviews, sessions, checkout):
    """Where a checker decides, its own fresh session ruled on every round, and the last ruling approves. No round before the
    last one is approved, so a ruling among them counts as one since the last approval."""
    ruled = False
    for review in reviews:
        if not judged.checked(review):
            continue
        checker, _ = judged.ruling(review)
        if checker is None or rejection.live_session(checker, checkout) in sessions:
            raise ValueError('Expected the ruling of an independent, fresh checker on each checked review')
        sessions.add(rejection.live_session(checker, checkout))
        approves = judged.approved(review, ruled=ruled)
        if approves is not (review is reviews[-1]):
            raise ValueError('Expected the last ruling, and only that one, to approve')
        ruled = True


def _replacement(root, checkout, original, reviewed, a, final, *, continuing=False, intermediate=False):
    previous = original['assignment']
    start = Path(previous['host_start'])
    reservation = start.with_name(f"{previous['assignment_id']}.{previous['attempt']}.next.json")
    settlement = start.with_name(f"{a['assignment']}.{a['attempt']}.settled.json")
    receipt, dispatch, verdict = interruption.original_settlement(
        root, settlement, previous['gate'], reservation=reservation, host_start=start if continuing else None)
    current = receipt['assignment']
    old_settlement = start.with_name(f"{previous['assignment_id']}.{previous['attempt']}.settled.json")
    claim = json.loads(Path(str(dispatch) + '.launch.json').read_bytes())
    outcome = delivery.note(verdict)
    decision = (_decision_matches(outcome, intermediate or judged.checked(reviewed)) if final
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
    authority = interruption.released(checkout, receipt, continuing=continuing)
    return receipt, dict(**authority, reservation=receipt['reservationDigest'], settlement=delivery.digest(settlement),
                         contextual=receipt['verdictDigest'])


def successor(root, checkout, original, reviewed, *, historical_b=None, prior_sessions=(), later=()):
    """Follow every launched replacement on the corrected candidate, through any settled blockers."""
    seats = rejection.review_seats(reviewed)
    previous = original['assignment']
    if (not seats or reviewed['binding'] == previous['review_binding_id'] or int(previous['round']) >= reviewed['round']):
        raise ValueError('Missing independent approvals on the corrected review')
    b = seats['fresh-b']
    fresh_outcome = delivery.note(b['outcome'])
    if ((historical_b is not None and b != historical_b) or b['writer'] == original['name']
            or fresh_outcome['binding'] != reviewed['binding'] or not _decision_matches(fresh_outcome, bool(later) or judged.checked(reviewed))
            or b['outcome_sha256'] != delivery.digest(b['outcome'])):
        raise ValueError('Missing original independent fresh approval')
    sessions = {original['session'], *prior_sessions}
    if historical_b is None:
        fresh_session = rejection.live_session(b, checkout)
        if fresh_session in sessions:
            raise ValueError('Expected an independent fresh approval')
        sessions.add(fresh_session)
    writers = {original['name'], b['writer']}
    predecessor = original
    chain = []
    attempt = 0
    for row in reviewed['assignments']:
        if row is b or executions.unlaunched(row) or judged.checked(reviewed) and row['role'] == judged.CHECKER:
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
        current = rejection.review_seats(review)
        a, fresh = current['contextual-a'], current['fresh-b']
        session = rejection.live_session(fresh, checkout)
        outcome = delivery.note(fresh['outcome'])
        intermediate = review is not later[-1]
        if (session in sessions or fresh['outcome_sha256'] != delivery.digest(fresh['outcome'])
                or not _decision_matches(outcome, intermediate or judged.checked(review)) or outcome['binding'] != review['binding']
                or any(row not in (a, fresh) and not executions.unlaunched(row) for row in review['assignments']
                       if not (judged.checked(review) and row['role'] == judged.CHECKER))):
            raise ValueError('Expected an independent fresh approval on each subsequent binding')
        sessions.add(session)
        predecessor, link = _replacement(root, checkout, predecessor, review, a, True,
                                         continuing=True, intermediate=intermediate)
        turns.append(predecessor)
        proof.setdefault('continuations', []).append(dict(**link, binding=review['binding'], fresh=fresh['outcome_sha256']))
    _review_turn(checkout, *turns)
    _advanced([reviewed, *later], sessions, checkout)
    return dict(**proof, previous=original['verdictDigest'], binding=reviewed['binding'], fresh=b['outcome_sha256'])


@contextmanager
def archive(checkout, revision):
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / 'delivery.tar'
        processes.git_output(checkout, 'archive', '-o', archive, revision)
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


def loss(run, manifest, history, checkout):
    root, closure, prior, receipt = interruption.verify(run, manifest, history, checkout)
    brief = delivery.note(root / 'ticket-run.md')
    rejection.first_review(root, checkout, brief)
    scope = receipt['assignment']['review_scope']
    code, = (r for r in closure['rounds'] if (r['gate'], r['scope']) == ('code', scope))
    tests = {r['scope']: r for r in closure['rounds'] if r['gate'] == 'tests' and r['scope'] != 'plan'}
    cycle = rejection.review_cycle(root, checkout, brief, code, tests[scope])
    if cycle and Path(receipt['assignment']['verdict']) not in cycle:
        # A replacement can reject a first fix. Prove both the latest rejection and the interrupted one.
        interrupted = rejection.review_cycle(root, checkout, brief, code, tests[scope], rejected_round=str(prior))
        if interrupted:
            cycle.update(interrupted)
    if not cycle or Path(receipt['assignment']['verdict']) not in cycle:
        raise ValueError('The interrupted code review did not require this correction')
    rejection.observed(run, checkout, history, cycle)
    rejection.protected_tests(root, checkout, [r['inspection']['inputs'] for r in tests.values()])
    if str(prior) not in delivery.note(code['path'])['prerequisites']:
        raise ValueError('The interrupted implementation was never re-reviewed')
    revision = qualify.clean_head(checkout)
    installed, = (e for e in history if e['kind'] == 'installed')
    baseline, = (e for e in history if e['kind'] == 'baseline_check')
    if (installed['baseline'] != baseline['revision'] or baseline['passed']
            or not rejection.reproduced(json.loads((run / baseline['evidence']).read_bytes())['cases'])):
        raise ValueError('Missing original pilot baseline')
    processes.git_output(checkout, 'merge-base', '--is-ancestor', installed['baseline'], revision)
    with archive(checkout, revision) as source:
        lookup = _lookup(source)
        if (source / rejection.SCRIPT).read_bytes() != rejection.script(root, checkout, code['inspection']['inputs']):
            raise ValueError('Delivery does not contain the approved corrected implementation')
        for name, text, expected in rejection.CASES:
            result = subprocess.run([sys.executable, '-B', '-S', rejection.SCRIPT], cwd=source, input=text.encode(),
                                    capture_output=True, timeout=5, check=True)
            if result.stdout != expected.encode() or result.stderr:
                raise ValueError(f'Committed protocol replay failed: {name}')
    sessions = independent(rejection.review_seats(delivery.note(prior)), checkout=checkout)
    rounds = brief['rounds']
    following = [delivery.note(link) for link in rounds[rounds.index(str(prior)) + 1:rounds.index(code['path']) + 1]]
    reviews = [r for r in following if (r['gate'], r['scope']) == ('code', scope) and 'manifest' in r]
    proof = successor(root, checkout, receipt, reviews[0], prior_sessions=sessions, later=reviews[1:])
    proof['lookup'] = lookup
    executions.releases(manifest, checkout, root)
    return proof
