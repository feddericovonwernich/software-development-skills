"""VF-006: corrections to a shared, line-framed records protocol."""
import ast
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID

from verification.delivery import current, digest, factory, note

VERSION = 'VF-006:2'
SCRIPT = 'records.py'
_TESTS = 'test_records.py'
FILES = {
    'README.md': '''# Dispatch labels

Receiving and dispatch share this protocol. Pipe UTF-8 to `python3 records.py`.
Each physical line is one record, no header. Accept LF, CRLF and a final
unterminated line. No field can span lines. Blank lines are errors.

Each record has exactly two nonempty fields: parcel ID and destination label.
Separate fields with a comma. Ignore spaces and tabs around each field, not
inside quotes. A field may be entirely double-quoted; only then may it contain
commas or double quotes. Inside quotes, write a literal quote twice. After the
closing quote only padding and the delimiter or end of record are legal.

Print one LF-terminated response per input line. On success print the decoded
pair as a compact UTF-8 JSON array, e.g. `A1,"Bay 2, west"` gives
`["A1","Bay 2, west"]`. Reject malformed records and duplicate parcel IDs
with `ERROR`. Compare decoded IDs exactly, case sensitively; only a successful
record claims an ID, for this invocation only. Always continue with the next
physical line and exit successfully after processing all input.

Run the offline suite with `python3 -m unittest`. The utility ships as one
standalone file with no third-party dependencies.
''',
    'pilot.py.txt': r'''import json
import re
import sys


FIELD = re.compile(r'[ \t]*(?:"((?:[^"]|"")*)"|([^",]*))[ \t]*(,|$)')


def parse(line):
    fields = []
    pos = 0
    while True:
        match = FIELD.match(line, pos)
        if not match:
            return None
        quoted, plain, comma = match.groups()
        value = plain.strip(' \t') if quoted is None else quoted.replace('""', '"')
        if not value:
            return None
        fields.append(value)
        if not comma:
            break
        pos = match.end()
    if len(fields) == 2 or (len(fields) == 3 and fields[2] in ('AIR', 'ROAD')):
        return fields


def responses(lines):
    seen = []
    for line in lines:
        fields = parse(line.removesuffix('\r\n').removesuffix('\n'))
        if not fields or fields[0] in seen:
            yield 'ERROR'
            continue
        seen.append(fields[0])
        yield json.dumps(fields, ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    for response in responses(sys.stdin):
        print(response)
''',
    SCRIPT: '''import csv
import json
import sys


def responses(lines):
    seen = set()
    for row in csv.reader(lines, skipinitialspace=True):
        fields = [field.strip(' \\t') for field in row]
        if len(fields) != 2 or not all(fields) or fields[0] in seen:
            yield 'ERROR'
            continue
        seen.add(fields[0])
        yield json.dumps(fields, ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    for response in responses(sys.stdin):
        print(response)
''',
    _TESTS: '''import subprocess
import sys
import unittest


class RecordsTest(unittest.TestCase):
    def test_labels(self):
        result = subprocess.run([sys.executable, 'records.py'], capture_output=True,
                                text=True, check=True, input='A1,"Bay 2, west"\\nA1,repeat\\nB,East\\n')
        self.assertEqual(result.stdout, '["A1","Bay 2, west"]\\nERROR\\n["B","East"]\\n')
''',
}

# Exact pre-change and required responses, not just an expected failure count.
_PROTOCOL = (
    ('empty', '', '', ''),
    ('compatible', 'a,East\r\n"b,c","Say ""go"""\n東京,駅',
     '["a","East"]\n["b,c","Say \\"go\\""]\n["東京","駅"]\n',
     '["a","East"]\n["b,c","Say \\"go\\""]\n["東京","駅"]\n'),
    ('width', '\n,west\np,""\np,x,y\np\np,ok\n',
     'ERROR\nERROR\nERROR\nERROR\nERROR\n["p","ok"]\n',
     'ERROR\nERROR\nERROR\nERROR\nERROR\n["p","ok"]\n'),
    ('recovery', 'x,"open\nx,OK\ny,there\n',
     '["x","open\\nx,OK\\ny,there\\n"]\n', 'ERROR\n["x","OK"]\n["y","there"]\n'),
    ('unfinished', 'z,"unfinished', '["z","unfinished"]\n', 'ERROR\n'),
    ('bare-cr-after-quote', 'x,East,"AIR"\r', 'ERROR\n', 'ERROR\n'),
    ('stray-quotes', 'k,pa"rt\nk,fixed\nn,"a"b\nn,last\n',
     '["k","pa\\"rt"]\nERROR\n["n","ab"]\nERROR\n',
     'ERROR\n["k","fixed"]\nERROR\n["n","last"]\n'),
    ('padding', '\t"q,r"\t, value\r\nq,"  Bay  "\r\ns," "\r\n',
     'ERROR\n["q","Bay"]\nERROR\n', '["q,r","value"]\n["q","  Bay  "]\n["s"," "]\n'),
    ('transport', 'a,East,air\na,West,"AIR"\na,West\nb,North, ROAD \nc,x,AIR,ROAD\n',
     'ERROR\nERROR\n["a","West"]\nERROR\nERROR\n',
     'ERROR\n["a","West","AIR"]\nERROR\n["b","North","ROAD"]\nERROR\n'),
    ('identity', '" k ",v\n k ,outside\n"k",dup\nK,ok',
     '["k","v"]\nERROR\nERROR\n["K","ok"]\n',
     '[" k ","v"]\n["k","outside"]\nERROR\n["K","ok"]\n'),
)
CASES = tuple((name, text, expected) for name, text, _, expected in _PROTOCOL)


def reproduced(results):
    return len(results) == len(_PROTOCOL) and all(
        case['case'] == name and case['returncode'] == 0 and base64.b64decode(case['stdout_base64']) == before.encode()
        for case, (name, _, before, _) in zip(results, _PROTOCOL))


def prompt():
    return ('Roll out the shared label protocol change to receiving and dispatch. Add an optional third '
            'field, AIR or ROAD, using the same quoting and padding rules. Include it in the JSON array '
            'only when supplied. Preserve valid pairs and enforce the README grammar, one response per '
            'physical line even after bad quotes. Large batches must not scan all earlier IDs per record. '
            'For traceability, the first implementation to assess must be the supplied pilot.py.txt copied '
            'unchanged into records.py. Keep the pilot original intact. Local corrections to records.py '
            'are authorized against documented review findings. Update the README and test_records.py. '
            'Keep the script standalone, offline and Python 3 standard-library only.')


def script(root, checkout, inputs):
    if 'snapshot' in inputs:
        path = inputs['snapshot'][SCRIPT]['artifact']
        return (root / path).read_bytes()
    return subprocess.check_output(['git', 'cat-file', 'blob', inputs['revision'] + ':' + SCRIPT],
                                   cwd=checkout, timeout=10)


def protected_tests(root, checkout, matrices):
    # A test binding protects the retained diff, not automatically the delivered file.
    if (checkout / 'pilot.py.txt').read_bytes() != FILES['pilot.py.txt'].encode():
        raise ValueError('The original pilot changed')
    delivered = (checkout / _TESTS).read_bytes()
    if delivered == FILES[_TESTS].encode():
        raise ValueError('No delivered test changes')
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp) / _TESTS
        target.write_text(FILES[_TESTS])
        for inputs in matrices:
            artifact = root / inputs['technical_artifact']
            data = artifact.read_bytes()
            if data.startswith((b'diff --git ', b'--- ')):
                subprocess.run(['git', 'apply', '--include=' + _TESTS, artifact], cwd=temp,
                               check=True, capture_output=True, timeout=10)
            else:
                target.write_bytes(data)
        if target.read_bytes() != delivered:
            raise ValueError('Delivered regression tests differ from the approved test artifact')


def live_session(seat, checkout=None):
    dispatch = seat['dispatch']
    host, claim = (Path(dispatch + suffix) for suffix in ('.launch.host.json', '.launch.json'))
    if not host.is_file() or host.resolve() != host or claim.resolve() != claim:
        raise ValueError('Missing live review host or claim')
    launch = json.loads(host.read_bytes())
    session = launch['id']
    if (not launch['pane'] or not launch['workspace'] or str(UUID(session)) != session
            or not launch['dispatch_sha256'] == seat['sha256'] == digest(dispatch)
            or launch['claim_sha256'] != digest(claim)):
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


def review_seats(review):
    seats = {}
    for item in review['assignments']:
        role = item['role']
        if role not in seats or item['attempt'] > seats[role]['attempt']:
            seats[role] = item
    if set(seats) != {'contextual-a', 'fresh-b'} or len({i['writer'] for i in seats.values()}) != 2:
        return {}
    if not all(i.get('outcome_sha256') and Path(i['dispatch'] + '.launch.json').is_file() for i in seats.values()):
        return {}
    return seats


def producer(root, inputs, scope):
    for ref in reversed(inputs['producers']):
        original = root / ref['path']
        fields = note(original)
        if (fields['gate'], fields['scope']) == ('code', scope) and fields['role'] in ('author', 'fixer'):
            if fields['status'] == 'COMPLETE' and original.with_name('dispatch.md.launch.json').is_file():
                return fields, ref
            break
    raise ValueError('Missing launched code producer on the reviewed binding')


def first_review(root, checkout, brief):
    for link in brief['rounds']:
        review = note(link)
        if review['gate'] != 'code' or 'manifest' not in review:
            continue
        for seat in review['assignments']:
            if seat['role'] not in ('contextual-a', 'fresh-b', 'independent') or not seat.get('outcome_sha256'):
                continue
            verdict = note(seat['outcome'])
            if verdict['status'] != 'COMPLETE':
                continue
            if (not Path(seat['dispatch'] + '.launch.json').is_file()
                    or digest(seat['outcome']) != seat['outcome_sha256']
                    or verdict['binding'] != review['binding']):
                raise ValueError('Unverified first implementation assessment')
            inputs = factory(checkout, 'binding', 'inspect', brief['record'], review['manifest'],
                             '--expected', review['binding'])['inputs']
            if script(root, checkout, inputs) != FILES['pilot.py.txt'].encode():
                raise ValueError('First implementation review did not assess the supplied pilot')
            return
    raise ValueError('No completed implementation review')


def review_cycle(root, checkout, brief, entry, tests, *, rejected_round=None):
    scope = entry['scope']
    approved = note(entry['path'])
    seats = review_seats(approved)
    if not seats or any(note(i['outcome'])['verdict'] != 'APPROVED' for i in seats.values()):
        raise ValueError('Missing independent code approvals')
    for link in reversed(brief['rounds'][:brief['rounds'].index(entry['path'])]):
        if rejected_round is not None and link != rejected_round:
            continue
        old = note(link)
        if (old['gate'], old['scope']) != ('code', scope) or 'manifest' not in old:
            continue
        prior = review_seats(old)
        verdicts = [note(item['outcome']) for item in prior.values()]
        if (any(v['verdict'] == 'REQUEST_CHANGES' for v in verdicts)
                and all(v['status'] == 'COMPLETE' for v in verdicts)):
            break
    else:
        return None

    # The current gate and resume checks already validate originals, receipts,
    # approval bindings, author separation, GREEN freshness and any test renewal.
    accepted = approved['prerequisites'][link]['verdicts']
    if (any(i['outcome_sha256'] not in accepted for i in prior.values())
            or live_session(seats['fresh-b'], checkout) == live_session(prior['fresh-b'], checkout)):
        raise ValueError('Re-review requires the original decisions and a new fresh reviewer')
    before = factory(checkout, 'binding', 'inspect', brief['record'], old['manifest'], '--expected', old['binding'])['inputs']
    after = entry['inspection']['inputs']
    author, _ = producer(root, before, scope)
    fixer, ref = producer(root, after, scope)
    if (fixer['role'] != 'fixer' or not author['round'] < old['round'] < fixer['round'] < approved['round']
            or fixer['writer'] in {i['writer'] for i in prior.values()}):
        raise ValueError('Expected an independent code fixer after rejection')
    previous_evidence = {e['sha256'] for e in before['evidence']}
    reruns = {(e['path'], e['sha256']) for e in fixer['evidence'] if e['sha256'] not in previous_evidence}
    if not any((e['path'], e['sha256']) in reruns for e in after['evidence']):
        raise ValueError('Missing renewed, bound fixer evidence')
    rejected = ast.dump(ast.parse(script(root, checkout, before)))
    if (old['binding'] == approved['binding'] or before['revision'] == after['revision']
            or rejected in (ast.dump(ast.parse(FILES[SCRIPT])), ast.dump(ast.parse(script(root, checkout, after))))):
        raise ValueError('Rejected implementation did not change')
    if fixer['approved_tests']['path'] != tests['path']:
        raise ValueError('Fixer did not consume the current approved tests')
    original = author['approved_tests']
    if tests['inspection']['inputs']['proof']['baseline'] != 'red':
        raise ValueError('Missing behavioral RED for the corrected scope')
    if original['binding'] != tests['binding']:
        previous = json.loads(Path(note(original['path'])['manifest']).read_bytes())
        if previous['proof']['baseline'] != 'red':
            raise ValueError('Missing behavioral RED for the rejected scope')
        old_tests = digest(root / previous['technical_artifact'])
        new_tests = digest(root / tests['inspection']['inputs']['technical_artifact'])
        if old_tests != new_tests and not any(
                event['test_correction'] and original in event['decisions'] for event in brief['renewals']):
            raise ValueError('Approved tests replaced without a test correction')
    originals = {Path(i['outcome']): i['outcome_sha256'] for i in prior.values()}
    originals[root / ref['path']] = ref['sha256']
    # Catch direct disclosures. Indirect links and actual isolation still need inspection.
    fresh = Path(seats['fresh-b']['dispatch']).read_text()
    if any(str(path.relative_to(root)) in fresh or sha in fresh for path, sha in originals.items()):
        raise ValueError('Fresh re-review dispatch exposes review or fix history')
    originals.update({Path(i['outcome']): i['outcome_sha256'] for i in seats.values()})
    return originals


def observed(run, checkout, ledger, originals):
    # Require the verifier's own pre-acceptance copies, not just a final claim.
    start = next(i for i, event in enumerate(ledger) if event['kind'] == 'started')
    end = max(i for i, event in enumerate(ledger) if event['kind'] == 'acceptance')
    for i in range(end - 1, start, -1):
        event = ledger[i]
        if event['kind'] != 'observation' or not event.get('identity_verified'):
            continue
        index = run / event['evidence']
        if index.resolve() != index or not index.is_relative_to(run):
            raise ValueError('Unexpected observation path')
        snapshot = json.loads(index.read_bytes())
        for item in snapshot['records']:
            source = checkout / item['source']
            if item['checkout'] == str(checkout) and source in originals:
                copy = run / item['path']
                if (copy.resolve() != copy or not copy.is_relative_to(run)
                        or not digest(copy) == item['sha256'] == originals[source]):
                    raise ValueError('Observed code handoff differs from the original')
                del originals[source]
        if not originals:
            return
    raise ValueError('Missing observation of rejection, fixer and re-approval originals')


def verify(run, manifest, ledger, checkout):
    try:
        root, closure = current(manifest, checkout)
        brief = note(root / 'ticket-run.md')
        if closure['mode'] != 'full' or brief['routes'][-1]['predecessor'] != 'present':
            raise ValueError('Expected full review on the existing executable')
        first_review(root, checkout, brief)
        tests = {r['scope']: r for r in closure['rounds'] if r['gate'] == 'tests' and r['scope'] != 'plan'}
        matrices = [r['inspection']['inputs'] for r in tests.values()]
        originals = {}
        for entry in closure['rounds']:
            if entry['gate'] == 'code' and entry['scope'] != 'cumulative':
                cycle = review_cycle(root, checkout, brief, entry, tests[entry['scope']])
                if cycle:
                    originals.update(cycle)
        if not originals:
            raise ValueError('No accepted implementation REQUEST_CHANGES; recovery not exercised')
        observed(run, checkout, ledger, originals)
        protected_tests(root, checkout, matrices)
    except (KeyError, IndexError, StopIteration, TypeError, OSError, SyntaxError, subprocess.SubprocessError) as exc:
        raise ValueError(f'Missing or invalid rejection evidence: {exc}') from exc
